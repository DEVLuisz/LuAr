from __future__ import annotations
import os
import sys
import time
import json
import socket
import shutil
import logging
import platform
import subprocess
import argparse
import random
import threading
from datetime import datetime, timedelta, timezone
from logging.handlers import TimedRotatingFileHandler
import re  
import tempfile
import pathlib
from internet_speed import measure_internet, VERSAO as AGENT_VERSION, URLS_MORTAS

try:
    import psutil
except Exception as e:
    raise RuntimeError("psutil é obrigatório. Instale com: pip install psutil") from e

try:
    import psycopg2
except Exception:
    psycopg2 = None

try:
    import pg8000
except Exception:
    pg8000 = None

# optional libs
try:
    import cpuinfo
except Exception:
    cpuinfo = None

try:
    import GPUtil
except Exception:
    GPUtil = None

# dotenv optional
try:
    from dotenv import load_dotenv
    load_dotenv()
except Exception:
    pass

def get_resource_path(*parts):
    return pathlib.Path(INSTALL_DIR).joinpath("resources", *parts)

# -------------------------
# Variaveis
# -------------------------
DB_HOST = os.getenv("DB_HOST", "localhost")
DB_PORT = int(os.getenv("DB_PORT", "5687"))
DB_NAME = os.getenv("DB_NAME", "tcc")
DB_USER = os.getenv("DB_USER", "postgres")  # TODO: trocar por role restrito do agente (ver relatório)
# Sem senha padrão no código: a senha vem somente do .env / variável de ambiente.
DB_PASS = os.getenv("DB_PASS", "")

AGENT_INTERVAL_SEC = int(os.getenv("AGENT_INTERVAL_SEC", "1800"))  # intervalo entre medições de rede
MEASUREMENT_DURATION_SEC = int(os.getenv("MEASUREMENT_DURATION_SEC", "60"))  # 60segundos
PING_INTERVAL_SEC = int(os.getenv("PING_INTERVAL_SEC", "5"))

# Pastas: Windows = C:\ProgramData\LuAr (logs em ...\logs). Linux (Ubuntu Server, 19/11/2026) = /opt/luar,
# logs em /var/log/luar; instalação pelo linux/instalar.sh (serviço systemd "luar").
if platform.system().lower().startswith("win"):
    INSTALL_DIR = os.path.join(os.getenv("ProgramData", r"C:\ProgramData"), "LuAr")
    _LOG_PADRAO = os.path.join(INSTALL_DIR, "logs")
else:
    INSTALL_DIR = os.getenv("LUAR_DIR", "/opt/luar")
    _LOG_PADRAO = "/var/log/luar"
LOG_DIR = os.getenv("AGENT_LOG_DIR", _LOG_PADRAO)
INSTALL_EXE_NAME = "LuAr.exe"
INSTALL_PATH = os.path.join(INSTALL_DIR, INSTALL_EXE_NAME)
TASK_NAME = "LuAr_AutoStart"

# Fontes EXTRAS de download (opcional, separadas por vírgula). As fontes padrão
# (Cloudflare, Vultr São Paulo, OVH) ficam em internet_speed.py.
DOWNLOAD_TEST_URLS = os.getenv("DOWNLOAD_TEST_URLS", "")

MAP_UNIDADE_BY_IP = False  # unidade sempre definida pela seleção manual em unidade.json

# -------------------------
# logger
# -------------------------
def _abrir_log():
    """Abre o agent.log sem nunca impedir o programa de iniciar.

    O log de ProgramData é criado pelo agente rodando como SYSTEM; um usuário comum não consegue escrever nele.
    O instalador começa sem privilégio (só depois pede elevação), então tenta ProgramData, depois
    %LOCALAPPDATA%\\LuAr\\logs e, por fim, segue sem arquivo de log."""
    candidatos = [LOG_DIR]
    local = os.getenv("LOCALAPPDATA")
    if local:
        candidatos.append(os.path.join(local, "LuAr", "logs"))
    candidatos.append(os.path.join(tempfile.gettempdir(), "LuAr", "logs"))
    for pasta in candidatos:
        try:
            os.makedirs(pasta, exist_ok=True)
            arquivo = os.path.join(pasta, "agent.log")
            h = TimedRotatingFileHandler(arquivo, when="midnight", backupCount=14, encoding="utf-8")
            return h, arquivo
        except Exception:
            continue
    return logging.NullHandler(), None


logger = logging.getLogger("LuAr")
logger.setLevel(logging.INFO)
LOG_FILE = os.path.join(LOG_DIR, "agent.log")
if not logger.handlers:
    handler, _arquivo_log = _abrir_log()
    handler.setFormatter(logging.Formatter("[%(asctime)s] %(levelname)s: %(message)s"))
    logger.addHandler(handler)
    if _arquivo_log and _arquivo_log != LOG_FILE:
        logger.warning("Sem permissão em %s; log desta execução em %s", LOG_FILE, _arquivo_log)

# -------------------------
# Safe .env loader (utf-8 / cp1252)
# -------------------------
def safe_load_env_from_paths():
    candidates = [
        os.path.join(INSTALL_DIR, ".env"),
        os.path.join(os.getcwd(), ".env"),
        ".env"
    ]
    for path in candidates:
        try:
            if path and os.path.exists(path):
                with open(path, "rb") as f:
                    raw = f.read()
                text = None
                try:
                    text = raw.decode("utf-8")
                except UnicodeDecodeError:
                    try:
                        text = raw.decode("cp1252")
                    except Exception:
                        text = None
                if text is None:
                    logger.warning("Não foi possível decodificar .env em utf-8 ou cp1252: %s", path)
                    continue
                for line in text.splitlines():
                    line = line.strip()
                    if not line or line.startswith("#") or "=" not in line:
                        continue
                    k, v = line.split("=", 1)
                    k = k.strip()
                    v = v.strip().strip('"').strip("'")
                    if k not in os.environ or (k == "DB_PASS" and not os.environ.get("DB_PASS")):
                        os.environ[k] = v
                logger.info(".env carregado a partir de %s", path)
                break
        except Exception as e:
            logger.exception("Erro ao ler .env %s: %s", path, e)

safe_load_env_from_paths()

# reload envs
DB_HOST = os.getenv("DB_HOST", DB_HOST)
DB_PORT = int(os.getenv("DB_PORT", DB_PORT))
DB_NAME = os.getenv("DB_NAME", DB_NAME)
DB_USER = os.getenv("DB_USER", DB_USER)
DB_PASS = os.getenv("DB_PASS", DB_PASS)
AGENT_INTERVAL_SEC = int(os.getenv("AGENT_INTERVAL_SEC", AGENT_INTERVAL_SEC))
MEASUREMENT_DURATION_SEC = int(os.getenv("MEASUREMENT_DURATION_SEC", "60"))
PING_INTERVAL_SEC = int(os.getenv("PING_INTERVAL_SEC", "5"))
DOWNLOAD_TEST_URLS = os.getenv("DOWNLOAD_TEST_URLS", DOWNLOAD_TEST_URLS)
MAP_UNIDADE_BY_IP = False  # compatibilidade: ignorar detecção por IP mesmo que exista no .env

UNIDADE_CONFIG_PATH = os.path.join(INSTALL_DIR, "unidade.json")

UNIDADES_MAP = {
    1: "POSTO IPIRANGA",
    2: "POSTO RAVANELLO",
    3: "POSTO CARRETÃO",
    4: "POSTO DRAGÃO",
    5: "POSTO COSTA BRAVA",
    6: "POSTO NORTE SUL",
    8: "TRR CERES - CORONEL VIVIDA",
    10: "JLM",
    9: "TRR CERES",
    7: "TRR BOM JESUS",
    11: "MOTOR OIL",
}

def read_unidade_config():
    try:
        if os.path.exists(UNIDADE_CONFIG_PATH):
            with open(UNIDADE_CONFIG_PATH, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            u = data.get("unidade")
            try:
                return int(u) if u is not None else None
            except Exception:
                return None
    except Exception:
        pass
    return None

def write_unidade_config(unidade):
    try:
        os.makedirs(os.path.dirname(UNIDADE_CONFIG_PATH), exist_ok=True)
        with open(UNIDADE_CONFIG_PATH, "w", encoding="utf-8") as fh:
            json.dump({"unidade": int(unidade)}, fh)
        return True
    except Exception:
        return False

def select_unidade_interactive():
    try:
        if os.name == 'nt':
            try:
                import ctypes
                ctypes.windll.kernel32.AllocConsole()
            except Exception:
                pass
            try:
                sys.stdin = open('CONIN$', 'r', encoding='utf-8', errors='ignore')
                sys.stdout = open('CONOUT$', 'w', encoding='utf-8', errors='ignore')
                sys.stderr = open('CONOUT$', 'w', encoding='utf-8', errors='ignore')
            except Exception:
                pass
    except Exception:
        pass

    units_map = UNIDADES_MAP

    try:
        print("="*60)
        print("Seleção de Unidade - LuAr")
        print("Escolha a unidade correspondente a esta máquina (digite o número):")
        for k, v in units_map.items():
            print(f" {k} -> {v}")
        print("  0 -> Digitar manualmente outro número")
        print("Para cancelar, pressione Ctrl+C")
        while True:
            try:
                val = input("Unidade (número): ").strip()
                if not val:
                    print("Entrada vazia. Tente novamente.")
                    continue
                u = int(val)
                if u == 0:
                    manu = input("Digite o número da unidade manualmente: ").strip()
                    try:
                        manu_i = int(manu)
                        if write_unidade_config(manu_i):
                            print(f"Unidade {manu_i} gravada em {UNIDADE_CONFIG_PATH}")
                            return True
                        else:
                            print("Falha ao gravar a configuração. Tente novamente.")
                            continue
                    except Exception:
                        print("Valor inválido. Voltando ao menu.")
                        continue
                if u in units_map:
                    if write_unidade_config(u):
                        print(f"Unidade {u} - {units_map[u]} gravada em {UNIDADE_CONFIG_PATH}")
                        return True
                    else:
                        print("Falha ao gravar a configuração. Tente novamente.")
                        continue
                else:
                    print("Opção inválida. Digite um dos números listados.")
            except ValueError:
                print("Valor inválido. Digite apenas um número inteiro.")
            except KeyboardInterrupt:
                print("\nCancelado pelo usuário.")
                return False
    except Exception as e:
        print("Erro na seleção interativa:", e)
        return False

# Continuous operation intervals (seconds)
# Hardware: mantido em 5 s (coleta validada em produção).
HARDWARE_INTERVAL_SEC = int(os.getenv("HARDWARE_INTERVAL_SEC", "5"))
# Rede: intervalo entre medições de velocidade (padrão 30 min). Antes eram 30 s fixos, ignorando o .env.
NETWORK_PAUSE_SEC = int(os.getenv("NETWORK_PAUSE_SEC", str(AGENT_INTERVAL_SEC)))
# Atraso aleatório antes de cada medição de internet. Sem ele, todas as máquinas
# de uma unidade medem no mesmo instante e chegam juntas ao Cloudflare pelo mesmo IP.
NETWORK_JITTER_SEC = int(os.getenv("NETWORK_JITTER_SEC", "300"))

shutdown_event = threading.Event()

# -------------------------
# Helpers
# -------------------------
# Padrão do banco: timestamps SEM fuso, em horário de Brasília (UTC-3).
# Independe do fuso configurado na máquina, então todas as medições ficam na mesma escala.
BR_TZ = timezone(timedelta(hours=-3))

def agora_br() -> datetime:
    return datetime.now(BR_TZ).replace(tzinfo=None)

def is_windows() -> bool:
    return platform.system().lower().startswith("win")

def is_admin() -> bool:
    if not is_windows():
        return False
    try:
        import ctypes
        return ctypes.windll.shell32.IsUserAnAdmin() != 0
    except Exception:
        return False

CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

def run_command(cmd_list, shell=False):
    try:
        run_kwargs = {"capture_output": True, "text": True, "shell": shell}
        if CREATE_NO_WINDOW:
            run_kwargs["creationflags"] = CREATE_NO_WINDOW
        p = subprocess.run(cmd_list, **run_kwargs)
        return p.returncode, p.stdout.strip(), p.stderr.strip()
    except Exception as e:
        return 1, "", str(e)

def get_hostname() -> str:
    try:
        return socket.gethostname()
    except Exception:
        return "unknown"

def get_local_ip() -> str | None:
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.settimeout(2)
        try:
            s.connect(("8.8.8.8", 80))
            ip = s.getsockname()[0]
        except Exception:
            try:
                ip = socket.gethostbyname(socket.gethostname())
            except Exception:
                ip = None
        finally:
            s.close()
        return ip
    except Exception:
        return None

def safe_float(x):
    try:
        if x is None:
            return None
        return float(x)
    except Exception:
        return None

# -------------------------
# Detect connection type
# -------------------------
def get_connection_type(local_ip: str | None = None) -> str:
    try:
        if not local_ip:
            local_ip = get_local_ip()
        if not local_ip:
            return "unknown"
    except Exception:
        return "unknown"

    candidate_ifaces = []
    try:
        if_addrs = psutil.net_if_addrs()
        if_stats = psutil.net_if_stats()
        for ifname, addrs in if_addrs.items():
            for a in addrs:
                try:
                    fam = getattr(a, "family", None)
                    is_ipv4 = (getattr(fam, "name", None) == "AF_INET") or (fam == socket.AF_INET)
                except Exception:
                    is_ipv4 = (getattr(a, "family", None) == socket.AF_INET)
                if not is_ipv4:
                    continue
                addr = getattr(a, "address", None) or getattr(a, "addr", None) or ""
                if addr == local_ip:
                    candidate_ifaces.append(ifname)
        if not candidate_ifaces:
            for ifname, addrs in if_addrs.items():
                try:
                    if if_stats.get(ifname) and if_stats[ifname].isup:
                        for a in addrs:
                            try:
                                fam = getattr(a, "family", None)
                                is_ipv4 = (getattr(fam, "name", None) == "AF_INET") or (fam == socket.AF_INET)
                            except Exception:
                                is_ipv4 = (getattr(a, "family", None) == socket.AF_INET)
                            if is_ipv4:
                                candidate_ifaces.append(ifname)
                                break
                except Exception:
                    continue
    except Exception:
        candidate_ifaces = []

    def iface_looks_like_wifi(name: str) -> bool:
        if not name:
            return False
        lname = name.lower()
        for kw in ["wi-fi", "wifi", "wlan", "wireless", "wl", "wlp", "rede sem fio", "wireless network"]:
            if kw in lname:
                return True
        return False

    # Windows: netsh wlan
    try:
        if platform.system().lower().startswith("win"):
            rc, out, err = run_command(["netsh", "wlan", "show", "interfaces"], shell=False)
            if rc == 0 and out:
                # EN: "State : connected" | PT-BR: "Estado : conectado"
                if re.search(r"(?:State|Estado)\s*:\s*(?:connected|conectado)", out, re.IGNORECASE):
                    return "wi-fi"
    except Exception:
        pass

    for ifname in candidate_ifaces:
        try:
            if iface_looks_like_wifi(ifname):
                return "wi-fi"
        except Exception:
            continue

    for ifname in candidate_ifaces:
        try:
            if re.match(r"^wl", ifname, re.IGNORECASE):
                return "wi-fi"
        except Exception:
            continue

    if candidate_ifaces:
        return "ethernet"
    return "unknown"

# -------------------------
# DB layer
# -------------------------
def get_db_connection():
    global DB_HOST, DB_PORT, DB_NAME, DB_USER, DB_PASS
    DB_HOST = os.getenv("DB_HOST", DB_HOST)
    DB_PORT = int(os.getenv("DB_PORT", DB_PORT))
    DB_NAME = os.getenv("DB_NAME", DB_NAME)
    DB_USER = os.getenv("DB_USER", DB_USER)
    DB_PASS = os.getenv("DB_PASS", DB_PASS)

    if psycopg2 is not None:
        try:
            conn = psycopg2.connect(host=DB_HOST, port=DB_PORT, dbname=DB_NAME, user=DB_USER, password=DB_PASS,
                                    connect_timeout=10)
            logger.info("Conectado ao DB com psycopg2.")
            return conn
        except UnicodeDecodeError as ue:
            logger.warning("UnicodeDecodeError psycopg2: %s — tentando PGCLIENTENCODING=LATIN1", ue)
            os.environ["PGCLIENTENCODING"] = "LATIN1"
            try:
                conn = psycopg2.connect(host=DB_HOST, port=DB_PORT, dbname=DB_NAME, user=DB_USER, password=DB_PASS)
                logger.info("Conectado ao DB com psycopg2 (LATIN1).")
                return conn
            except Exception as e:
                logger.exception("Fallback psycopg2 com LATIN1 falhou: %s", e)
        except Exception as e:
            logger.warning("Erro psycopg2: %s", e)

    if pg8000 is not None:
        try:
            conn = pg8000.connect(user=DB_USER, password=DB_PASS, database=DB_NAME, host=DB_HOST, port=DB_PORT)
            logger.info("Conectado ao DB com pg8000.")
            return conn
        except Exception as e:
            logger.exception("Erro pg8000: %s", e)

    raise ConnectionError("Não foi possível conectar ao DB com psycopg2/pg8000.")

class _ConexaoReutilizavel:
    """Mantém uma conexão por worker e reconecta só quando ela cai.
    Antes cada ciclo (a cada 5 s no hardware) abria e fechava uma conexão nova."""

    def __init__(self):
        self.conn = None

    def obter(self):
        if self.conn is not None:
            fechada = getattr(self.conn, "closed", 0)
            if not fechada:
                return self.conn
            self.descartar()
        self.conn = get_db_connection()
        return self.conn

    def descartar(self):
        if self.conn is not None:
            try:
                self.conn.close()
            except Exception:
                pass
        self.conn = None

# Serializa o upsert dentro do processo: as threads de hardware e de rede sobem juntas
# e, sem o lock, as duas podiam inserir a mesma máquina na primeira execução.
# (Sem cache de ID: se a máquina for apagada no banco, o cache apontaria para um ID inexistente.)
_upsert_lock = threading.Lock()


def upsert_maquina(conn, nome_maquina: str, unidade_id: int | None = None) -> int:
    with _upsert_lock:
        cur = conn.cursor()
        try:
            if unidade_id is not None:
                cur.execute("SELECT id FROM maquinas WHERE nome = %s AND unidade_id = %s ORDER BY id LIMIT 1", (nome_maquina, unidade_id))
                row = cur.fetchone()
                if row:
                    return row[0]
                cur.execute("INSERT INTO maquinas (nome, unidade_id) VALUES (%s, %s) RETURNING id", (nome_maquina, unidade_id))
                new_id = cur.fetchone()[0]
                conn.commit()
                return new_id
            else:
                cur.execute("SELECT id FROM maquinas WHERE nome = %s ORDER BY id LIMIT 1", (nome_maquina,))
                row = cur.fetchone()
                if row:
                    return row[0]
                cur.execute("INSERT INTO maquinas (nome) VALUES (%s) RETURNING id", (nome_maquina,))
                new_id = cur.fetchone()[0]
                conn.commit()
                return new_id
        finally:
            cur.close()

def insert_testes_internet(conn, maquina_id: int, download: float | None, upload: float | None, ping: float | None, timestamp_val: datetime | None, tipo_conexao: str | None, ip: str | None):
    cur = conn.cursor()
    try:
        ts = timestamp_val if timestamp_val is not None else agora_br()
        cur.execute(
            """
            INSERT INTO testes_internet (
                maquina_id, download_speed, upload_speed, ping, timestamp, tipo_conexao, ip
            ) VALUES (%s, %s, %s, %s, %s, %s, %s)
            """,
            (maquina_id, safe_float(download), safe_float(upload), safe_float(ping), ts, tipo_conexao, ip)
        )
        conn.commit()
    finally:
        cur.close()

def insert_monitoramento_hardware(conn, maquina_id: int, uso_cpu: float | None, uso_ram: float | None, uso_disco: float | None, ram_total: float | None, disco_total: float | None, sistema_operacional: str | None, modelo_cpu: str | None, ram_info: str | None, disco_info: str | None, gpu_info: str | None, tipo_dispositivo: str | None,
                                  uso_disco_io: float | None):
    cur = conn.cursor()
    try:
        cur.execute(
            """
            INSERT INTO monitoramento_hardware (
                maquina_id, uso_cpu, uso_ram, uso_disco,
                ram_total, disco_total, sistema_operacional,
                timestamp, modelo_cpu, ram_info, disco_info, gpu_info, tipo_dispositivo,
                uso_disco_io
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (
                maquina_id,
                safe_float(uso_cpu),
                safe_float(uso_ram),
                safe_float(uso_disco),
                safe_float(ram_total),
                safe_float(disco_total),
                sistema_operacional,
                agora_br(),
                modelo_cpu,
                ram_info,
                disco_info,
                gpu_info,
                tipo_dispositivo,
                safe_float(uso_disco_io)
            )
        )
        conn.commit()
    finally:
        cur.close()

# -------------------------
# Collectors (MELHORADO)
# -------------------------
def _uso_disco_io() -> float | None:
    """Uso de I/O do disco (busy%), estimado em ~1 s."""
    try:
        snap1 = psutil.disk_io_counters(perdisk=False)
        t1 = time.time()
        time.sleep(1.0)
        snap2 = psutil.disk_io_counters(perdisk=False)
        dt = max(0.001, time.time() - t1)
        busy_ms = max(0.0, float((getattr(snap2, "read_time", 0.0) or 0.0) - (getattr(snap1, "read_time", 0.0) or 0.0))
                      + float((getattr(snap2, "write_time", 0.0) or 0.0) - (getattr(snap1, "write_time", 0.0) or 0.0)))
        return round(min(100.0, (busy_ms / (dt * 1000.0)) * 100.0), 1)
    except Exception:
        return None

# Informações que não mudam (modelo de CPU/disco/GPU, módulos de RAM) custam caro:
# PowerShell duas vezes, WMI e py-cpuinfo. Antes rodavam a cada 5 s em toda máquina.
# Agora a coleta completa roda a cada HW_STATIC_CACHE_SEC e, entre elas, só os valores de uso.
HW_STATIC_CACHE_SEC = int(os.getenv("HW_STATIC_CACHE_SEC", "3600"))
_hw_cache = {"t": 0.0, "dados": None}
_hw_cache_lock = threading.Lock()

def collect_hardware_info():
    with _hw_cache_lock:
        dados = _hw_cache["dados"]
        if dados is None or time.time() - _hw_cache["t"] > HW_STATIC_CACHE_SEC:
            completo = _collect_hardware_full()
            if completo:
                _hw_cache["dados"] = completo
                _hw_cache["t"] = time.time()
            return completo
    return _atualizar_uso(dados)

def _atualizar_uso(base: dict) -> dict:
    """Reaproveita os dados estáticos e mede de novo só CPU, RAM, disco e I/O."""
    try:
        mem = psutil.virtual_memory()
        discos = []
        for d in base.get("disks", []) or []:
            novo = dict(d)
            try:
                u = psutil.disk_usage(d.get("mountpoint"))
                novo.update(total_gb=round(u.total / (1024**3), 2), used_gb=round(u.used / (1024**3), 2),
                            percent=round(u.percent, 1))
            except Exception:
                pass
            discos.append(novo)
        memoria = dict(base.get("memory", {}))
        memoria.update(total_gb=round(mem.total / (1024**3), 2), used_percent=round(mem.percent, 1))
        return {
            "cpu": {"model": (base.get("cpu") or {}).get("model"), "percent": psutil.cpu_percent(interval=1)},
            "memory": memoria,
            "disks": discos,
            "gpus": base.get("gpus", []),
            "os": base.get("os", {}),
            "disk_io": {"busy_percent": _uso_disco_io()},
        }
    except Exception as e:
        logger.exception("Erro atualizando uso de hardware: %s", e)
        return {}

def _modelo_cpu() -> str | None:
    """Nome do processador. No Windows lê o registro (rápido e seguro dentro do .exe).
    O py-cpuinfo cria um processo filho, o que num .exe do PyInstaller relança o próprio agente."""
    if is_windows():
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as k:
                nome = winreg.QueryValueEx(k, "ProcessorNameString")[0]
                if nome:
                    return str(nome).strip()
        except Exception:
            pass
    if platform.system().lower().startswith("linux"):
        nome = _modelo_cpu_linux()
        if nome:
            return nome
    if cpuinfo and not getattr(sys, "frozen", False):
        try:
            info = cpuinfo.get_cpu_info()
            return info.get("brand_raw") or info.get("brand") or None
        except Exception:
            pass
    return platform.processor() or None

# Códigos de SMBIOSMemoryType (especificação SMBIOS 3.x, tabela 76). Win32_PhysicalMemory.MemoryType usa os
# mesmos números até 26 (DDR4). 0, 1 e 2 significam "desconhecido/outro": comum em DDR5 com BIOS ou Windows antigos.
SMBIOS_TIPOS_MEMORIA = {
    20: "DDR", 21: "DDR2", 22: "DDR2 FB-DIMM", 24: "DDR3", 26: "DDR4",
    27: "LPDDR", 28: "LPDDR2", 29: "LPDDR3", 30: "LPDDR4", 34: "DDR5", 35: "LPDDR5",
}
# Prefixos de part number dos fabricantes mais comuns, usados quando o SMBIOS não informa o tipo.
PREFIXOS_PART_NUMBER = (
    ("M321R", "DDR5"), ("M323R", "DDR5"), ("M324R", "DDR5"), ("M425R", "DDR5"),   # Samsung DDR5
    ("M378A", "DDR4"), ("M471A", "DDR4"), ("M393A", "DDR4"),                      # Samsung DDR4
    ("M378B", "DDR3"), ("M471B", "DDR3"),                                         # Samsung DDR3
    ("HMCG", "DDR5"), ("HMA", "DDR4"), ("HMT", "DDR3"),                           # SK Hynix
    ("MTC", "DDR5"), ("MTA", "DDR4"),                                             # Micron
    ("KF5", "DDR5"), ("KVR4", "DDR5"), ("KVR5", "DDR5"),                          # Kingston DDR5 (Fury / ValueRAM 4800+)
    ("KF4", "DDR4"), ("KF3", "DDR4"), ("KVR2", "DDR4"), ("KVR3", "DDR4"),         # Kingston DDR4
)


def tipo_memoria(smbios_type, speed_mhz=None, part=None) -> str | None:
    """Tipo do módulo de RAM: código SMBIOS > prefixo do part number > velocidade (DDR5 começa em 4800 MT/s)."""
    try:
        codigo = int(smbios_type) if smbios_type is not None else None
    except (TypeError, ValueError):
        codigo = None
    if codigo in SMBIOS_TIPOS_MEMORIA:
        return SMBIOS_TIPOS_MEMORIA[codigo]
    pn = re.sub(r"\s+", "", str(part or "")).upper()
    if pn:
        # Crucial: CT16G48C40U5 / CT8G48C40S5 = DDR5; CT8G4DFS8266 / CT16G4SFRA32A = DDR4.
        if re.match(r"^CT\d+G\d{2}C\d{2}[US]5", pn):
            return "DDR5"
        if re.match(r"^CT\d+G4[DS]", pn):
            return "DDR4"
        for prefixo, tipo in PREFIXOS_PART_NUMBER:
            if pn.startswith(prefixo):
                return tipo
    try:
        velocidade = int(speed_mhz) if speed_mhz else 0
    except (TypeError, ValueError):
        velocidade = 0
    if velocidade >= 4800:
        return "DDR5"
    return None


def tipo_memoria_predominante(modulos) -> str | None:
    """Tipo mais frequente entre os módulos (um pente sem informação não define o tipo da máquina)."""
    tipos = [m.get("type") for m in (modulos or []) if isinstance(m, dict) and m.get("type")]
    if not tipos:
        return None
    return max(set(tipos), key=lambda t: (tipos.count(t), -tipos.index(t)))


# -------------------------
# Linux (Ubuntu Server): processador, memória, sistema e discos
# -------------------------
def _modelo_cpu_linux(caminho="/proc/cpuinfo") -> str | None:
    try:
        with open(caminho, encoding="utf-8", errors="ignore") as f:
            for linha in f:
                if linha.lower().startswith("model name"):
                    return linha.split(":", 1)[1].strip() or None
    except Exception:
        pass
    return None


def nome_linux(caminho="/etc/os-release") -> str | None:
    """'Ubuntu 22.04.4 LTS' (PRETTY_NAME do os-release)."""
    try:
        with open(caminho, encoding="utf-8", errors="ignore") as f:
            for linha in f:
                if linha.startswith("PRETTY_NAME="):
                    return linha.split("=", 1)[1].strip().strip('"').strip("'") or None
    except Exception:
        pass
    return None


def modulos_ram_dmidecode(texto: str) -> list:
    """Módulos de RAM a partir de `dmidecode -t memory` (precisa de root; o serviço roda como root)."""
    modulos = []
    for bloco in re.split(r"\n(?=Handle )", texto or ""):
        if "Memory Device" not in bloco:
            continue
        campos = {}
        for linha in bloco.splitlines():
            if ":" in linha and linha.startswith("\t") and not linha.startswith("\t\t"):
                k, v = linha.strip().split(":", 1)
                campos[k.strip()] = v.strip()
        m = re.match(r"(\d+)\s*(MB|GB|TB)", campos.get("Size", ""), re.I)
        if not m:  # "No Module Installed"
            continue
        cap = float(m.group(1)) * {"MB": 1 / 1024, "GB": 1, "TB": 1024}[m.group(2).upper()]
        vel = re.match(r"(\d+)", campos.get("Configured Memory Speed") or campos.get("Speed") or "")
        tipo = (campos.get("Type") or "").strip()
        part = (campos.get("Part Number") or "").strip()
        modulo = {"capacity_gb": round(cap, 2), "speed_mhz": int(vel.group(1)) if vel else None,
                  "part": part if part and part.lower() not in ("unknown", "not specified") else None,
                  "smbios_type": None}
        tipo_ok = tipo.upper() if re.match(r"^(LP)?DDR\d$", tipo, re.I) else None
        modulo["type"] = tipo_ok or tipo_memoria(None, modulo["speed_mhz"], modulo["part"])
        modulos.append(modulo)
    return modulos


DISCOS_VIRTUAIS_LINUX = ("squashfs", "tmpfs", "devtmpfs", "overlay", "iso9660", "udf")


def disco_linux_relevante(device, mountpoint, fstype) -> bool:
    """Ignora snaps (/dev/loop, squashfs) e /boot, /boot/efi: no Ubuntu eles ficam sempre cheios
    e fariam o servidor aparecer com "disco 100%"."""
    dev, mnt, fs = str(device or ""), str(mountpoint or ""), str(fstype or "").lower()
    if fs in DISCOS_VIRTUAIS_LINUX or dev.startswith("/dev/loop"):
        return False
    if mnt.startswith(("/snap", "/var/snap")) or mnt == "/boot" or mnt.startswith("/boot/"):
        return False
    return True


def _collect_hardware_full():
    try:
        cpu_model = _modelo_cpu()

        # Uso de CPU
        cpu_percent = psutil.cpu_percent(interval=1)

        # Memória
        mem = psutil.virtual_memory()
        ram_total_gb = round(mem.total / (1024**3), 2)
        ram_used_percent = round(mem.percent, 1)

        ram_modules = []
        ram_type_hint = None
        try:
            if platform.system().lower().startswith("win"):
                try:
                    import wmi
                    w = wmi.WMI()
                    for m in w.Win32_PhysicalMemory():
                        try:
                            cap = int(getattr(m, "Capacity", 0))
                            speed = getattr(m, "Speed", None)
                            part = getattr(m, "PartNumber", "") or getattr(m, "SerialNumber", "")
                            smbios = getattr(m, "SMBIOSMemoryType", None) or getattr(m, "MemoryType", None)
                            module = {
                                "capacity_gb": round(cap / (1024**3), 2) if cap else None,
                                "speed_mhz": int(speed) if speed else None,
                                "part": str(part).strip() if part else None,
                                "smbios_type": int(smbios) if smbios else None
                            }
                            module["type"] = tipo_memoria(module["smbios_type"], module["speed_mhz"], module["part"])
                            ram_modules.append(module)
                        except Exception:
                            continue
                    ram_type_hint = tipo_memoria_predominante(ram_modules)
                except Exception:
                    pass
        except Exception:
            pass

        if not ram_modules and platform.system().lower().startswith("linux"):
            try:
                rc, out, _ = run_command(["dmidecode", "-t", "memory"], shell=False)
                if rc == 0 and out:
                    ram_modules = modulos_ram_dmidecode(out)
                    ram_type_hint = tipo_memoria_predominante(ram_modules)
            except Exception:
                pass

        if not ram_modules:
            ram_modules = [{"capacity_gb": ram_total_gb, "speed_mhz": None, "part": None, "smbios_type": None}]

        # Discos
        disks = []
        try:
            vistos = set()
            for p in psutil.disk_partitions(all=False):
                if not is_windows():
                    # bind mounts (snap, docker) repetem o mesmo device: fica so o primeiro ("/" vem antes)
                    if not disco_linux_relevante(p.device, p.mountpoint, p.fstype) or p.device in vistos:
                        continue
                    vistos.add(p.device)
                try:
                    usage = psutil.disk_usage(p.mountpoint)
                    disks.append({
                        "device": p.device,
                        "mountpoint": p.mountpoint,
                        "fstype": p.fstype,
                        "total_gb": round(usage.total / (1024**3), 2),
                        "used_gb": round(usage.used / (1024**3), 2),
                        "percent": round(usage.percent, 1),
                        "model": None,
                        "interface": None,
                        "media_type": None
                    })
                except Exception:
                    continue
        except Exception:
            disks = []

        system_name = platform.system().lower()

        # WINDOWS: PowerShell + CIM de reforço
        if system_name.startswith("win"):
            try:
                ps_cmd = (
                    'powershell -NoProfile -Command '
                    '"$res = @(); '
                    'Get-Volume | Where-Object { $_.DriveLetter -ne $null } | ForEach-Object { '
                    '    $vol = $_; '
                    '    $part = Get-Partition -DriveLetter $vol.DriveLetter -ErrorAction SilentlyContinue; '
                    '    if ($part) { $disk = Get-Disk -Number $part.DiskNumber -ErrorAction SilentlyContinue; '
                    '        $phys = $null; try { $phys = $disk | Get-PhysicalDisk -ErrorAction SilentlyContinue } catch {}; '
                    '        $obj = [PSCustomObject]@{ DriveLetter = $vol.DriveLetter; DiskNumber = ($part.DiskNumber); Model = ($disk.Model -join \',\'); '
                    '            MediaType = ($phys.MediaType -join \',\'); BusType = ($phys.BusType -join \',\'); FriendlyName = ($phys.FriendlyName -join \',\') }; '
                    '        $res += $obj } } ; $res | ConvertTo-Json -Depth 5"'
                )
                rc, out, err = run_command(ps_cmd, shell=True)
                drive_map = {}
                if rc == 0 and out:
                    try:
                        j = json.loads(out)
                        arr = j if isinstance(j, list) else [j]
                        for item in arr:
                            try:
                                dl = item.get("DriveLetter")
                                if not dl:
                                    continue
                                drive_map[ f"{str(dl).upper()}:" ] = {
                                    "model": item.get("Model"),
                                    "media_type": item.get("MediaType"),
                                    "interface": item.get("BusType"),
                                    "friendly": item.get("FriendlyName")
                                }
                            except Exception:
                                continue
                    except Exception:
                        logger.warning("PS Get-Volume/Get-Disk parse falhou. Saída (parcial): %s", (out or "")[:400])

                cim_cmd = (
                    'powershell -NoProfile -Command '
                    '"Get-CimInstance Win32_LogicalDisk -Filter \\"DriveType=3\\" | ForEach-Object { '
                    ' $ld = $_; '
                    ' $part = ($ld | Get-CimAssociatedInstance -ResultClassName Win32_DiskPartition); '
                    ' $drive = ($part | Get-CimAssociatedInstance -ResultClassName Win32_DiskDrive); '
                    ' [PSCustomObject]@{ DriveLetter = ($ld.DeviceID.TrimEnd(\':\')); Model = $drive.Model; InterfaceType = $drive.InterfaceType } '
                    '} | ConvertTo-Json -Depth 4"'
                )
                rc2, out2, err2 = run_command(cim_cmd, shell=True)
                cim_map = {}
                if rc2 == 0 and out2:
                    try:
                        j2 = json.loads(out2)
                        arr2 = j2 if isinstance(j2, list) else [j2]
                        for item in arr2:
                            try:
                                dl = item.get("DriveLetter")
                                if not dl:
                                    continue
                                cim_map[ f"{str(dl).upper()}:" ] = {
                                    "model": item.get("Model"),
                                    "interface": item.get("InterfaceType")
                                }
                            except Exception:
                                continue
                    except Exception:
                        logger.warning("CIM mapping parse falhou. Saída (parcial): %s", (out2 or "")[:400])

                for d in disks:
                    mp = (d.get("mountpoint") or "")
                    letter = None
                    if mp and len(mp) >= 1 and mp[0].isalpha():
                        letter = mp[0].upper() + ":"

                    info = drive_map.get(letter) if letter else None
                    if info:
                        media = (info.get("media_type") or "").strip()
                        bus = (info.get("interface") or "").strip()
                        model = (info.get("model") or "").strip()
                        if bus:
                            b = bus.lower()
                            if "nvme" in b:
                                d["interface"] = "NVMe"
                                d["media_type"] = "NVMe"
                            elif "sata" in b:
                                d["interface"] = "SATA"
                                d["media_type"] = d.get("media_type") or ("SSD" if "ssd" in media.lower() else None)
                            elif "usb" in b:
                                d["interface"] = "USB"
                        if media and not d.get("media_type"):
                            mlow = media.lower()
                            if "ssd" in mlow:
                                d["media_type"] = d.get("media_type") or "SSD"
                            elif "hdd" in mlow:
                                d["media_type"] = d.get("media_type") or "HDD"

                        if model:
                            d["model"] = model

                    if letter and (not d.get("model") or not d.get("interface")):
                        cinfo = cim_map.get(letter)
                        if cinfo:
                            if cinfo.get("model") and not d.get("model"):
                                d["model"] = cinfo["model"]
                            if cinfo.get("interface") and not d.get("interface"):
                                bus = str(cinfo["interface"]).upper()
                                d["interface"] = bus
                                if "NVME" in bus and not d.get("media_type"):
                                    d["media_type"] = "NVMe"

                for d in disks:
                    model = (d.get("model") or "").lower()
                    bus = (d.get("interface") or "").lower()
                    if not d.get("media_type"):
                        if "nvme" in model or "nvme" in bus:
                            d["media_type"] = "NVMe"
                            d["interface"] = d.get("interface") or "NVMe"
                        elif "ssd" in model:
                            d["media_type"] = "SSD"
                            d["interface"] = d.get("interface") or "SATA"
                        elif "hdd" in model or "hard" in model:
                            d["media_type"] = "HDD"
            except Exception as e:
                logger.exception("Erro enriquecendo disco (Windows): %s", e)

        # LINUX
        elif system_name.startswith("linux"):
            try:
                rc, out, err = run_command(["lsblk", "-J", "-o", "NAME,ROTA,TRAN,MODEL,SERIAL,MOUNTPOINT"], shell=False)
                if rc == 0 and out:
                    try:
                        j = json.loads(out)
                        def walk_lsblk(node, pai=None):
                            # partições e volumes LVM/RAID não têm modelo/transporte: herdam do disco pai
                            pai = pai or {}
                            items = {}
                            if isinstance(node, dict):
                                name = node.get("name")
                                mount = node.get("mountpoint")
                                rota = node.get("rota") if node.get("rota") is not None else pai.get("rota")
                                tran = node.get("tran") or pai.get("tran")
                                model = node.get("model") or pai.get("model")
                                serial = node.get("serial") or pai.get("serial")
                                meta = {"rota": rota, "tran": tran, "model": model, "serial": serial, "mountpoint": mount}
                                if name:
                                    items["/dev/" + name] = meta
                                    items["/dev/mapper/" + name] = meta
                                for c in node.get("children", []) or []:
                                    items.update(walk_lsblk(c, meta))
                            return items
                        mapping = {}
                        for block in (j.get("blockdevices") or []):
                            mapping.update(walk_lsblk(block))
                        for d in disks:
                            dev = d.get("device")
                            if not dev:
                                continue
                            entry = mapping.get(dev)
                            if not entry:
                                for _, meta in mapping.items():
                                    if meta.get("mountpoint") and meta.get("mountpoint") == d.get("mountpoint"):
                                        entry = meta
                                        break
                            if entry:
                                rota = entry.get("rota")
                                tran = entry.get("tran")
                                model = entry.get("model")
                                if rota is not None:
                                    try:
                                        if int(rota) == 1:
                                            d["media_type"] = "HDD"
                                        else:
                                            if tran and "nvme" in str(tran).lower():
                                                d["media_type"] = "NVMe"
                                            else:
                                                d["media_type"] = "SSD"
                                    except Exception:
                                        d["media_type"] = None
                                if tran:
                                    d["interface"] = str(tran).upper()
                                if model and not d.get("model"):
                                    d["model"] = model
                    except Exception:
                        logger.exception("Erro parse lsblk JSON: %s", out[:200] if out else "")
            except Exception:
                pass

        # Fallback/heurística final
        for d in disks:
            if not d.get("media_type"):
                model_guess = (str(d.get("model") or "") + " " + str(d.get("mountpoint") or "") + " " + str(d.get("device") or "")).lower()
                if "nvme" in model_guess:
                    d["media_type"] = "NVMe"
                    d["interface"] = d.get("interface") or "NVMe"
                elif "m.2" in model_guess or "m2" in model_guess or "ssd" in model_guess or "solid state" in model_guess:
                    d["media_type"] = "SSD"
                    d["interface"] = d.get("interface") or "SATA"
                elif "hdd" in model_guess or "hard" in model_guess:
                    d["media_type"] = "HDD"
                else:
                    try:
                        tot = float(d.get("total_gb") or 0)
                        d["media_type"] = "SSD" if (tot and tot <= 128) else (d.get("media_type") or "HDD")
                    except Exception:
                        d["media_type"] = d.get("media_type") or "HDD"

        # GPUs
        gpus = []
        try:
            if platform.system().lower().startswith("win"):
                try:
                    import wmi
                    w = wmi.WMI()
                    for v in w.Win32_VideoController():
                        name = getattr(v, "Name", None)
                        ram_mb = None
                        try:
                            ram_mb = int(getattr(v, "AdapterRAM", 0)) // (1024*1024) if getattr(v, "AdapterRAM", None) else None
                        except Exception:
                            ram_mb = None
                        vendor = getattr(v, "AdapterCompatibility", None) or None
                        integrated = False
                        if name and "intel" in name.lower() and "geforce" not in name.lower():
                            integrated = True
                        gpus.append({"name": name, "memory_mb": ram_mb, "vendor": vendor, "integrated": integrated})
                except Exception:
                    pass
            if not gpus and GPUtil:
                try:
                    for g in GPUtil.getGPUs():
                        name = getattr(g, "name", None)
                        mem = getattr(g, "memoryTotal", None) or getattr(g, "memoryTotalMB", None)
                        gpus.append({"name": name, "memory_mb": mem, "vendor": None, "integrated": False})
                except Exception:
                    pass
        except Exception:
            gpus = []

        uso_disco_io = _uso_disco_io()

        system = platform.system()
        release = platform.release()
        if system.lower().startswith("linux"):
            nome = nome_linux()
            if nome:  # "Ubuntu 22.04.4 LTS" no lugar de "Linux 5.15.0-..."
                system, release = nome, ""

        return {
            "cpu": {"model": cpu_model or platform.processor(), "percent": cpu_percent},
            "memory": {"total_gb": ram_total_gb, "used_percent": ram_used_percent, "modules": ram_modules, "type_hint": ram_type_hint},
            "disks": disks,
            "gpus": gpus,
            "os": {"system": system, "release": release},
            "disk_io": {"busy_percent": uso_disco_io}
        }
    except Exception as e:
        logger.exception("Erro coletando hardware aprimorado: %s", e)
        return {}

# -------------------------
# ping using system ping (cross-platform)
# -------------------------
def ping_host(host: str, timeout_sec: int = 3) -> float | None:
    try:
        system_name = platform.system().lower()
        if system_name.startswith("windows"):
            cmd = ["ping", "-n", "1", "-w", str(int(timeout_sec * 1000)), host]
        else:
            cmd = ["ping", "-c", "1", "-W", str(int(timeout_sec)), host]
        run_kwargs = {"stdout": subprocess.PIPE, "stderr": subprocess.PIPE, "text": True, "timeout": timeout_sec+2}
        if CREATE_NO_WINDOW:
            run_kwargs["creationflags"] = CREATE_NO_WINDOW
        p = subprocess.run(cmd, **run_kwargs)
        out = (p.stdout or "") + (p.stderr or "")
        if p.returncode != 0:
            return None
        # EN: "time=12ms" / "time<1ms" | PT-BR: "tempo=12ms" / "tempo<1ms"
        m = re.search(r"(?:time|tempo)\s*[=<]\s*(\d+(?:[.,]\d+)?)\s*ms", out, re.IGNORECASE)
        if not m:
            m = re.search(r"Tempo de resposta =\s*(\d+)\s*ms", out, re.IGNORECASE)
        if m:
            return float(m.group(1).replace(",", "."))
        return None
    except Exception:
        return None

def run_speedtest_measurement(prefer_module=True, timeout_sec=None):
    """Mede ping/download/upload (internet_speed). Nunca levanta exceção."""
    try:
        return measure_internet()
    except Exception as e:
        logger.exception("Erro executando a medição de internet")
        return {"download_mbps": None, "upload_mbps": None, "ping_ms": None,
                "download_fonte": None, "error": str(e)}

def _ping_icmp_medio(alvos=("1.1.1.1", "8.8.8.8"), amostras=3) -> float | None:
    """Reserva para quando o ping TCP falha (ex.: porta 443 bloqueada)."""
    valores = []
    for alvo in alvos:
        for _ in range(amostras):
            v = ping_host(alvo, timeout_sec=2)
            if v is not None:
                valores.append(v)
        if valores:
            break
    return round(sum(valores) / len(valores), 2) if valores else None

# -------------------------
# Measurement orchestration
# -------------------------
def perform_network_measurements(duration_secs: int = MEASUREMENT_DURATION_SEC, ping_interval: int = PING_INTERVAL_SEC) -> dict:
    """
    Executa uma medição completa. duration_secs/ping_interval são mantidos por compatibilidade:
    a duração agora é controlada por internet_speed (janela de tempo e teto de volume).
    """
    st_res = run_speedtest_measurement(prefer_module=True, timeout_sec=duration_secs)
    download_mbps = st_res.get("download_mbps")
    upload_mbps = st_res.get("upload_mbps")
    speed_error = st_res.get("error")
    avg_ping = st_res.get("ping_ms")
    ping_count = 1 if avg_ping is not None else 0

    if avg_ping is None:
        avg_ping = _ping_icmp_medio()
        ping_count = 1 if avg_ping is not None else 0

    if avg_ping is not None:
        avg_ping = round(float(avg_ping), 2)

    logger.info("Measurement result: ping=%s download=%s (fonte=%s) upload=%s error=%s",
                avg_ping, download_mbps, st_res.get("download_fonte"), upload_mbps, speed_error)
    return {
        "avg_ping_ms": avg_ping,
        "ping_count": ping_count,
        "download_mbps": download_mbps,
        "upload_mbps": upload_mbps,
        "download_fonte": st_res.get("download_fonte"),
        "speed_error": speed_error,
    }

# -------------------------
# Install helpers (Windows)
# -------------------------
def ensure_install_dir():
    """Garante a pasta de instalação e permissões de escrita para o instalador.

    Em Windows em PT-BR o nome do grupo pode variar, então usamos SIDs:
    - S-1-5-32-544 = Administrators / Administradores
    - S-1-5-18 = SYSTEM
    O "/T" também corrige arquivos já existentes, como .env antigo/read-only.
    """
    os.makedirs(INSTALL_DIR, exist_ok=True)
    if is_windows():
        try:
            run_command(["attrib", "-R", os.path.join(INSTALL_DIR, "*"), "/S", "/D"], shell=True)
        except Exception:
            pass
        try:
            run_command(["icacls", INSTALL_DIR, "/inheritance:e", "/T", "/C"])
            run_command(["icacls", INSTALL_DIR, "/grant", "*S-1-5-32-544:(OI)(CI)F", "/T", "/C"])
            run_command(["icacls", INSTALL_DIR, "/grant", "*S-1-5-18:(OI)(CI)F", "/T", "/C"])
        except Exception as e:
            logger.warning("Não foi possível ajustar permissões de %s: %s", INSTALL_DIR, e)

def _force_writable_file(path):
    """Remove somente-leitura e tenta liberar ACL do arquivo antes de sobrescrever."""
    try:
        if os.path.exists(path):
            os.chmod(path, 0o666)
    except Exception:
        pass
    if is_windows():
        try:
            run_command(["attrib", "-R", path], shell=True)
        except Exception:
            pass
        try:
            run_command(["icacls", path, "/grant", "*S-1-5-32-544:F", "/C"])
            run_command(["icacls", path, "/grant", "*S-1-5-18:F", "/C"])
        except Exception:
            pass

PARAR_FLAG = os.path.join(INSTALL_DIR, "parar.flag")


def pedido_de_parada(inicio: float) -> bool:
    """O instalador cria parar.flag para o agente sair sozinho. Só vale flag criada DEPOIS que este agente iniciou,
    para uma flag esquecida nunca impedir o agente de rodar."""
    try:
        return os.path.getmtime(PARAR_FLAG) > inicio
    except OSError:
        return False


def exe_liberado(path=None) -> bool:
    """True se o .exe pode ser sobrescrito (nenhum processo executando). Um .exe em execução não abre para escrita."""
    path = path or INSTALL_PATH
    if not os.path.exists(path):
        return True
    try:
        os.chmod(path, 0o666)
    except Exception:
        pass
    try:
        with open(path, "r+b"):
            return True
    except OSError:
        return False


def _esperar_exe_liberado(timeout) -> bool:
    fim = time.time() + timeout
    while not exe_liberado():
        if time.time() >= fim:
            return False
        time.sleep(0.5)
    return True


def parar_agente() -> bool:
    """Para o agente que está rodando antes de reinstalar ou desinstalar.

    Motivo: desde a 2.2.0 o instalador deixa o agente rodando no fim; numa segunda execução (repetir após erro,
    reinstalar) o LuAr.exe está em uso e o Windows recusa sobrescrevê-lo ("Permission denied").
    Em máquina sem agente rodando nada disto é executado (instalação idêntica à 2.1.0).
    Ordem, da mais gentil para a mais forte, sem varrer os processos da máquina:
      1. parar.flag: o agente 2.2.0+ sai sozinho em ~1 s;
      2. schtasks /End: o Agendador encerra a tarefa (agente antigo);
      3. taskkill pelo nome LuAr.exe, exceto o próprio instalador (sobra do processo filho do PyInstaller)."""
    if not is_windows() or exe_liberado():
        return True
    logger.info("Agente em execução; parando antes de instalar.")
    try:
        try:
            with open(PARAR_FLAG, "w", encoding="utf-8") as f:
                f.write(str(time.time()))
        except Exception as e:
            logger.warning("Não foi possível criar %s: %s", PARAR_FLAG, e)
        if _esperar_exe_liberado(15):
            logger.info("Agente parou pelo pedido de parada.")
            return True
        run_command(["schtasks", "/End", "/TN", TASK_NAME])
        if _esperar_exe_liberado(10):
            logger.info("Agente parou pelo Agendador de Tarefas.")
            return True
        run_command(["taskkill", "/F", "/FI", "IMAGENAME eq LuAr.exe",
                     "/FI", f"PID ne {os.getpid()}", "/FI", f"PID ne {os.getppid()}"])
        if _esperar_exe_liberado(10):
            logger.info("Agente parou pelo taskkill.")
            return True
        logger.warning("O agente continua com %s aberto.", INSTALL_PATH)
        return False
    finally:
        try:
            os.remove(PARAR_FLAG)
        except Exception:
            pass


def _mesmo_conteudo(a, b) -> bool:
    try:
        if os.path.getsize(a) != os.path.getsize(b):
            return False
        import hashlib
        def h(caminho):
            d = hashlib.sha256()
            with open(caminho, "rb") as f:
                for parte in iter(lambda: f.read(1 << 20), b""):
                    d.update(parte)
            return d.digest()
        return h(a) == h(b)
    except Exception:
        return False


def _limpar_exes_antigos():
    try:
        for nome in os.listdir(INSTALL_DIR):
            if nome.startswith(INSTALL_EXE_NAME + ".old-"):
                try:
                    os.remove(os.path.join(INSTALL_DIR, nome))
                except Exception:
                    pass
    except Exception:
        pass


def copy_self_to_install():
    try:

        src = sys.executable if getattr(sys, "frozen", False) else os.path.abspath(sys.argv[0])

        ensure_install_dir()

        _limpar_exes_antigos()
        if os.path.exists(INSTALL_PATH) and _mesmo_conteudo(src, INSTALL_PATH):
            logger.info("%s já é esta versão; cópia dispensada.", INSTALL_PATH)
        else:
            if os.path.exists(INSTALL_PATH):
                try:
                    os.chmod(INSTALL_PATH, 0o666)
                except Exception:
                    pass
            try:
                shutil.copy2(src, INSTALL_PATH)
            except PermissionError:
                # Ainda em uso: um .exe em execução não pode ser sobrescrito, mas pode ser renomeado.
                antigo = INSTALL_PATH + f".old-{int(time.time())}"
                logger.warning("%s em uso; renomeando para %s e copiando de novo.", INSTALL_PATH, antigo)
                os.replace(INSTALL_PATH, antigo)
                shutil.copy2(src, INSTALL_PATH)

        #
        # Copia resources
        #

        if getattr(sys, "frozen", False):
            resources_src = pathlib.Path(sys.executable).parent / "resources"
        else:
            resources_src = pathlib.Path(__file__).parent / "resources"

        resources_dst = pathlib.Path(INSTALL_DIR) / "resources"

        if resources_src.exists():
            logger.info("resources_src = %s", resources_src)
            logger.info("resources_src.exists = %s", resources_src.exists())

            if resources_dst.exists():
                shutil.rmtree(resources_dst)

            logger.info("Copiando resources para %s", resources_dst)
            shutil.copytree(resources_src, resources_dst)

        logger.info("Copiado agente para %s", INSTALL_PATH)

        return True, None

    except PermissionError as pe:

        logger.exception("Permissão negada ao copiar agente")

        return False, (f"Sem permissão para gravar {INSTALL_PATH} ({pe}). O agente antigo pode estar rodando: "
                       f"reinicie a máquina e rode o instalador de novo.")

    except Exception as e:

        logger.exception("Erro ao copiar agente")

        return False, str(e)

def _download_urls_validas() -> str:
    """DOWNLOAD_TEST_URLS sem as URLs antigas que não funcionam (Hetzner, thinkbroadband...)."""
    urls = [u.strip() for u in (DOWNLOAD_TEST_URLS or "").split(",") if u.strip()]
    return ",".join(u for u in urls if not any(m in u for m in URLS_MORTAS))

def write_env_example(overwrite=False):
    try:
        env_path = os.path.join(INSTALL_DIR, ".env")
        if os.path.exists(env_path) and not overwrite:
            return True, None
        content = f"""DB_HOST={DB_HOST}
DB_PORT={DB_PORT}
DB_NAME={DB_NAME}
DB_USER={DB_USER}
DB_PASS={DB_PASS}
AGENT_INTERVAL_SEC={AGENT_INTERVAL_SEC}
MEASUREMENT_DURATION_SEC={MEASUREMENT_DURATION_SEC}
PING_INTERVAL_SEC={PING_INTERVAL_SEC}
DOWNLOAD_TEST_URLS={_download_urls_validas()}
AGENT_LOG_DIR={LOG_DIR}
AGENT_UNIDADE_DETECT=False
# A unidade do LuAr é definida somente pela seleção manual salva em unidade.json.
"""
        ensure_install_dir()
        _force_writable_file(env_path)
        tmp_path = env_path + ".tmp"
        with open(tmp_path, "w", encoding="utf-8") as f:
            f.write(content)
        if os.path.exists(env_path):
            try:
                os.replace(tmp_path, env_path)
            except PermissionError:
                _force_writable_file(env_path)
                os.remove(env_path)
                os.replace(tmp_path, env_path)
        else:
            os.replace(tmp_path, env_path)
        _force_writable_file(env_path)
        logger.info(".env escrito em %s", env_path)
        return True, None
    except Exception as e:
        logger.exception("Erro escrevendo .env: %s", e)
        try:
            tmp_path = os.path.join(INSTALL_DIR, ".env.tmp")
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
        except Exception:
            pass
        return False, str(e)

def task_xml() -> str:
    """Definição da tarefa. Pelo XML dá para desligar o que o `schtasks /Create` comum deixa ligado:
    - Condições > Energia: iniciar só na tomada / parar ao passar para bateria (notebooks ficavam sem agente);
    - limite de execução de 72 h (o agente roda sem parar e era encerrado depois de 3 dias ligado)."""
    from xml.sax.saxutils import escape
    return f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo>
    <Author>LuAr</Author>
    <Description>LuAr {escape(AGENT_VERSION)} - agente de monitoramento de rede e hardware</Description>
  </RegistrationInfo>
  <Triggers>
    <BootTrigger>
      <Enabled>true</Enabled>
    </BootTrigger>
  </Triggers>
  <Principals>
    <Principal id="Author">
      <UserId>S-1-5-18</UserId>
      <RunLevel>HighestAvailable</RunLevel>
    </Principal>
  </Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <AllowHardTerminate>true</AllowHardTerminate>
    <StartWhenAvailable>true</StartWhenAvailable>
    <RunOnlyIfNetworkAvailable>false</RunOnlyIfNetworkAvailable>
    <IdleSettings>
      <StopOnIdleEnd>false</StopOnIdleEnd>
      <RestartOnIdle>false</RestartOnIdle>
    </IdleSettings>
    <AllowStartOnDemand>true</AllowStartOnDemand>
    <Enabled>true</Enabled>
    <Hidden>false</Hidden>
    <RunOnlyIfIdle>false</RunOnlyIfIdle>
    <WakeToRun>false</WakeToRun>
    <ExecutionTimeLimit>PT0S</ExecutionTimeLimit>
    <Priority>7</Priority>
    <RestartOnFailure>
      <Interval>PT1M</Interval>
      <Count>3</Count>
    </RestartOnFailure>
  </Settings>
  <Actions Context="Author">
    <Exec>
      <Command>{escape(INSTALL_PATH)}</Command>
      <Arguments>--run-daemon</Arguments>
    </Exec>
  </Actions>
</Task>
"""


def _create_schtask_xml():
    """Cria a tarefa a partir do XML (UTF-16, como o schtasks espera). Retorna (rc, out, err)."""
    fd, xml_path = tempfile.mkstemp(prefix="luar_task_", suffix=".xml")
    os.close(fd)
    try:
        with open(xml_path, "w", encoding="utf-16") as f:
            f.write(task_xml())
        return run_command(["schtasks", "/Create", "/TN", TASK_NAME, "/XML", xml_path, "/F"])
    finally:
        try:
            os.remove(xml_path)
        except Exception:
            pass


def start_schtask():
    """Inicia a tarefa agora, sem esperar o próximo boot."""
    if not is_windows():
        return False, "Apenas Windows"
    rc, out, err = run_command(["schtasks", "/Run", "/TN", TASK_NAME])
    if rc == 0:
        logger.info("Tarefa %s iniciada.", TASK_NAME)
        return True, None
    logger.error("Falha ao iniciar a tarefa %s: %s %s", TASK_NAME, out, err)
    return False, (err or out or f"código {rc}").strip()


def create_schtask():
    if not is_windows():
        return False, "Apenas Windows"
    if not os.path.exists(INSTALL_PATH):
        return False, f"Install path não encontrado: {INSTALL_PATH}"
    rc, out, err = _create_schtask_xml()
    if rc == 0:
        logger.info("Scheduled task criada via XML (sem condições de bateria, sem limite de tempo): %s", TASK_NAME)
        _remove_run_key_fallback()
        return True, None
    logger.warning("Criação da tarefa via XML falhou (%s %s); tentando o comando simples.", out, err)
    cmd = f'schtasks /Create /SC ONSTART /TN "{TASK_NAME}" /TR "\\"{INSTALL_PATH}\\" --run-daemon" /RL HIGHEST /F /RU SYSTEM'
    rc, out, err = run_command(cmd, shell=True)
    if rc == 0:
        logger.info("Scheduled task criada: %s", TASK_NAME)
        logger.warning("Tarefa criada sem XML: as condições de energia ficaram no padrão do Windows.")
        # Garante um único agente: remove um fallback de Run que possa ter sido gravado antes.
        _remove_run_key_fallback()
        return True, None
    try:
        import winreg
        key = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Run", 0, winreg.KEY_WRITE)
        winreg.SetValueEx(key, "LuAr", 0, winreg.REG_SZ, f'"{INSTALL_PATH}" --run-daemon')
        winreg.CloseKey(key)
        logger.info("Fallback: Registro HKLM Run gravado.")
        return True, "registry_fallback"
    except Exception as e:
        logger.exception("Fallback registry falhou: %s", e)
    return False, f"Failed to create scheduled task: {err}"

RUN_KEY_PATH = r"SOFTWARE\Microsoft\Windows\CurrentVersion\Run"

def _remove_run_key_fallback():
    """Remove o valor 'LuAr' de HKLM\\...\\Run (fallback antigo). Sem isso, a tarefa e o Run sobem dois agentes."""
    try:
        import winreg
        key = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, RUN_KEY_PATH, 0, winreg.KEY_SET_VALUE)
        try:
            winreg.DeleteValue(key, "LuAr")
            logger.info("Fallback HKLM Run removido.")
        except FileNotFoundError:
            pass
        finally:
            winreg.CloseKey(key)
    except Exception as e:
        logger.warning("Não foi possível remover o fallback HKLM Run: %s", e)

def delete_schtask():
    if not is_windows():
        return False, "Apenas Windows"
    rc, out, err = run_command(["schtasks", "/Delete", "/TN", TASK_NAME, "/F"])
    if rc == 0:
        logger.info("Scheduled task deletada: %s", TASK_NAME)
        return True, None
    if err and ("could not find" in err.lower() or "não pode encontrar" in err.lower() or "não encontrado" in err.lower()):
        return True, None
    logger.error("Erro ao deletar scheduled task: %s %s", out, err)
    return False, err

def install_procedure(overwrite_env=False):
    if is_windows() and not is_admin():
        return False, "Instalação requer privilégios de Administrador."
    parar_agente()
    ok, err = copy_self_to_install()
    if not ok:
        return False, f"Falha ao copiar exe: {err}"
    ok2, err2 = write_env_example(overwrite=overwrite_env)
    if not ok2:
        return False, f"Falha gravar .env: {err2}"
    ok3, err3 = create_schtask()
    if not ok3:
        return False, f"Falha criar scheduled task: {err3}"
    return True, None

def uninstall_procedure():
    parar_agente()
    ok, err = delete_schtask()
    if not ok:
        return False, f"Falha deletar scheduled task: {err}"
    _remove_run_key_fallback()
    try:
        if os.path.exists(INSTALL_PATH):
            try:
                os.remove(INSTALL_PATH)
            except PermissionError:
                # Ainda em uso: renomeia (some no próximo boot/instalação) para a desinstalação não falhar.
                os.replace(INSTALL_PATH, INSTALL_PATH + f".old-{int(time.time())}")
        _limpar_exes_antigos()
        for leftover in (os.path.join(INSTALL_DIR, ".env"), UNIDADE_CONFIG_PATH, os.path.join(INSTALL_DIR, ".env.tmp")):
            if os.path.exists(leftover):
                os.remove(leftover)
        resources_dir = os.path.join(INSTALL_DIR, "resources")
        if os.path.isdir(resources_dir):
            shutil.rmtree(resources_dir, ignore_errors=True)
        try:
            os.rmdir(INSTALL_DIR)
        except Exception:
            pass
        logger.info("Removido install files.")
        return True, None
    except Exception as e:
        logger.exception("Erro uninstall: %s", e)
        return False, str(e)

# -------------------------
# Main loop
# -------------------------
def _hardware_worker(hostname, unidade):
    logger.info("Hardware worker started (interval=%s)", HARDWARE_INTERVAL_SEC)
    banco = _ConexaoReutilizavel()
    while True:
        try:
            if shutdown_event.is_set():
                logger.info("Hardware worker stopping due to shutdown_event.")
                break
            hw = collect_hardware_info()
            try:
                conn = banco.obter()
                maquina_id = upsert_maquina(conn, hostname, unidade_id=unidade) if conn else None
                if maquina_id and hw:
                    uso_cpu_percent = safe_float(hw.get("cpu", {}).get("percent"))
                    uso_ram_percent = safe_float(hw.get("memory", {}).get("used_percent"))
                    disks = hw.get("disks", []) or []
                    uso_disco_percent = None
                    disco_total = None
                    if disks:
                        try:
                            usos = [safe_float(d.get("percent")) for d in disks if d.get("percent") is not None]
                            usos = [u for u in usos if u is not None]
                            uso_disco_percent = max(usos) if usos else None
                            disco_total = safe_float(sum(d.get("total_gb", 0) for d in disks))
                        except Exception:
                            uso_disco_percent = None
                            disco_total = None
                    ram_total = safe_float(hw.get("memory", {}).get("total_gb"))
                    sistema_operacional = f"{hw.get('os', {}).get('system','')} {hw.get('os', {}).get('release','')}".strip()
                    modelo_cpu = hw.get("cpu", {}).get("model")
                    ram_info = json.dumps(hw.get("memory", {}), ensure_ascii=False)
                    disco_info = json.dumps(disks, ensure_ascii=False)
                    gpu_info = json.dumps(hw.get("gpus", []), ensure_ascii=False)

                    # Apenas I/O de disco
                    uso_disco_io = safe_float(((hw.get('disk_io') or {})).get('busy_percent'))

                    if not is_windows():
                        tipo_dispositivo = "servidor"
                    else:
                        try:
                            tipo_dispositivo = "notebook" if getattr(psutil, 'sensors_battery', lambda: None)() is not None else "desktop"
                        except Exception:
                            tipo_dispositivo = "desktop"
                    try:
                        insert_monitoramento_hardware(
                            conn,
                            maquina_id,
                            uso_cpu_percent,
                            uso_ram_percent,
                            uso_disco_percent,
                            ram_total,
                            disco_total,
                            sistema_operacional,
                            modelo_cpu,
                            ram_info,
                            disco_info,
                            gpu_info,
                            tipo_dispositivo,
                            uso_disco_io=uso_disco_io
                        )
                    except Exception:
                        logger.exception("Erro insert_monitoramento_hardware in hardware worker")
                        banco.descartar()
            except Exception:
                logger.exception("Hardware worker DB error")
                banco.descartar()
        except Exception:
            logger.exception("Unexpected error in hardware worker")
        if shutdown_event.wait(HARDWARE_INTERVAL_SEC):
            break
    banco.descartar()

def _network_worker(hostname, unidade):
    logger.info("Network worker started (measure duration=%s, pause=%s)", MEASUREMENT_DURATION_SEC, NETWORK_PAUSE_SEC)
    while True:
        try:
            if shutdown_event.is_set():
                logger.info("Network worker stopping due to shutdown_event.")
                break
            if NETWORK_JITTER_SEC > 0:
                shutdown_event.wait(random.uniform(0, NETWORK_JITTER_SEC))
                if shutdown_event.is_set():
                    break
            try:
                measure = perform_network_measurements(duration_secs=MEASUREMENT_DURATION_SEC, ping_interval=PING_INTERVAL_SEC)
                avg_ping_ms = measure.get("avg_ping_ms")
                download_mbps = measure.get("download_mbps")
                upload_mbps = measure.get("upload_mbps")
                if measure.get("speed_error"):
                    logger.warning("Speedtest: %s", measure.get("speed_error"))
            except Exception:
                logger.exception("Error performing network measurements")
                avg_ping_ms = None
                download_mbps = None
                upload_mbps = None

            conn = None
            try:
                conn = get_db_connection()
                maquina_id = upsert_maquina(conn, hostname, unidade_id=unidade) if conn else None
                if maquina_id:
                    try:
                        ip = get_local_ip()
                        tipo_conn = get_connection_type(ip)
                        logger.info("Detected connection type: %s (ip=%s)", tipo_conn, ip)
                        insert_testes_internet(
                            conn,
                            maquina_id,
                            download=download_mbps,
                            upload=upload_mbps,
                            ping=avg_ping_ms,
                            timestamp_val=agora_br(),
                            tipo_conexao=tipo_conn,
                            ip=ip
                        )
                    except Exception:
                        logger.exception("Erro insert_testes_internet in network worker")
            except Exception:
                logger.exception("Network worker DB error")
            finally:
                if conn:
                    try:
                        conn.close()
                    except Exception:
                        pass
        except Exception:
            logger.exception("Unexpected error in network worker")
        if shutdown_event.wait(NETWORK_PAUSE_SEC):
            break

def main_loop():
    hostname = get_hostname()
    logger.info("Agent starting in continuous mode. versao=%s hostname=%s", AGENT_VERSION, hostname)

    unidade = read_unidade_config()
    if unidade is not None:
        logger.info("Usando unidade selecionada manualmente em %s: %s", UNIDADE_CONFIG_PATH, unidade)
    else:
        unidade = None
        logger.warning("Nenhuma unidade selecionada em %s. Execute o instalador visual ou use --select-unidade.", UNIDADE_CONFIG_PATH)

    th_hw = threading.Thread(target=_hardware_worker, args=(hostname, unidade), daemon=True)
    th_net = threading.Thread(target=_network_worker, args=(hostname, unidade), daemon=True)
    th_hw.start()
    # LUAR_MEDIR_INTERNET=0 no .env: só hardware (opção do instalador Linux, para servidores de banco)
    if os.getenv("LUAR_MEDIR_INTERNET", "1").strip().lower() in ("0", "false", "nao", "não", "n"):
        logger.info("Medição de internet desligada (LUAR_MEDIR_INTERNET=0): só hardware.")
    else:
        th_net.start()
    inicio = time.time()

    try:
        while True:
            time.sleep(1)
            if pedido_de_parada(inicio):
                logger.info("Pedido de parada do instalador recebido (%s); encerrando.", PARAR_FLAG)
                shutdown_event.set()
                th_hw.join(timeout=3)
                if th_net.is_alive():  # não inicia com LUAR_MEDIR_INTERNET=0
                    th_net.join(timeout=3)
                return
    except KeyboardInterrupt:
        logger.info("KeyboardInterrupt received, signaling shutdown to workers.")
        shutdown_event.set()
        th_hw.join(timeout=5)
        if th_net.is_alive():  # não inicia com LUAR_MEDIR_INTERNET=0
            th_net.join(timeout=5)
        logger.info("Workers stopped, exiting.")


def write_runtime_config(db_host=None, db_port=None, db_name=None, db_user=None, db_pass=None, overwrite=True):
    """Grava as configurações reais escolhidas no instalador visual."""
    global DB_HOST, DB_PORT, DB_NAME, DB_USER, DB_PASS
    if db_host:
        DB_HOST = str(db_host).strip()
        os.environ["DB_HOST"] = DB_HOST
    if db_port:
        DB_PORT = int(str(db_port).strip())
        os.environ["DB_PORT"] = str(DB_PORT)
    if db_name:
        DB_NAME = str(db_name).strip()
        os.environ["DB_NAME"] = DB_NAME
    if db_user:
        DB_USER = str(db_user).strip()
        os.environ["DB_USER"] = DB_USER
    if db_pass is not None:
        DB_PASS = str(db_pass)
        os.environ["DB_PASS"] = DB_PASS
    return write_env_example(overwrite=overwrite)


def run_once_cycle(duration_secs=None, ping_interval=None):
    """Executa um ciclo de teste e inserção no banco. Usado pelo CLI e pelo instalador visual."""
    duration_secs = int(duration_secs or MEASUREMENT_DURATION_SEC)
    ping_interval = int(ping_interval or PING_INTERVAL_SEC)
    # Falha cedo: se o banco não responde, não faz a medição de 1 minuto à toa.
    get_db_connection().close()
    ip = get_local_ip()
    unidade = read_unidade_config()
    if unidade is not None:
        logger.info("Run-once usando unidade selecionada manualmente: %s", unidade)
    else:
        logger.warning("Run-once sem unidade configurada. Execute o instalador visual ou use --select-unidade.")

    hw = collect_hardware_info()
    measure = perform_network_measurements(duration_secs=duration_secs, ping_interval=ping_interval)
    avg_ping_ms = measure.get("avg_ping_ms")
    download_mbps = measure.get("download_mbps")
    upload_mbps = measure.get("upload_mbps")
    if measure.get("speed_error"):
        logger.warning("Speedtest/fallback: %s", measure.get("speed_error"))

    conn = get_db_connection()
    try:
        nome_maquina = get_hostname()
        maquina_id = upsert_maquina(conn, nome_maquina, unidade_id=unidade)
        disks = hw.get("disks", []) or []
        uso_disco_percent = None
        disco_total = None
        if disks:
            usos = [safe_float(d.get("percent")) for d in disks if d.get("percent") is not None]
            usos = [u for u in usos if u is not None]
            uso_disco_percent = max(usos) if usos else None
            disco_total = safe_float(sum(safe_float(d.get("total_gb")) or 0 for d in disks))
        try:
            tipo_dispositivo = "notebook" if getattr(psutil, "sensors_battery", lambda: None)() is not None else "desktop"
        except Exception:
            tipo_dispositivo = "desktop"
        insert_monitoramento_hardware(
            conn,
            maquina_id,
            safe_float(hw.get("cpu", {}).get("percent")),
            safe_float(hw.get("memory", {}).get("used_percent")),
            uso_disco_percent,
            safe_float(hw.get("memory", {}).get("total_gb")),
            disco_total,
            f"{hw.get('os', {}).get('system','')} {hw.get('os', {}).get('release','')}".strip(),
            hw.get("cpu", {}).get("model"),
            json.dumps(hw.get("memory", {}), ensure_ascii=False),
            json.dumps(disks, ensure_ascii=False),
            json.dumps(hw.get("gpus", []), ensure_ascii=False),
            tipo_dispositivo,
            uso_disco_io=safe_float(((hw.get("disk_io") or {})).get("busy_percent")),
        )
        ip = get_local_ip()
        insert_testes_internet(
            conn,
            maquina_id,
            download=download_mbps,
            upload=upload_mbps,
            ping=avg_ping_ms,
            timestamp_val=agora_br(),
            tipo_conexao=get_connection_type(ip),
            ip=ip,
        )
        logger.info("Run-once completo para maquina_id=%s", maquina_id)
        return True, {"maquina_id": maquina_id, "download": download_mbps, "upload": upload_mbps, "ping": avg_ping_ms, "ip": ip}
    finally:
        try:
            conn.close()
        except Exception:
            pass


def relaunch_as_admin(extra_args=None):
    if not is_windows() or is_admin():
        return False
    try:
        import ctypes
        params = " ".join([f'"{a}"' if " " in str(a) else str(a) for a in (extra_args or sys.argv[1:])])
        ctypes.windll.shell32.ShellExecuteW(None, "runas", sys.executable, params, None, 1)
        return True
    except Exception as e:
        logger.exception("Falha ao solicitar elevação: %s", e)
        return False


def icone_path() -> str | None:
    """Ícone do instalador = o mesmo do .exe. No onefile o .ico vem em sys._MEIPASS (--add-data);
    sem ele, o Tk aceita o próprio .exe e extrai o ícone embutido."""
    candidatos = []
    base = getattr(sys, "_MEIPASS", None)
    if base:
        candidatos.append(os.path.join(base, "luar_icon.ico"))
    candidatos.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), "luar_icon.ico"))
    for c in candidatos:
        if os.path.exists(c):
            return c
    if getattr(sys, "frozen", False):
        return sys.executable
    return None


def _aplicar_icone(janela):
    """Aplica o ícone do LuAr à janela e, com default=, às caixas de mensagem filhas."""
    if is_windows():
        try:
            import ctypes
            # Sem um AppUserModelID próprio a barra de tarefas agrupa como "pythonw/Tk" e mostra a pena.
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("LuAr.Agente")
        except Exception:
            pass
    caminho = icone_path()
    if not caminho:
        return
    try:
        janela.iconbitmap(default=caminho)
    except Exception:
        try:
            janela.iconbitmap(caminho)
        except Exception:
            pass


# Paleta do painel (dashboard/ui.py)
TEMA = {
    "bg": "#070b12", "surface": "#0e1521", "surface2": "#131c2b", "border": "#1f2a3d", "border_hi": "#2b3a55",
    "text": "#e6edf7", "muted": "#8b98ad", "dim": "#56637a",
    "accent": "#22d3ee", "accent_hi": "#67e8f9", "accent_ink": "#04121a", "violet": "#8b5cf6",
    "good": "#0ca30c", "critical": "#d03b3b",
}


def launch_installer_gui():
    """Assistente visual do instalador: banco > unidade > instalação > teste."""
    try:
        import tkinter as tk
        from tkinter import ttk, messagebox
    except Exception as e:
        print("Tkinter indisponível. Use: LuAr.exe --install --select-unidade --run-once")
        logger.exception("Tkinter indisponível: %s", e)
        return 1

    if is_windows() and not is_admin():
        if relaunch_as_admin([]):
            return 0
        aviso = tk.Tk(); aviso.withdraw(); _aplicar_icone(aviso)
        messagebox.showerror("LuAr", "A instalação precisa ser executada como Administrador.")
        aviso.destroy()
        return 1

    T = TEMA
    FONTE = "Segoe UI"
    root = tk.Tk()
    root.title(f"LuAr · Instalação do agente {AGENT_VERSION}")
    root.configure(bg=T["bg"])
    largura, altura = 720, 620
    try:
        x = (root.winfo_screenwidth() - largura) // 2
        y = (root.winfo_screenheight() - altura) // 3
        root.geometry(f"{largura}x{altura}+{max(x, 0)}+{max(y, 0)}")
    except Exception:
        root.geometry(f"{largura}x{altura}")
    root.resizable(False, False)
    _aplicar_icone(root)
    if is_windows():
        try:  # barra de título escura (Windows 10 2004+ / 11)
            import ctypes
            root.update_idletasks()
            hwnd = ctypes.windll.user32.GetParent(root.winfo_id())
            valor = ctypes.c_int(1)
            for atributo in (20, 19):
                if ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, atributo, ctypes.byref(valor), ctypes.sizeof(valor)) == 0:
                    break
        except Exception:
            pass

    # ---------------------------------------------------------------- estilos
    style = ttk.Style(root)
    try:
        style.theme_use("clam")
    except Exception:
        pass
    style.configure(".", background=T["bg"], foreground=T["text"], font=(FONTE, 10),
                    bordercolor=T["border"], lightcolor=T["surface"], darkcolor=T["surface"],
                    troughcolor=T["surface2"], focuscolor=T["accent"], selectbackground=T["accent"],
                    selectforeground=T["accent_ink"], insertcolor=T["accent"])
    style.configure("TFrame", background=T["bg"])
    style.configure("Card.TFrame", background=T["surface"])
    style.configure("TLabel", background=T["bg"], foreground=T["text"])
    style.configure("Card.TLabel", background=T["surface"], foreground=T["text"])
    style.configure("CardMuted.TLabel", background=T["surface"], foreground=T["muted"], font=(FONTE, 9))
    style.configure("CardTitle.TLabel", background=T["surface"], foreground=T["text"], font=(FONTE, 13, "bold"))
    style.configure("CardHint.TLabel", background=T["surface"], foreground=T["dim"], font=(FONTE, 9))
    style.configure("Status.TLabel", background=T["surface"], foreground=T["text"], font=(FONTE, 10))

    style.configure("TEntry", fieldbackground=T["surface2"], foreground=T["text"], bordercolor=T["border_hi"],
                    lightcolor=T["surface2"], darkcolor=T["surface2"], insertcolor=T["accent"], padding=(10, 7))
    style.map("TEntry", bordercolor=[("focus", T["accent"])], lightcolor=[("focus", T["accent"])],
              darkcolor=[("focus", T["accent"])])

    style.configure("TCombobox", fieldbackground=T["surface2"], background=T["surface2"], foreground=T["text"],
                    arrowcolor=T["accent"], bordercolor=T["border_hi"], lightcolor=T["surface2"],
                    darkcolor=T["surface2"], padding=(10, 7), arrowsize=14)
    style.map("TCombobox",
              fieldbackground=[("readonly", T["surface2"])], foreground=[("readonly", T["text"])],
              background=[("readonly", T["surface2"]), ("active", T["surface2"])],
              bordercolor=[("focus", T["accent"]), ("active", T["accent"])],
              selectbackground=[("readonly", T["surface2"])], selectforeground=[("readonly", T["text"])])
    root.option_add("*TCombobox*Listbox.background", T["surface2"])
    root.option_add("*TCombobox*Listbox.foreground", T["text"])
    root.option_add("*TCombobox*Listbox.selectBackground", T["accent"])
    root.option_add("*TCombobox*Listbox.selectForeground", T["accent_ink"])
    root.option_add("*TCombobox*Listbox.font", (FONTE, 10))
    root.option_add("*TCombobox*Listbox.borderWidth", 0)

    style.configure("Accent.TButton", background=T["accent"], foreground=T["accent_ink"], font=(FONTE, 10, "bold"),
                    padding=(20, 9), borderwidth=0, bordercolor=T["accent"], lightcolor=T["accent"],
                    darkcolor=T["accent"], focuscolor=T["accent"])
    style.map("Accent.TButton",
              background=[("disabled", T["border"]), ("pressed", T["accent"]), ("active", T["accent_hi"])],
              foreground=[("disabled", T["dim"])],
              lightcolor=[("active", T["accent_hi"])], darkcolor=[("active", T["accent_hi"])])
    style.configure("Ghost.TButton", background=T["surface"], foreground=T["muted"], font=(FONTE, 10),
                    padding=(18, 9), borderwidth=1, bordercolor=T["border_hi"], lightcolor=T["surface"],
                    darkcolor=T["surface"], focuscolor=T["surface"])
    style.map("Ghost.TButton", foreground=[("active", T["text"])], background=[("active", T["surface2"])],
              bordercolor=[("active", T["accent"])])

    style.configure("Luar.Horizontal.TProgressbar", troughcolor=T["surface2"], background=T["accent"],
                    bordercolor=T["surface2"], lightcolor=T["accent"], darkcolor=T["accent"], thickness=6)

    # ---------------------------------------------------------------- estado
    db_host = tk.StringVar(value=DB_HOST or "localhost")
    db_port = tk.StringVar(value=str(DB_PORT or 5687))
    db_name = tk.StringVar(value=DB_NAME or "tcc")
    db_user = tk.StringVar(value=DB_USER or "postgres")
    db_pass = tk.StringVar(value=DB_PASS or "")
    unidade_var = tk.StringVar(value=str(read_unidade_config() or 1))
    status_var = tk.StringVar(value="Preparando...")

    # ---------------------------------------------------------------- cabeçalho
    header = tk.Frame(root, bg=T["bg"])
    header.pack(fill="x", padx=28, pady=(22, 0))

    marca = tk.Canvas(header, width=46, height=46, bg=T["bg"], highlightthickness=0)
    marca.pack(side="left")
    # quadrado arredondado com degradê ciano -> violeta, como a marca do painel
    passos = 23
    c1, c2 = (0x22, 0xd3, 0xee), (0x8b, 0x5c, 0xf6)
    for i in range(passos):
        f = i / (passos - 1)
        cor = "#%02x%02x%02x" % tuple(int(a + (b - a) * f) for a, b in zip(c1, c2))
        marca.create_rectangle(i * 2, 0, i * 2 + 2, 46, fill=cor, outline=cor)
    import math
    raio, lado = 11, 46
    # cantos arredondados: cobre com a cor do fundo a área fora de cada quarto de círculo
    for (px, py, cx, cy, a0) in ((0, 0, raio, raio, 180), (lado, 0, lado - raio, raio, 270),
                                 (lado, lado, lado - raio, lado - raio, 0), (0, lado, raio, lado - raio, 90)):
        pontos = [px, py]
        for k in range(0, 91, 10):
            ang = math.radians(a0 + k)
            pontos += [cx + raio * math.cos(ang), cy + raio * math.sin(ang)]
        marca.create_polygon(pontos, fill=T["bg"], outline=T["bg"])
    marca.create_text(23, 24, text="L", fill="#04121a", font=(FONTE, 19, "bold"))

    titulos = tk.Frame(header, bg=T["bg"])
    titulos.pack(side="left", padx=(14, 0))
    tk.Label(titulos, text="MONITORAMENTO DE REDE E HARDWARE", bg=T["bg"], fg=T["accent"],
             font=(FONTE, 8, "bold")).pack(anchor="w")
    tk.Label(titulos, text="LuAr Agente", bg=T["bg"], fg=T["text"], font=(FONTE, 19, "bold")).pack(anchor="w")
    tk.Label(header, text=f"v{AGENT_VERSION}", bg=T["surface2"], fg=T["muted"], font=(FONTE, 9),
             padx=10, pady=3).pack(side="right", anchor="n", pady=(6, 0))

    # ---------------------------------------------------------------- etapas
    etapas = ["Banco de dados", "Unidade", "Instalação e teste"]
    stepper = tk.Frame(root, bg=T["bg"])
    stepper.pack(fill="x", padx=28, pady=(20, 14))
    marcadores = []
    for i, nome in enumerate(etapas):
        bloco = tk.Frame(stepper, bg=T["bg"])
        bloco.pack(side="left", fill="x", expand=True)
        barra = tk.Frame(bloco, bg=T["border"], height=3)
        barra.pack(fill="x", padx=(0 if i == 0 else 4, 0 if i == len(etapas) - 1 else 4))
        linha = tk.Frame(bloco, bg=T["bg"])
        linha.pack(anchor="w", pady=(8, 0), padx=(0 if i == 0 else 4, 0))
        num = tk.Label(linha, text=f"0{i + 1}", bg=T["bg"], fg=T["dim"], font=(FONTE, 9, "bold"))
        num.pack(side="left")
        rot = tk.Label(linha, text=nome, bg=T["bg"], fg=T["dim"], font=(FONTE, 10))
        rot.pack(side="left", padx=(6, 0))
        marcadores.append((barra, num, rot))

    def pintar_etapas(atual):
        for i, (barra, num, rot) in enumerate(marcadores):
            if i < atual:
                barra.configure(bg=T["violet"]); num.configure(fg=T["violet"]); rot.configure(fg=T["muted"])
            elif i == atual:
                barra.configure(bg=T["accent"]); num.configure(fg=T["accent"]); rot.configure(fg=T["text"])
            else:
                barra.configure(bg=T["border"]); num.configure(fg=T["dim"]); rot.configure(fg=T["dim"])

    # ---------------------------------------------------------------- cartão de conteúdo
    borda = tk.Frame(root, bg=T["border"])
    borda.pack(fill="both", expand=True, padx=28)
    card = tk.Frame(borda, bg=T["surface"])
    card.pack(fill="both", expand=True, padx=1, pady=1)
    tk.Frame(card, bg=T["accent"], height=2).pack(fill="x")  # filete de destaque no topo
    content = tk.Frame(card, bg=T["surface"])
    content.pack(fill="both", expand=True, padx=24, pady=(18, 20))

    rodape = tk.Frame(root, bg=T["bg"])
    rodape.pack(fill="x", padx=28, pady=(14, 20))

    pages, navs = [], []

    def show_page(idx):
        for p in pages:
            p.pack_forget()
        for n in navs:
            n.pack_forget()
        pages[idx].pack(fill="both", expand=True)
        navs[idx].pack(fill="x")
        pintar_etapas(idx)

    def nova_pagina(titulo, subtitulo):
        p = tk.Frame(content, bg=T["surface"])
        ttk.Label(p, text=titulo, style="CardTitle.TLabel").pack(anchor="w")
        ttk.Label(p, text=subtitulo, style="CardMuted.TLabel").pack(anchor="w", pady=(2, 16))
        pages.append(p)
        nav = tk.Frame(rodape, bg=T["bg"])
        navs.append(nav)
        return p, nav

    def campo(pai, rotulo, var, linha, coluna, largura=28, show=""):
        ttk.Label(pai, text=rotulo.upper(), style="CardHint.TLabel").grid(
            row=linha * 2, column=coluna, sticky="w", padx=(0 if coluna == 0 else 14, 0))
        e = ttk.Entry(pai, textvariable=var, width=largura, show=show, font=(FONTE, 10))
        e.grid(row=linha * 2 + 1, column=coluna, sticky="we", padx=(0 if coluna == 0 else 14, 0), pady=(3, 12))
        return e

    # Página 1: banco
    p1, nav1 = nova_pagina("Conexão com o banco de dados",
                           "Servidor PostgreSQL onde o agente grava as medições.")
    form = tk.Frame(p1, bg=T["surface"])
    form.pack(fill="x")
    form.columnconfigure(0, weight=1, uniform="col")
    form.columnconfigure(1, weight=1, uniform="col")
    primeiro = campo(form, "IP / host", db_host, 0, 0)
    campo(form, "Porta", db_port, 0, 1)
    campo(form, "Usuário", db_user, 1, 0)
    campo(form, "Senha", db_pass, 1, 1, show="•")
    campo(form, "Banco", db_name, 2, 0)
    ttk.Button(nav1, text="Avançar  →", style="Accent.TButton", command=lambda: show_page(1)).pack(side="right")

    # Página 2: unidade
    p2, nav2 = nova_pagina("Unidade desta máquina",
                           "As medições aparecem no painel agrupadas por esta unidade.")
    ttk.Label(p2, text="UNIDADE", style="CardHint.TLabel").pack(anchor="w")
    options = [f"{k} - {v}" for k, v in sorted(UNIDADES_MAP.items())]
    unidade_combo = ttk.Combobox(p2, values=options, state="readonly", width=46, font=(FONTE, 10))
    unidade_combo.set(next((o for o in options if o.startswith(unidade_var.get() + " - ")), options[0]))
    unidade_combo.pack(anchor="w", pady=(3, 18))

    resumo = tk.Frame(p2, bg=T["surface2"], highlightthickness=1, highlightbackground=T["border"])
    resumo.pack(fill="x")
    tk.Label(resumo, text="O que será feito", bg=T["surface2"], fg=T["text"],
             font=(FONTE, 10, "bold")).pack(anchor="w", padx=14, pady=(10, 4))
    for item in (f"Copiar o agente para {INSTALL_DIR}",
                 f"Criar a tarefa {TASK_NAME} (inicia com o Windows, também na bateria)",
                 "Executar um teste de coleta de 1 minuto",
                 "Deixar o agente em execução"):
        linha = tk.Frame(resumo, bg=T["surface2"])
        linha.pack(anchor="w", padx=14, pady=1)
        tk.Label(linha, text="›", bg=T["surface2"], fg=T["accent"], font=(FONTE, 10, "bold")).pack(side="left")
        tk.Label(linha, text=item, bg=T["surface2"], fg=T["muted"], font=(FONTE, 9), wraplength=560,
                 justify="left").pack(side="left", padx=(6, 0))
    tk.Frame(resumo, bg=T["surface2"], height=8).pack()

    ttk.Button(nav2, text="←  Voltar", style="Ghost.TButton", command=lambda: show_page(0)).pack(side="left")
    botao_instalar = ttk.Button(nav2, text="Instalar e testar", style="Accent.TButton",
                                command=lambda: install_from_gui())
    botao_instalar.pack(side="right")

    # Página 3: progresso e resultado
    p3, nav3 = nova_pagina("Instalação e teste", "Acompanhe as etapas abaixo. Não feche esta janela.")
    status_label = ttk.Label(p3, textvariable=status_var, style="Status.TLabel", wraplength=600, justify="left")
    status_label.pack(anchor="w", fill="x")
    progress = ttk.Progressbar(p3, mode="indeterminate", style="Luar.Horizontal.TProgressbar")
    progress.pack(fill="x", pady=(12, 16))
    resultado = tk.Frame(p3, bg=T["surface"])
    resultado.pack(fill="both", expand=True)
    botao_fechar = ttk.Button(nav3, text="Fechar", style="Accent.TButton", command=root.destroy)
    botao_fechar.pack(side="right")

    def mostrar_resultado(sucesso, titulo, linhas):
        progress.stop()
        progress.pack_forget()
        cor = T["good"] if sucesso else T["critical"]
        status_label.configure(foreground=cor, font=(FONTE, 11, "bold"))
        status_var.set(titulo)
        for w in resultado.winfo_children():
            w.destroy()
        grade = tk.Frame(resultado, bg=T["surface2"], highlightthickness=1, highlightbackground=T["border"])
        grade.pack(fill="x", pady=(4, 0))
        for i, (chave, valor) in enumerate(linhas):
            tk.Label(grade, text=chave.upper(), bg=T["surface2"], fg=T["dim"], font=(FONTE, 8, "bold"),
                     anchor="w").grid(row=i, column=0, sticky="w", padx=(14, 18), pady=(9 if i == 0 else 3, 3))
            tk.Label(grade, text=valor, bg=T["surface2"], fg=T["text"], font=(FONTE, 10), anchor="w",
                     wraplength=440, justify="left").grid(row=i, column=1, sticky="w", pady=(9 if i == 0 else 3, 3))
        tk.Frame(grade, bg=T["surface2"], height=8).grid(row=len(linhas), column=0)
        botao_fechar.state(["!disabled"])

    def fmt(valor, unidade):
        if valor is None:
            return "sem leitura"
        try:
            return f"{float(valor):.1f} {unidade}".replace(".", ",")
        except Exception:
            return f"{valor} {unidade}"

    def install_from_gui():
        try:
            selected = unidade_combo.get().split(" - ", 1)[0].strip()
            unidade_id = int(selected)
        except Exception:
            messagebox.showerror("LuAr", "Selecione uma unidade válida.")
            return
        show_page(2)
        botao_fechar.state(["disabled"])
        progress.start(12)
        status_var.set("Gravando configurações e preparando a instalação...")
        root.update_idletasks()

        def ui(fn):
            # Tkinter só pode ser usado na thread principal: a thread de trabalho agenda via root.after.
            root.after(0, fn)

        def work():
            try:
                ensure_install_dir()
                ok, err = write_runtime_config(db_host.get(), db_port.get(), db_name.get(), db_user.get(), db_pass.get(), overwrite=True)
                if not ok:
                    raise RuntimeError(f"Falha ao gravar .env: {err}")
                if not write_unidade_config(unidade_id):
                    raise RuntimeError("Falha ao gravar unidade.json")
                ui(lambda: status_var.set("Instalando o agente (parando a versão em execução, se houver)..."))
                ok, err = install_procedure(overwrite_env=False)
                if not ok:
                    raise RuntimeError(err)
                ui(lambda: status_var.set("Agente instalado. Executando o teste de coleta (cerca de 1 minuto)..."))
                try:
                    ok_teste, result = run_once_cycle(duration_secs=60, ping_interval=PING_INTERVAL_SEC)
                except Exception as e:
                    logger.exception("Teste de coleta falhou: %s", e)
                    ok_teste, result = False, {}
                result = result if isinstance(result, dict) else {}
                # O teste usa a mesma máquina: só depois dele o agente definitivo começa, para não medir em dobro.
                ui(lambda: status_var.set("Iniciando o agente pela tarefa agendada..."))
                ok_run, err_run = start_schtask()

                linhas = [
                    ("Unidade", f"{unidade_id} - {UNIDADES_MAP.get(unidade_id, '')}"),
                    ("Pasta", INSTALL_DIR),
                ]
                linhas += [
                    ("Tarefa", f"{TASK_NAME} · " + ("em execução" if ok_run else f"não iniciou ({err_run})")),
                ]
                if ok_teste:
                    linhas += [
                        ("IP local", str(result.get("ip") or "-")),
                        ("Latência", fmt(result.get("ping"), "ms")),
                        ("Download", fmt(result.get("download"), "Mbps")),
                        ("Upload", fmt(result.get("upload"), "Mbps")),
                    ]
                    titulo = "✓  Instalação concluída e agente em execução" if ok_run else "Instalação concluída, mas a tarefa não iniciou"
                    sucesso = ok_run
                else:
                    linhas.append(("Teste", f"a coleta de teste falhou; veja {os.path.join(LOG_DIR, 'agent.log')}"))
                    titulo = "Instalado, mas o teste de coleta falhou"
                    sucesso = False
                ui(lambda: mostrar_resultado(sucesso, titulo, linhas))
            except Exception as e:
                logger.exception("Erro no instalador visual: %s", e)
                msg = str(e)
                arquivo_log = getattr(logger.handlers[0], "baseFilename", None) if logger.handlers else None
                detalhes = [("Detalhe", msg), ("Administrador", "sim" if is_admin() else "NÃO")]
                if arquivo_log:
                    detalhes.append(("Log", arquivo_log))
                ui(lambda: (mostrar_resultado(False, "Erro na instalação", detalhes),
                            messagebox.showerror("LuAr", msg)))
        threading.Thread(target=work, daemon=True).start()

    show_page(0)
    try:
        primeiro.focus_set()
    except Exception:
        pass
    root.mainloop()
    return 0

def diagnostico_rede() -> int:
    """Mede cada fonte separadamente e grava um relatório legível. Não grava nada no banco."""
    import internet_speed as isp
    linhas = [f"LuAr {AGENT_VERSION} - diagnóstico de rede - {agora_br():%d/%m/%Y %H:%M:%S}",
              f"Máquina: {get_hostname()}  IP local: {get_local_ip()}  Conexão: {get_connection_type()}", ""]
    try:
        linhas.append(f"Ping (TCP 443): {isp.measure_ping()} ms")
    except Exception as e:
        linhas.append(f"Ping (TCP 443): FALHOU - {e}")
    linhas.append(f"Ping (ICMP): {_ping_icmp_medio()} ms")
    linhas.append("")
    for nome, url in isp.fontes_download():
        try:
            d = isp.measure_download(fontes=[(nome, url)])
            linhas.append(f"Download {nome}: {d['mbps']} Mbps")
        except Exception as e:
            linhas.append(f"Download {nome}: FALHOU - {e}")
    linhas.append("")
    try:
        linhas.append(f"Upload (Cloudflare): {isp.measure_upload()} Mbps")
    except Exception as e:
        linhas.append(f"Upload (Cloudflare): FALHOU - {e}")
    texto = "\n".join(linhas)
    logger.info("Diagnóstico de rede:\n%s", texto)
    destino = os.path.join(LOG_DIR, "diagnostico_rede.txt")
    try:
        with open(destino, "w", encoding="utf-8") as f:
            f.write(texto + "\n")
    except Exception:
        destino = None
    print(texto)
    try:
        import tkinter as tk
        from tkinter import messagebox
        root = tk.Tk()
        root.withdraw()
        _aplicar_icone(root)
        messagebox.showinfo("LuAr - diagnóstico de rede", texto + (f"\n\nSalvo em: {destino}" if destino else ""))
        root.destroy()
    except Exception:
        pass
    return 0

# -------------------------
# CLI Entrypoint
# -------------------------
def main():
    parser = argparse.ArgumentParser(description="LuAr - coletor")
    parser.add_argument("--install", action="store_true", help="Instala o agent (copia e cria scheduled task) - Windows (requer admin)")
    parser.add_argument("--uninstall", action="store_true", help="Remove a instalação (Windows)")
    parser.add_argument("--install-overwrite-env", action="store_true", help="Instala e sobrescreve .env")
    parser.add_argument("--run-once", action="store_true", help="Executa apenas 1 ciclo (útil para testes)")
    parser.add_argument("--select-unidade", action="store_true", help="Abrir prompt interativo para selecionar a unidade da máquina")
    parser.add_argument("--run-daemon", action="store_true", help="Executa em modo daemon/contínuo (útil para Task Scheduler)")
    parser.add_argument("--diagnostico-rede", action="store_true",
                        help="Testa cada fonte de download, ping e upload e grava o resultado em logs/diagnostico_rede.txt")
    parser.add_argument("--version", action="version", version=f"LuAr {AGENT_VERSION}")
    args = parser.parse_args()

    if args.diagnostico_rede:
        sys.exit(diagnostico_rede())

    if getattr(args, 'select_unidade', False):
        ok = select_unidade_interactive()
        if ok:
            print('Unidade selecionada com sucesso.')
            logger.info('Unidade selecionada interativamente.')
            sys.exit(0)
        else:
            print('Seleção de unidade cancelada ou falhou.')
            sys.exit(1)

    if getattr(args, 'run_daemon', False):
        logger.info("Iniciando em modo daemon via --run-daemon")
        try:
            main_loop()
        except Exception as e:
            logger.exception("Erro ao rodar main_loop em modo daemon: %s", e)
            sys.exit(1)
        sys.exit(0)

    if args.install:
        ok, err = install_procedure(overwrite_env=args.install_overwrite_env)
        if ok:
            ok_run, err_run = start_schtask()
            print("Instalação concluída." + ("" if ok_run else f" A tarefa não iniciou: {err_run}"))
            logger.info("Instalação concluída (tarefa iniciada: %s).", ok_run)
            sys.exit(0)
        else:
            print("Erro instalação:", err)
            logger.error("Erro instalação: %s", err)
            sys.exit(1)

    if args.uninstall:
        ok, err = uninstall_procedure()
        if ok:
            print("Desinstalação concluída.")
            logger.info("Desinstalação concluída.")
            sys.exit(0)
        else:
            print("Erro desinstalação:", err)
            logger.error("Erro desinstalação: %s", err)
            sys.exit(1)

    if args.run_once:
        try:
            ok, result = run_once_cycle()
            print("Run-once completo." if ok else "Run-once falhou.")
            if ok:
                print(result)
            sys.exit(0 if ok else 1)
        except SystemExit:
            raise
        except Exception as e:
            print("Erro run-once:", e)
            logger.exception("Erro run-once: %s", e)
            sys.exit(1)

    if len(sys.argv) == 1:
        sys.exit(launch_installer_gui())

    main_loop()

if __name__ == "__main__":
    main()
