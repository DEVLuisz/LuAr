"""
Histórico de longo prazo do LuAr: arquivos Parquet fora do banco (19/11/2026).

O banco guarda só os últimos dias (ver database/arquivar_dados.py). Antes de apagar, cada dia é salvo aqui.
Pasta padrão: <raiz do projeto>/arquivo (no servidor: C:\\LuAr_2.0\\arquivo), ou a de LUAR_ARQUIVO_DIR.

  bruto/<tabela>/<AAAA>/<AAAA-MM-DD>__<parte>.parquet    cópia fiel de todas as linhas do dia
  resumo/<tabela>/<AAAA>/<AAAA-MM-DD>__<parte>.parquet   resumo por hora (hardware) ou as
                                                          medições (internet, que são poucas); o painel usa este
  cache/<tabela>/<AAAA-MM-DD>.parquet                     resumo de dia COMPLETO que ainda está no banco,
                                                          gerado pelo painel para não recalcular
  dimensoes/maquinas.parquet, inventario.parquet
                                                          cadastro acumulado (máquina apagada do banco continua)

Um dia pode ter mais de uma "parte" (linhas que chegaram atrasadas e foram arquivadas na semana seguinte).
Quem lê junta as partes; os resumos por hora são combinados com média ponderada por `n`.
"""
import glob
import os
import threading
from datetime import date, datetime, time, timedelta

import pandas as pd

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))

# ------------------------------------------------------------------ tabelas
# Colunas exportadas no bruto, com o tipo do Parquet. Os SELECTs convertem NUMERIC para float8 e INET para texto.
COLUNAS_BRUTO = {
    "monitoramento_hardware": [
        ("id", "int64"), ("maquina_id", "int64"), ("uso_cpu", "float64"), ("uso_ram", "float64"),
        ("uso_disco", "float64"), ("ram_total", "float64"), ("disco_total", "float64"),
        ("sistema_operacional", "string"), ("timestamp", "timestamp"), ("modelo_cpu", "string"),
        ("ram_info", "string"), ("disco_info", "string"), ("gpu_info", "string"),
        ("tipo_dispositivo", "string"), ("uso_disco_io", "float64"),
    ],
    "testes_internet": [
        ("id", "int64"), ("maquina_id", "int64"), ("download_speed", "float64"), ("upload_speed", "float64"),
        ("ping", "float64"), ("timestamp", "timestamp"), ("tipo_conexao", "string"), ("ip", "string"),
    ],
}
TABELAS = list(COLUNAS_BRUTO)

_CAST_SQL = {"float64": "::float8", "string": "::text", "int64": "::int8"}


def sql_bruto(tabela):
    cols = ", ".join(f'"{c}"{_CAST_SQL.get(t, "")} AS "{c}"' if t in _CAST_SQL else f'"{c}"'
                     for c, t in COLUNAS_BRUTO[tabela])
    return f'SELECT {cols} FROM {tabela} WHERE "timestamp" >= %s AND "timestamp" < %s ORDER BY id'


# Resumo de um intervalo [inicio, fim). Mesmo SQL para o arquivamento e para o painel (dias ainda no banco).
# monitor_servicos saiu em 19/11/2026 (monitor de serviços removido; tabelas ficam no banco, sem uso).
SQL_RESUMO = {
    "monitoramento_hardware": """
        SELECT date_trunc('hour', "timestamp") AS hora, maquina_id,
               COUNT(*)::int8 AS n,
               AVG(uso_cpu)::float8 AS cpu_media, MAX(uso_cpu)::float8 AS cpu_max,
               AVG(uso_ram)::float8 AS ram_media, MAX(uso_ram)::float8 AS ram_max,
               AVG(uso_disco)::float8 AS disco_media, MAX(uso_disco)::float8 AS disco_max,
               AVG(uso_disco_io)::float8 AS io_media, MAX(uso_disco_io)::float8 AS io_max,
               (COUNT(*) FILTER (WHERE uso_cpu >= 90))::int8 AS n_cpu_90,
               (COUNT(*) FILTER (WHERE uso_ram >= 90))::int8 AS n_ram_90
        FROM monitoramento_hardware
        WHERE "timestamp" >= %s AND "timestamp" < %s AND maquina_id IS NOT NULL
        GROUP BY 1, 2
    """,
    # internet: poucas linhas (1 a cada ~30 min por máquina): o "resumo" são as próprias medições
    "testes_internet": """
        SELECT id::int8 AS id, maquina_id::int8 AS maquina_id, "timestamp",
               download_speed::float8 AS download_speed, upload_speed::float8 AS upload_speed,
               ping::float8 AS ping, tipo_conexao::text AS tipo_conexao
        FROM testes_internet
        WHERE "timestamp" >= %s AND "timestamp" < %s
    """,
}

SQL_MAQUINAS = """
    SELECT m.id::int8 AS maquina_id, m.nome AS maquina, m.unidade_id::int8 AS unidade_id, u.nome AS unidade
    FROM maquinas m LEFT JOIN unidades u ON u.id = m.unidade_id
"""
SQL_INVENTARIO = """
    SELECT m.id::int8 AS maquina_id, h."timestamp" AS visto_em, h.modelo_cpu, h.ram_info, h.disco_info,
           h.gpu_info, h.sistema_operacional, h.tipo_dispositivo,
           h.ram_total::float8 AS ram_total, h.disco_total::float8 AS disco_total
    FROM maquinas m
    JOIN LATERAL (SELECT * FROM monitoramento_hardware x WHERE x.maquina_id = m.id
                  ORDER BY x."timestamp" DESC LIMIT 1) h ON TRUE
"""
CHAVE_DIMENSAO = {"maquinas": "maquina_id", "inventario": "maquina_id"}
SQL_DIMENSAO = {"maquinas": SQL_MAQUINAS, "inventario": SQL_INVENTARIO}


# ------------------------------------------------------------------ caminhos
def pasta_arquivo():
    return os.environ.get("LUAR_ARQUIVO_DIR") or os.path.join(ROOT_DIR, "arquivo")


def _dia_txt(dia):
    return dia.strftime("%Y-%m-%d")


def partes(tipo, tabela, dia):
    """Arquivos de um dia (tipo = 'bruto' ou 'resumo'), em ordem."""
    base = os.path.join(pasta_arquivo(), tipo, tabela, f"{dia.year:04d}")
    return sorted(glob.glob(os.path.join(base, f"{_dia_txt(dia)}__*.parquet")))


def caminho_nova_parte(tipo, tabela, dia, rotulo=None):
    rotulo = rotulo or datetime.now().strftime("%Y%m%d%H%M%S%f")
    base = os.path.join(pasta_arquivo(), tipo, tabela, f"{dia.year:04d}")
    os.makedirs(base, exist_ok=True)
    return os.path.join(base, f"{_dia_txt(dia)}__{rotulo}.parquet")


def caminho_cache(tabela, dia):
    return os.path.join(pasta_arquivo(), "cache", tabela, f"{_dia_txt(dia)}.parquet")


def caminho_dimensao(nome):
    return os.path.join(pasta_arquivo(), "dimensoes", f"{nome}.parquet")


def gravar_parquet(df, caminho):
    """Grava via .tmp + os.replace (quem lê nunca vê arquivo pela metade)."""
    os.makedirs(os.path.dirname(caminho), exist_ok=True)
    tmp = caminho + ".tmp"
    df.to_parquet(tmp, index=False, compression="zstd")
    os.replace(tmp, caminho)


def ler_parquets(caminhos):
    dfs = [pd.read_parquet(c) for c in caminhos if os.path.exists(c)]
    dfs = [d for d in dfs if not d.empty]
    return pd.concat(dfs, ignore_index=True) if dfs else pd.DataFrame()


# ------------------------------------------------------------------ banco
def limites_dia(dia):
    inicio = datetime.combine(dia, time.min)
    return inicio, inicio + timedelta(days=1)


def consultar(conn, sql, params=None):
    with conn.cursor() as cur:
        cur.execute(sql, params)
        cols = [d[0] for d in cur.description]
        return pd.DataFrame(cur.fetchall(), columns=cols)


def resumo_do_banco(conn, tabela, inicio, fim):
    return consultar(conn, SQL_RESUMO[tabela], (inicio, fim))


def atualizar_dimensao(conn, nome):
    """Junta o cadastro atual do banco ao arquivo acumulado (o banco tem prioridade)."""
    atual = consultar(conn, SQL_DIMENSAO[nome])
    chave = CHAVE_DIMENSAO[nome]
    antigo = ler_parquets([caminho_dimensao(nome)])
    if not antigo.empty:
        antigo = antigo[~antigo[chave].isin(atual[chave])]
        atual = pd.concat([atual, antigo], ignore_index=True)
    gravar_parquet(atual.sort_values(chave).reset_index(drop=True), caminho_dimensao(nome))
    return len(atual)


def dimensao(nome, conn=None):
    """Cadastro acumulado: banco (se `conn`) + arquivo. Banco tem prioridade."""
    chave = CHAVE_DIMENSAO[nome]
    arq = ler_parquets([caminho_dimensao(nome)])
    if conn is None:
        return arq
    atual = consultar(conn, SQL_DIMENSAO[nome])
    if not arq.empty:
        atual = pd.concat([atual, arq[~arq[chave].isin(atual[chave])]], ignore_index=True)
    return atual


# ------------------------------------------------------------------ leitura do período (painel)
def dias_do_periodo(inicio, fim):
    """Dias (date) que tocam [inicio, fim)."""
    d, ultimo = inicio.date(), (fim - timedelta(microseconds=1)).date()
    out = []
    while d <= ultimo:
        out.append(d)
        d += timedelta(days=1)
    return out


# Um cálculo por vez no processo do painel: duas sessões pedindo o mesmo dia não consultam o banco em dobro
# (a segunda espera e lê o cache que a primeira gravou).
_LOCK_CALCULO = threading.Lock()


def caminho_cache_hora(tabela, dia, hora):
    return os.path.join(pasta_arquivo(), "cache", tabela, _dia_txt(dia), f"{hora:02d}.parquet")


def _ler_ou_calcular(caminho, pode_gravar, calcular):
    if pode_gravar and os.path.exists(caminho):
        return pd.read_parquet(caminho)
    with _LOCK_CALCULO:
        if pode_gravar and os.path.exists(caminho):  # outra sessão calculou enquanto esperava
            return pd.read_parquet(caminho)
        df = calcular()
        if pode_gravar:
            try:
                gravar_parquet(df, caminho)
            except OSError:
                pass
        return df


def carregar_resumo(tabela, inicio, fim, conectar, agora=None, horas_para_fechar=2, progresso=None):
    """
    Resumo de [inicio, fim), juntando arquivos e banco:
      * dia com resumo arquivado -> arquivo (esse dia já foi apagado do banco);
      * dia completo ainda no banco -> cache em disco (cache/<tabela>/<dia>.parquet) ou banco (e grava o cache);
      * dia em andamento (hoje) -> hora a hora: horas fechadas ficam em cache (cache/<tabela>/<dia>/<HH>.parquet),
        só a hora atual vai sempre ao banco.
    `conectar` devolve uma conexão psycopg2 (só é chamada se precisar).
    `progresso(i, total, texto)` (opcional) é chamado antes de cada dia.
    """
    agora = agora or datetime.now()
    pedacos, conn = [], None

    def banco():
        nonlocal conn
        if conn is None:
            conn = conectar()
        return conn

    dias = dias_do_periodo(inicio, fim)
    try:
        for i, dia in enumerate(dias):
            if progresso:
                progresso(i, len(dias), dia)
            arq = partes("resumo", tabela, dia)
            if arq:
                pedacos.append(ler_parquets(arq))
                continue
            ini_d, fim_d = limites_dia(dia)
            if ini_d >= agora:
                continue
            if agora >= fim_d + timedelta(hours=horas_para_fechar):
                pedacos.append(_ler_ou_calcular(caminho_cache(tabela, dia), True,
                                                lambda: resumo_do_banco(banco(), tabela, ini_d, fim_d)))
                continue
            for h in range(24):
                ini_h = ini_d + timedelta(hours=h)
                if ini_h >= agora:
                    break
                fim_h = ini_h + timedelta(hours=1)
                fechada = agora >= fim_h + timedelta(minutes=10)
                pedacos.append(_ler_ou_calcular(caminho_cache_hora(tabela, dia, h), fechada,
                                                lambda a=ini_h, b=fim_h: resumo_do_banco(banco(), tabela, a, b)))
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass
    pedacos = [p for p in pedacos if p is not None and not p.empty]
    if not pedacos:
        return pd.DataFrame()
    df = pd.concat(pedacos, ignore_index=True)
    col_t = "hora" if "hora" in df.columns else "timestamp"
    df[col_t] = pd.to_datetime(df[col_t])
    df = df[(df[col_t] >= pd.Timestamp(inicio)) & (df[col_t] < pd.Timestamp(fim))]
    if "id" in df.columns:  # internet: a mesma medição pode estar em 2 partes (falha entre gravar e apagar)
        df = df.drop_duplicates("id")
    return df.reset_index(drop=True)


def preparar_cache(conectar, dias=8, agora=None, log=print):
    """Calcula antes o cache dos dias completos ainda no banco (tarefa diária), para o painel abrir rápido."""
    agora = agora or datetime.now()
    hoje = datetime.combine(agora.date(), time.min)
    inicio = hoje - timedelta(days=dias)
    for tabela in TABELAS:
        t0 = datetime.now()
        df = carregar_resumo(tabela, inicio, hoje, conectar, agora=agora)
        log(f"{tabela}: cache pronto de {inicio.date()} a {(hoje - timedelta(days=1)).date()} "
            f"({len(df)} linhas de resumo, {(datetime.now() - t0).total_seconds():.0f} s)")


def combinar_horas(df, chaves):
    """Combina linhas de resumo por hora (ex.: partes duplicadas de uma mesma hora) com média ponderada por n."""
    if df.empty:
        return df
    df = df.copy()
    medias = [c for c in df.columns if c.endswith("_media") or c.endswith("_p95")]
    for c in medias:
        df[c + "__w"] = df[c] * df["n"]
    agg = {"n": "sum"}
    agg.update({c + "__w": "sum" for c in medias})
    agg.update({c: "max" for c in df.columns if c.endswith("_max")})
    agg.update({c: "sum" for c in df.columns if c.startswith("n_")})
    out = df.groupby(chaves, as_index=False).agg(agg)
    for c in medias:
        out[c] = out[c + "__w"] / out["n"].where(out["n"] > 0)
        out = out.drop(columns=c + "__w")
    return out
