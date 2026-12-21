"""
Medição de internet do agente LuAr (ping, download e upload).

Como funciona
-------------
- Ping: tempo de abertura de conexão TCP (porta 443) com o Cloudflare, com
  servidores de reserva. Não usa requisições HTTP, então não gasta a cota do
  Cloudflare e não é afetado pelo limite por IP.
- Download: várias conexões em paralelo baixam de uma fonte até atingir um
  tempo máximo (DOWNLOAD_TEMPO_SEC) ou um volume máximo (DOWNLOAD_MAX_BYTES).
  A velocidade é calculada a partir do primeiro byte recebido. Se a conexão
  cair no meio (firewall, proxy, inspeção HTTPS), os bytes já recebidos contam.
  Se uma fonte falhar ou bloquear (403/429), a próxima é usada. Quando o Cloudflare
  responde 429/403 com Retry-After, ele fica de fora até esse prazo (sem insistir):
      1. Cloudflare (speed.cloudflare.com, servidores no Brasil)
      2. Vultr São Paulo
      3. OVH (França: só como último recurso, tende a medir abaixo do real)
      4. URLs extras de DOWNLOAD_TEST_URLS no .env (opcional)
- Upload: POSTs para o Cloudflare em várias conexões, com janela de tempo
  (UPLOAD_TEMPO_SEC) e teto de volume (UPLOAD_MAX_BYTES). O bloco começa em 1 MB
  e só cresce enquanto os envios forem rápidos; em erro ele diminui.

O resultado informa a fonte usada no download e todos os erros encontrados.
"""

import os
import socket
import statistics
import threading
import time
from concurrent.futures import ThreadPoolExecutor, wait
from urllib.parse import urlparse

import requests


VERSAO = "2.2.1"
USER_AGENT = f"LuAr-Agente/{VERSAO}"

CLOUDFLARE_URL = "https://speed.cloudflare.com"


def _env_int(nome, padrao):
    try:
        return int(os.getenv(nome, str(padrao)))
    except (TypeError, ValueError):
        return padrao


# ------------------------------------------------------------------ ping
PING_AMOSTRAS = 5
PING_ALVOS = [
    ("speed.cloudflare.com", 443),
    ("1.1.1.1", 443),
    ("8.8.8.8", 443),
]

# ------------------------------------------------------------------ download
DOWNLOAD_CONEXOES = 4
# Janela de tempo e teto de volume por medição. Em links até ~60 Mbps a medição
# termina pelo tempo; acima disso, pelo volume. Assim o consumo fica previsível
# (no máximo ~60 MB por medição) e o Cloudflare não bloqueia por excesso.
DOWNLOAD_TEMPO_SEC = _env_int("DOWNLOAD_TEMPO_SEC", 8)
DOWNLOAD_MAX_BYTES = _env_int("DOWNLOAD_MAX_MB", 60) * 1_000_000
# Cada requisição ao Cloudflare pede este tamanho (menos requisições = menos risco de 429).
CLOUDFLARE_BLOCO_BYTES = 10_000_000
# Mínimo para aceitar uma medição (evita resultado de um único pacote).
DOWNLOAD_MIN_BYTES = 500_000
DOWNLOAD_MIN_SEC = 0.3

TIMEOUT_CONEXAO = 5
TIMEOUT_LEITURA = 10

FONTES_PADRAO = [
    ("cloudflare", None),
    ("vultr-sp", "https://sao-br-ping.vultr.com/vultr.com.100MB.bin"),
    ("ovh-fr", "https://proof.ovh.net/files/100Mb.dat"),
]

# URLs antigas que não funcionam mais. Mesmo que estejam no .env de uma máquina,
# são ignoradas (era a causa do "NameResolutionError" no download).
URLS_MORTAS = (
    "speed.hetzner.de",
    "thinkbroadband.com",
)

# ------------------------------------------------------------------ upload
# Mesmo modelo do download: janela de tempo e teto de volume. Antes eram 4 POSTs
# simultâneos de 10 MB; em teste real isso gerou HTTP 502 no Cloudflare, enquanto
# POSTs de 0,1 MB e 1 MB passavam. Agora o bloco começa em 1 MB e cresce aos poucos.
UPLOAD_CONEXOES = 4
UPLOAD_TEMPO_SEC = _env_int("UPLOAD_TEMPO_SEC", 8)
UPLOAD_MAX_BYTES = _env_int("UPLOAD_MAX_MB", 40) * 1_000_000
UPLOAD_BLOCO_INICIAL = 1_000_000
UPLOAD_BLOCO_MAX = 8_000_000
UPLOAD_MAX_FALHAS_CONEXAO = 3
UPLOAD_MIN_BYTES = 500_000
TIMEOUT_UPLOAD = 30

CODIGOS_BLOQUEIO = (403, 429)


# ================================================================== erros
class BloqueioFonte(RuntimeError):
    """A fonte recusou a medição (HTTP 403/429). Insistir só piora o bloqueio."""

    def __init__(self, mensagem, cloudflare=False, espera_sec=None):
        super().__init__(mensagem)
        self.cloudflare = cloudflare
        self.espera_sec = espera_sec


# Até quando o Cloudflare pediu para não voltar (por etapa). Observado em produção:
# 429 com Retry-After de ~40 min no download, enquanto o upload continuava aceito.
ESPERA_PADRAO_SEC = {429: 1800, 403: 900}
ESPERA_MAX_SEC = 3 * 3600
_espera_cloudflare = {"download": 0.0, "upload": 0.0}


def _registrar_espera(etapa, exc):
    if getattr(exc, "cloudflare", False) and exc.espera_sec:
        _espera_cloudflare[etapa] = time.time() + min(exc.espera_sec, ESPERA_MAX_SEC)


def cloudflare_em_espera(etapa):
    return time.time() < _espera_cloudflare.get(etapa, 0.0)


# Nome antigo, mantido para compatibilidade.
BloqueioCloudflare = BloqueioFonte


def _eh_resposta_cloudflare(response):
    h = response.headers
    return "cf-ray" in {k.lower() for k in h.keys()} or "cloudflare" in (h.get("Server") or "").lower()


def _checar_bloqueio(response, fonte="cloudflare"):
    if response.status_code not in CODIGOS_BLOQUEIO:
        return
    retry_after = response.headers.get("Retry-After", "")
    do_cloudflare = _eh_resposta_cloudflare(response)
    status = response.status_code
    response.close()
    if do_cloudflare:
        origem = "Cloudflare"
    else:
        # 403 sem cabeçalhos do Cloudflare costuma ser firewall/proxy da própria rede.
        origem = f"{fonte} (sem cabeçalho do Cloudflare: possível firewall/proxy local)"
    try:
        espera = int(retry_after)
    except (TypeError, ValueError):
        espera = ESPERA_PADRAO_SEC.get(status)
    raise BloqueioFonte(
        f"HTTP {status} de {origem}" + (f" (Retry-After={retry_after})" if retry_after else ""),
        cloudflare=do_cloudflare,
        espera_sec=espera,
    )


def _resumir_erro(exc):
    return f"{type(exc).__name__}: {str(exc)[:200]}"


def _nova_sessao():
    s = requests.Session()
    s.headers["User-Agent"] = USER_AGENT
    return s


# ================================================================== ping
def _tcp_rtt_ms(host, porta, timeout=3.0):
    t0 = time.perf_counter()
    with socket.create_connection((host, porta), timeout=timeout):
        pass
    return (time.perf_counter() - t0) * 1000.0


def measure_ping(alvos=None, amostras=PING_AMOSTRAS):
    """
    Latência pela abertura de conexão TCP (handshake = 1 ida e volta).
    Resolve o nome uma vez, para o DNS não entrar na conta. Usa o primeiro alvo que responder.
    """
    erros = []
    for host, porta in (alvos or PING_ALVOS):
        try:
            ip = socket.gethostbyname(host)
        except OSError as exc:
            erros.append(f"{host}: {_resumir_erro(exc)}")
            continue
        valores = []
        for _ in range(amostras):
            try:
                valores.append(_tcp_rtt_ms(ip, porta))
            except OSError as exc:
                erros.append(f"{host}: {_resumir_erro(exc)}")
        if valores:
            # A primeira conexão costuma ser mais lenta (ARP/rotas); a mediana descarta extremos.
            return round(statistics.median(valores), 2)
    raise RuntimeError("Não foi possível medir o ping. " + "; ".join(erros[-3:]))


# ================================================================== download
class _Contador:
    """Soma os bytes de todas as conexões e decide quando parar."""

    def __init__(self, max_bytes, prazo):
        self._lock = threading.Lock()
        self.total = 0
        self.max_bytes = max_bytes
        self.prazo = prazo
        self.primeiro_byte = None
        self.ultimo_byte = None
        self.parar = False
        self.erros = []
        self.bloqueio = None

    def somar(self, n):
        agora = time.perf_counter()
        with self._lock:
            if self.parar:
                return False  # janela já fechada: conexões atrasadas não entram na conta
            if self.primeiro_byte is None:
                self.primeiro_byte = agora
            self.total += n
            self.ultimo_byte = agora
            if self.total >= self.max_bytes or agora >= self.prazo:
                self.parar = True
            return not self.parar

    def acabou(self):
        return self.parar or time.perf_counter() >= self.prazo

    def erro(self, msg):
        with self._lock:
            self.erros.append(msg)


# Tolerância depois do prazo para as conexões terminarem. Uma conexão presa (ex.: POST que
# o servidor não responde) não segura mais a medição até o timeout de leitura.
FOLGA_PRAZO_SEC = 3


def _rodar_conexoes(alvo, n, args, prazo):
    ex = ThreadPoolExecutor(max_workers=n)
    futuros = [ex.submit(alvo, *args) for _ in range(n)]
    wait(futuros, timeout=max(0.0, prazo - time.perf_counter()) + FOLGA_PRAZO_SEC)
    # Não espera as que ainda estão presas: terminam sozinhas pelo timeout, em segundo plano.
    ex.shutdown(wait=False, cancel_futures=True)
    for f in futuros:
        if f.done() and not f.cancelled() and f.exception() is not None:
            raise f.exception()


def _url_da_fonte(nome, url):
    if nome == "cloudflare":
        return f"{CLOUDFLARE_URL}/__down?bytes={CLOUDFLARE_BLOCO_BYTES}"
    return url


def _baixar(nome, url, contador, abrir_sessao):
    """Uma conexão: repete GETs até o contador mandar parar. Para no primeiro erro."""
    sessao = abrir_sessao()
    try:
        while not contador.acabou():
            try:
                with sessao.get(_url_da_fonte(nome, url), stream=True,
                                timeout=(TIMEOUT_CONEXAO, TIMEOUT_LEITURA)) as r:
                    _checar_bloqueio(r, nome)
                    r.raise_for_status()
                    for chunk in r.iter_content(chunk_size=64 * 1024):
                        if chunk and not contador.somar(len(chunk)):
                            return
            except BloqueioFonte as exc:
                contador.bloqueio = exc
                contador.parar = True
                return
            except (requests.RequestException, OSError) as exc:
                # Inclui conexão cortada no meio do download: os bytes já somados continuam valendo.
                contador.erro(_resumir_erro(exc))
                return
    finally:
        try:
            sessao.close()
        except Exception:
            pass


def _medir_fonte(nome, url, abrir_sessao=_nova_sessao):
    """Retorna Mbps da fonte ou levanta BloqueioFonte / RuntimeError."""
    inicio = time.perf_counter()
    contador = _Contador(DOWNLOAD_MAX_BYTES, inicio + DOWNLOAD_TEMPO_SEC)
    _rodar_conexoes(_baixar, DOWNLOAD_CONEXOES, (nome, url, contador, abrir_sessao), contador.prazo)
    contador.parar = True

    duracao = (contador.ultimo_byte or 0) - (contador.primeiro_byte or 0)
    if contador.total >= DOWNLOAD_MIN_BYTES and duracao >= DOWNLOAD_MIN_SEC:
        return round(contador.total * 8 / duracao / 1_000_000, 2)

    if contador.bloqueio is not None:
        raise contador.bloqueio
    detalhe = contador.erros[-1] if contador.erros else "nenhum dado recebido"
    raise RuntimeError(f"{nome}: {contador.total} bytes em {duracao:.2f} s ({detalhe})")


def _url_morta(url):
    return any(m in url for m in URLS_MORTAS)


def fontes_download():
    """Fontes na ordem de uso: padrão + extras do .env (DOWNLOAD_TEST_URLS), sem URLs mortas."""
    fontes = list(FONTES_PADRAO)
    vistas = {u for _, u in fontes if u}
    extras = os.getenv("DOWNLOAD_TEST_URLS", "") or ""
    for u in (x.strip() for x in extras.split(",")):
        if not u or u in vistas or _url_morta(u) or not urlparse(u).scheme.startswith("http"):
            continue
        vistas.add(u)
        fontes.append((urlparse(u).hostname or u, u))
    return fontes


class FalhaDownload(RuntimeError):
    """Nenhuma fonte conseguiu medir o download."""

    def __init__(self, mensagem, cloudflare_bloqueado=False):
        super().__init__(mensagem)
        self.cloudflare_bloqueado = cloudflare_bloqueado


def measure_download(fontes=None, abrir_sessao=_nova_sessao):
    """
    Tenta cada fonte até uma medir. Retorna:
        {"mbps", "fonte", "avisos" (erros das fontes anteriores), "cloudflare_bloqueado"}
    Levanta FalhaDownload com todos os erros se nenhuma fonte funcionar.
    """
    avisos = []
    cloudflare_bloqueado = False
    for nome, url in (fontes or fontes_download()):
        if nome == "cloudflare" and cloudflare_em_espera("download"):
            # Ainda dentro do Retry-After pedido pelo Cloudflare: vai direto à reserva.
            cloudflare_bloqueado = True
            continue
        try:
            mbps = _medir_fonte(nome, url, abrir_sessao)
            return {"mbps": mbps, "fonte": nome, "avisos": avisos,
                    "cloudflare_bloqueado": cloudflare_bloqueado}
        except BloqueioFonte as exc:
            cloudflare_bloqueado = cloudflare_bloqueado or exc.cloudflare
            if nome == "cloudflare":
                _registrar_espera("download", exc)
            avisos.append(f"{nome}: {exc}")
        except Exception as exc:
            msg = str(exc)
            avisos.append(msg if msg.startswith(f"{nome}:") else f"{nome}: {msg}")
    raise FalhaDownload("Não foi possível medir o download. " + " | ".join(avisos),
                        cloudflare_bloqueado=cloudflare_bloqueado)


# ================================================================== upload
_payloads = {}


def _payload(n):
    p = _payloads.get(n)
    if p is None:
        p = _payloads[n] = b"\0" * n
    return p


def _enviar(contador, abrir_sessao):
    """
    Uma conexão de upload: POSTs em sequência até o contador mandar parar.
    O bloco começa pequeno e dobra só quando o envio anterior foi rápido (< 1 s);
    em erro (ex.: 502 com blocos grandes) o bloco cai pela metade.
    Só bytes de POSTs concluídos contam.
    """
    sessao = abrir_sessao()
    tamanho = UPLOAD_BLOCO_INICIAL
    falhas = 0
    try:
        while not contador.acabou():
            t0 = time.perf_counter()
            try:
                r = sessao.post(f"{CLOUDFLARE_URL}/__up", data=_payload(tamanho),
                                timeout=(TIMEOUT_CONEXAO, TIMEOUT_UPLOAD))
                try:
                    _checar_bloqueio(r)
                    r.raise_for_status()
                finally:
                    r.close()
            except BloqueioFonte as exc:
                contador.bloqueio = exc
                contador.parar = True
                return
            except (requests.RequestException, OSError) as exc:
                contador.erro(_resumir_erro(exc))
                falhas += 1
                if falhas >= UPLOAD_MAX_FALHAS_CONEXAO:
                    return
                tamanho = max(UPLOAD_BLOCO_INICIAL // 4, tamanho // 2)
                continue
            if not contador.somar(tamanho):
                return
            if time.perf_counter() - t0 < 1.0:
                tamanho = min(UPLOAD_BLOCO_MAX, tamanho * 2)
    finally:
        try:
            sessao.close()
        except Exception:
            pass


def measure_upload(abrir_sessao=_nova_sessao):
    """Mbps de upload para o Cloudflare (janela de tempo + teto de volume)."""
    if cloudflare_em_espera("upload"):
        raise RuntimeError("upload em espera: o Cloudflare pediu para aguardar (Retry-After)")
    inicio = time.perf_counter()
    contador = _Contador(UPLOAD_MAX_BYTES, inicio + UPLOAD_TEMPO_SEC)
    contador.primeiro_byte = inicio  # no upload a contagem começa no envio
    _rodar_conexoes(_enviar, UPLOAD_CONEXOES, (contador, abrir_sessao), contador.prazo)
    contador.parar = True

    duracao = (contador.ultimo_byte or inicio) - inicio
    if contador.total >= UPLOAD_MIN_BYTES and duracao > 0:
        return round(contador.total * 8 / duracao / 1_000_000, 2)
    if contador.bloqueio is not None:
        _registrar_espera("upload", contador.bloqueio)
        raise contador.bloqueio
    detalhe = contador.erros[-1] if contador.erros else "nenhum envio concluído"
    raise RuntimeError(f"Não foi possível medir o upload ({contador.total} bytes enviados). Último erro: {detalhe}")


# ================================================================== completo
def measure_internet():
    """
    Executa o teste completo. Cada etapa é isolada: a falha de uma não cancela as outras.

    Retorno:
        {"ping_ms", "download_mbps", "upload_mbps", "download_fonte", "error"}
    """
    result = {
        "ping_ms": None,
        "download_mbps": None,
        "upload_mbps": None,
        "download_fonte": None,
        "error": None,
    }
    errors = []

    try:
        result["ping_ms"] = measure_ping()
    except Exception as exc:
        errors.append(f"ping: {exc}")

    try:
        d = measure_download()
        result["download_mbps"] = d["mbps"]
        result["download_fonte"] = d["fonte"]
        if d["avisos"]:
            errors.append(f"download medido via {d['fonte']}; antes falharam: " + " | ".join(d["avisos"]))
    except Exception as exc:
        errors.append(f"download: {exc}")

    # O upload é independente: em produção ele seguiu aceito mesmo com o download limitado.
    try:
        result["upload_mbps"] = measure_upload()
    except Exception as exc:
        errors.append(f"upload: {exc}")

    if errors:
        result["error"] = "; ".join(errors)
    return result


if __name__ == "__main__":
    r = measure_internet()
    print(r)
