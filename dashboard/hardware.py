"""Tela "Hardware": uso de CPU/RAM/disco das máquinas e inventário."""
import json

import altair as alt
import pandas as pd
import streamlit as st

import cpu_idade
import setores
import tabela_setor
import ui
from database.connection import get_connection

LIMITE_AVISO = 70.0
LIMITE_CRITICO = 90.0
SEM_LEITURA_MIN = 10  # coleta a cada 5 s
MAX_MAQUINAS_GRAFICO = 8  # limite da paleta categórica

PERIODOS = {  # rótulo: (agrupamento, horas)
    "1 hora": ("1 minute", 1),
    "6 horas": ("5 minutes", 6),
    "24 horas": ("15 minutes", 24),
}
# "7 dias" segue fora: sem índice de cobertura a consulta leva ~20 s com 10 máquinas.
METRICAS = {
    "CPU": "uso_cpu",
    "RAM": "uso_ram",
    "Armazenamento": "uso_disco",
    "Disco I/O": "uso_disco_io",
}
STATUS = {  # chave: (rótulo, cor)
    "critico": ("Crítico", ui.CRITICAL),
    "atencao": ("Atenção", ui.WARNING),
    "ok": ("OK", ui.GOOD),
    "sem_leitura": ("Sem leitura", ui.NEUTRAL),
}
SITUACOES = {
    "Todas": None,
    "Críticas (≥ 90%)": {"critico"},
    "Atenção ou crítica (≥ 70%)": {"critico", "atencao"},
    "Sem leitura recente": {"sem_leitura"},
}


# ------------------------------------------------------------------ consultas
@st.cache_data(ttl=30, show_spinner=False)
def carregar_dados_hardware():
    # Última leitura de cada máquina via LATERAL + índice (maquina_id, timestamp DESC).
    conn = get_connection()
    query = """
        SELECT
            m.id as maquina_id,
            m.nome as maquina,
            COALESCE(mh.uso_cpu, 0) as uso_cpu,
            COALESCE(mh.uso_ram, 0) as uso_ram,
            COALESCE(mh.uso_disco, 0) as uso_disco,
            mh.ram_total, mh.disco_total, mh.sistema_operacional,
            mh.modelo_cpu, mh.ram_info, mh.disco_info, mh.gpu_info, mh.tipo_dispositivo,
            mh.uso_disco_io,
            mh.timestamp, u.nome as unidade
        FROM maquinas m
        JOIN LATERAL (
            SELECT h.* FROM monitoramento_hardware h
            WHERE h.maquina_id = m.id
            ORDER BY h.timestamp DESC
            LIMIT 1
        ) mh ON TRUE
        LEFT JOIN unidades u ON m.unidade_id = u.id
        ORDER BY m.id
    """
    try:
        df = pd.read_sql_query(query, conn)
    finally:
        try:
            conn.close()
        except Exception:
            pass
    if not df.empty and "timestamp" in df.columns:
        df["timestamp"] = pd.to_datetime(df["timestamp"], errors="coerce")
    return df


@st.cache_data(ttl=60, show_spinner=False)
def carregar_historico_hardware(maquina_ids, intervalo, horas):
    """Médias por intervalo de tempo das máquinas escolhidas. Usa o índice (maquina_id, timestamp)."""
    if not maquina_ids:
        return pd.DataFrame()
    conn = get_connection()
    query = """
        SELECT
            date_bin(%s::interval, mh.timestamp, TIMESTAMP '2000-01-01') AS intervalo,
            mh.maquina_id,
            AVG(mh.uso_cpu) AS uso_cpu,
            AVG(mh.uso_ram) AS uso_ram,
            AVG(mh.uso_disco) AS uso_disco,
            AVG(mh.uso_disco_io) AS uso_disco_io
        FROM monitoramento_hardware mh
        WHERE mh.maquina_id = ANY(%s)
          AND mh.timestamp >= localtimestamp - make_interval(hours => %s)
        GROUP BY 1, 2
        ORDER BY 1
    """
    try:
        df = pd.read_sql_query(query, conn, params=(intervalo, list(maquina_ids), int(horas)))
    finally:
        try:
            conn.close()
        except Exception:
            pass
    if not df.empty:
        df["intervalo"] = pd.to_datetime(df["intervalo"], errors="coerce")
    return df


# ------------------------------------------------------------------ formatação de inventário
def _safe_json_load(x):
    if x is None:
        return None
    if isinstance(x, (dict, list)):
        return x
    if isinstance(x, str):
        try:
            return json.loads(x)
        except Exception:
            return None
    return None


def pretty_ram_info_field(ram_info_field):
    info = _safe_json_load(ram_info_field)
    if not info:
        if isinstance(ram_info_field, str) and ram_info_field.strip():
            return ram_info_field
        return "-"
    total = info.get("total_gb") or info.get("total") or info.get("total_gb_round")
    type_hint = info.get("type_hint") or info.get("type") or info.get("memory_type")
    modules = info.get("modules") or info.get("slots") or []
    parts = []
    try:
        if total is not None:
            parts.append(f"{float(total):.1f} GB")
    except Exception:
        parts.append(str(total))
    if type_hint:
        parts.append(str(type_hint))
    if modules and isinstance(modules, list):
        mparts = []
        for m in modules:
            if not isinstance(m, dict):
                continue
            cap = m.get("capacity_gb") or m.get("capacity")
            spd = m.get("speed_mhz") or m.get("speed")
            seg = [s for s in (f"{cap}GB" if cap else "", f"{spd}MHz" if spd else "") if s]
            if seg:
                mparts.append(" ".join(seg))
        if mparts:
            parts.append("(" + ", ".join(mparts) + ")")
    return " ".join(parts) if parts else "-"


def _rotulo_disco(d):
    media = (d.get("media_type") or "").upper()
    interface = (d.get("interface") or "").upper()
    model = (d.get("model") or "").strip()
    if not media:
        if "NVME" in interface:
            media = "NVMe"
        elif "SSD" in interface:
            media = "SSD"
    iface = "M.2" if ("M.2" in interface or "M2" in interface) else interface
    if media:
        return f"{media} ({iface})" if iface and iface not in media else media
    guess = (model or d.get("device") or "").lower()
    if "nvme" in guess:
        return "NVMe"
    if "ssd" in guess or "m.2" in guess or "m2" in guess:
        return "SSD"
    return "HDD"


def pretty_disk_info_field(disco_info_field):
    arr = _safe_json_load(disco_info_field)
    if arr is None:
        if isinstance(disco_info_field, str) and disco_info_field.strip():
            return disco_info_field
        return "-"
    if not isinstance(arr, list) or not arr:
        return "-"
    parts = []
    for d in arr:
        if not isinstance(d, dict):
            continue
        total = d.get("total_gb") or d.get("size_gb") or d.get("size")
        mount = d.get("mountpoint") or d.get("mount") or d.get("device") or ""
        model = (d.get("model") or "").strip()
        total_txt = ""
        try:
            total_txt = f"{float(total):.0f} GB" if total is not None else ""
        except Exception:
            total_txt = str(total)
        seg = " ".join(s for s in (_rotulo_disco(d), total_txt, f"({mount})" if mount else "") if s)
        parts.append(seg + (f" · {model}" if model else ""))
    return " | ".join(parts) if parts else "-"


def pretty_gpu_info_field(gpu_info_field):
    arr = _safe_json_load(gpu_info_field)
    if arr is None:
        if isinstance(gpu_info_field, str) and gpu_info_field.strip():
            return gpu_info_field
        return "Nenhuma GPU detectada"
    if not isinstance(arr, list) or not arr:
        return "Nenhuma GPU detectada"
    parts = []
    for g in arr:
        if not isinstance(g, dict):
            continue
        name = g.get("name") or g.get("model") or ""
        mem = g.get("memory_mb") or g.get("memory")
        integ = g.get("integrated") or g.get("is_integrated") or False
        parts.append(f"{name}{f' {mem}MB' if mem else ''}{' (integrada)' if integ else ''}")
    return " | ".join(parts) if parts else "Nenhuma GPU detectada"


def _alertas_inventario(row):
    """Etiquetas de hardware defasado: HDD, DDR3 e CPU antiga (lançada antes de 2021, ver cpu_idade.py)."""
    tags = []
    discos = _safe_json_load(row.get("disco_info"))
    if isinstance(discos, list) and any(isinstance(d, dict) and _rotulo_disco(d) == "HDD" for d in discos):
        tags.append("HDD")
    ram = _safe_json_load(row.get("ram_info"))
    if isinstance(ram, dict) and "ddr3" in str(ram.get("type_hint") or ram.get("type") or "").lower():
        tags.append("DDR3")
    if cpu_idade.cpu_antiga(row.get("modelo_cpu")):
        tags.append("CPU antiga")
    return tags


# ------------------------------------------------------------------ preparo
def _preparar(df):
    df = df.copy()
    agora = ui.agora_br()
    df["unidade"] = df["unidade"].fillna("Sem Unidade")
    df = setores.aplicar(df)  # "unidade" passa a mostrar o setor escolhido no painel
    df["tipo_dispositivo"] = df["tipo_dispositivo"].fillna("desktop")
    if "uso_disco_io" not in df.columns:
        df["uso_disco_io"] = None
    for c in ("uso_cpu", "uso_ram", "uso_disco", "uso_disco_io"):
        df[c] = pd.to_numeric(df[c], errors="coerce")
    pior = df[["uso_cpu", "uso_ram", "uso_disco"]].max(axis=1)
    idade = (agora - df["timestamp"]).dt.total_seconds() / 60

    def status(i):
        if pd.isna(df.at[i, "timestamp"]) or idade.at[i] > SEM_LEITURA_MIN:
            return "sem_leitura"
        if pior.at[i] >= LIMITE_CRITICO:
            return "critico"
        if pior.at[i] >= LIMITE_AVISO:
            return "atencao"
        return "ok"

    df["status"] = [status(i) for i in df.index]
    return df


# ------------------------------------------------------------------ gráficos
def _graficos(df):
    c_t, c_m, c_p = st.columns([2, 2.2, 1.6])
    with c_t:
        ui.titulo_grafico("Uso ao longo do tempo", "Média por intervalo das máquinas escolhidas")
    metrica = c_m.radio("Métrica", list(METRICAS), index=list(METRICAS).index("CPU"), key="hw_metrica",
                                    horizontal=True, label_visibility="collapsed")
    periodo = c_p.radio("Período", list(PERIODOS), index=list(PERIODOS).index("6 horas"), key="hw_periodo",
                                    horizontal=True, label_visibility="collapsed")
    coluna = METRICAS[metrica]

    # padrão: as 5 máquinas com maior uso na métrica escolhida
    ordenado = df.sort_values(coluna, ascending=False, na_position="last")
    nomes = ordenado["maquina"].dropna().astype(str).unique().tolist()
    escolhidas = st.multiselect(
        f"Máquinas no gráfico (até {MAX_MAQUINAS_GRAFICO})", nomes, default=nomes[:5],
        max_selections=MAX_MAQUINAS_GRAFICO, key=f"hw_maq_{metrica}_{hash(tuple(sorted(nomes)))}",
        placeholder="Escolha as máquinas",
    )

    c1, c2 = st.columns([1.7, 1])
    with c1:
        if not escolhidas:
            ui.vazio("Selecione ao menos uma máquina.")
        else:
            sel = df[df["maquina"].astype(str).isin(escolhidas)]
            nome_por_id = dict(zip(sel["maquina_id"], sel["maquina"].astype(str)))
            intervalo, horas = PERIODOS[periodo]
            try:
                hist = carregar_historico_hardware(tuple(int(i) for i in sel["maquina_id"]), intervalo, horas)
            except Exception:
                st.error("Não foi possível carregar o histórico agora. Tente novamente em instantes.")
                hist = pd.DataFrame()
            if hist.empty:
                ui.vazio("Sem dados no período para as máquinas escolhidas.")
            else:
                hist = hist.copy()
                hist["Máquina"] = hist["maquina_id"].map(nome_por_id)
                hist["valor"] = pd.to_numeric(hist[coluna], errors="coerce")
                hist = hist.dropna(subset=["valor", "Máquina"])
                cores = {n: ui.SERIES[i] for i, n in enumerate(escolhidas)}
                ui.mostrar(ui.grafico_linhas(hist, "intervalo", "valor", "Máquina", f"{metrica} %",
                                             dominio_y=[0, 100], cores=cores,
                                             rotulos_diretos=False,
                                             formato_x="%H:%M" if PERIODOS[periodo][1] <= 24 else "%d/%m %H:%M"),
                           altura=300)
    with c2:
        _ranking(df, coluna, metrica)


def _ranking(df, coluna, metrica):
    top = (df.dropna(subset=[coluna]).sort_values(coluna, ascending=False).head(10)
           [["maquina", "unidade", coluna]].rename(columns={coluna: "valor"}))
    st.markdown(f"<div class='lu-chart-sub'>Maior uso agora · {ui.esc(metrica)} (top 10)</div>",
                unsafe_allow_html=True)
    if top.empty:
        ui.vazio("Sem valores atuais.")
        return
    top["maquina"] = top["maquina"].astype(str)
    top["faixa"] = pd.cut(top["valor"], [-1, LIMITE_AVISO, LIMITE_CRITICO, 1e9],
                          labels=["< 70%", "70–90%", "≥ 90%"], right=False).astype(str)
    y = alt.Y("maquina:N", sort="-x", title=None, axis=alt.Axis(labelLimit=150))
    barras = alt.Chart(top).mark_bar(cornerRadiusEnd=4, height={"band": 0.62}).encode(
        x=alt.X("valor:Q", title=f"{metrica} %", scale=alt.Scale(domain=[0, 100])),
        y=y,
        color=alt.Color("faixa:N", title=None,
                        scale=alt.Scale(domain=["< 70%", "70–90%", "≥ 90%"], range=[ui.SERIES[0], ui.WARNING, ui.CRITICAL])),
        tooltip=[alt.Tooltip("maquina:N", title="Máquina"), alt.Tooltip("unidade:N", title="Unidade"),
                 alt.Tooltip("valor:Q", title=f"{metrica} %", format=".1f")],
    )
    rotulos = alt.Chart(top).mark_text(align="left", dx=5, fontSize=11, color=ui.INK_2).encode(
        x="valor:Q", y=y, text=alt.Text("valor:Q", format=".0f"))
    ui.mostrar(alt.layer(barras, rotulos), altura=max(150, 30 * len(top)))


# ------------------------------------------------------------------ tabelas
def _tabela_uso(df):
    agora = ui.agora_br()
    linhas = []
    for _, r in df.iterrows():
        rot, cor = STATUS[r["status"]]
        linhas.append([
            ui.pill(rot, cor),
            f"<span class='lu-strong'>{ui.esc(r['maquina'])}</span>",
            ui.esc(r["unidade"]),
            ui.barra_pct(r["uso_cpu"], LIMITE_AVISO, LIMITE_CRITICO),
            ui.barra_pct(r["uso_ram"], LIMITE_AVISO, LIMITE_CRITICO),
            ui.barra_pct(r["uso_disco"], LIMITE_AVISO, LIMITE_CRITICO),
            ui.barra_pct(r["uso_disco_io"], LIMITE_AVISO, LIMITE_CRITICO),
            f"{ui.tempo_relativo(r['timestamp'], agora)}<br><span class='lu-dim'>{ui.fmt_ts(r['timestamp'])}</span>",
        ])
    tabela_setor.tabela(["Status", "Máquina", "Unidade", "CPU", "RAM", "Armazenamento", "Disco I/O", "Última leitura"],
                        linhas, df, key="hw_tabela_uso")


def _tabela_inventario(df):
    linhas = []
    for _, r in df.iterrows():
        tags = "".join(f"<span class='lu-tag' style='border-color:{ui.SERIOUS};color:{ui.SERIOUS}'>{t}</span>"
                       for t in _alertas_inventario(r.to_dict()))
        linhas.append([
            f"<span class='lu-strong'>{ui.esc(r['maquina'])}</span>{tags}",
            ui.esc(r["unidade"]),
            f"<span class='lu-tag'>{ui.esc(r['tipo_dispositivo'])}</span>",
            f"<div class='lu-wrap'>{ui.esc(r.get('modelo_cpu'))}</div>",
            f"<div class='lu-wrap'>{ui.esc(r.get('sistema_operacional'))}</div>",
            f"<div class='lu-wrap'>{ui.esc(pretty_ram_info_field(r.get('ram_info')))}</div>",
            f"<div class='lu-wrap'>{ui.esc(pretty_disk_info_field(r.get('disco_info')))}</div>",
            f"<div class='lu-wrap'>{ui.esc(pretty_gpu_info_field(r.get('gpu_info')))}</div>",
        ])
    tabela_setor.tabela(["Máquina", "Unidade", "Tipo", "Processador", "Sistema", "Memória", "Discos", "GPU"],
                        linhas, df, key="hw_tabela_inv")
    st.markdown(f"<div class='lu-note'>Etiquetas <span style='color:{ui.SERIOUS}'>HDD</span>, "
                f"<span style='color:{ui.SERIOUS}'>DDR3</span> e <span style='color:{ui.SERIOUS}'>CPU antiga</span> "
                f"(processador lançado antes de 2021: Intel até a 10ª geração, Ryzen até a série 4000) "
                f"marcam hardware defasado.</div>",
                unsafe_allow_html=True)


# ------------------------------------------------------------------ tela
def exibir_dashboard_hardware():
    ui.cabecalho("Hardware", "Monitoramento de Hardware", "Uso atual, histórico e inventário das máquinas")
    tabela_setor.aviso_salvo()
    try:
        df = carregar_dados_hardware()
    except Exception:
        st.error("Não foi possível consultar o banco agora. Tente novamente em instantes.")
        return
    if df is None or df.empty:
        ui.vazio("Nenhum dado de hardware encontrado.")
        return
    df = _preparar(df)

    with st.container(key="lu_filtros_hw"):
        c1, c2, c3, c4 = st.columns([2.2, 1.3, 1.6, 1.6])
        unidades = c1.multiselect("Unidades", sorted(df["unidade_banco"].unique()), placeholder="Todas as unidades",
                                  key="hw_unidades")
        tipos = c2.multiselect("Tipo", sorted(df["tipo_dispositivo"].unique()), placeholder="Todos",
                               key="hw_tipos")
        situacao = c3.selectbox("Situação", list(SITUACOES), key="hw_situacao")
        busca = c4.text_input("Buscar máquina", "", placeholder="Nome da máquina", key="hw_busca")

    f = df
    if unidades:
        f = f[f["unidade_banco"].isin(unidades)]  # filtro só com as unidades do banco
    if tipos:
        f = f[f["tipo_dispositivo"].isin(tipos)]
    if busca:
        f = f[f["maquina"].astype(str).str.contains(busca, case=False, na=False, regex=False)]
    if SITUACOES[situacao]:
        f = f[f["status"].isin(SITUACOES[situacao])]

    n = len(f)
    crit = int((f["status"] == "critico").sum())
    aten = int((f["status"] == "atencao").sum())
    sem = int((f["status"] == "sem_leitura").sum())
    ui.kpis([
        ui.kpi("Máquinas", n, sub=f"em {f['unidade_banco'].nunique()} unidades"),
        ui.kpi("CPU média", ui.fmt_num(f["uso_cpu"].mean(), 0), "%",
               sub=f"pico {ui.fmt_num(f['uso_cpu'].max(), 0)}%", cor=ui.SERIES[0]),
        ui.kpi("RAM média", ui.fmt_num(f["uso_ram"].mean(), 0), "%",
               sub=f"pico {ui.fmt_num(f['uso_ram'].max(), 0)}%", cor=ui.SERIES[6]),
        ui.kpi("Críticas", crit, sub=f"≥ {LIMITE_CRITICO:.0f}% em CPU, RAM ou disco", cor=ui.CRITICAL if crit else ui.GOOD),
        ui.kpi("Em atenção", aten, sub=f"entre {LIMITE_AVISO:.0f}% e {LIMITE_CRITICO:.0f}%", cor=ui.WARNING if aten else ui.GOOD),
        ui.kpi("Sem leitura", sem, sub=f"há mais de {SEM_LEITURA_MIN} min", cor=ui.WARNING if sem else ui.GOOD),
    ])

    if f.empty:
        ui.vazio("Nenhuma máquina para os filtros escolhidos.")
        return

    ui.secao("Uso de recursos")
    with st.container(key="lu_card_hw_graf"):
        _graficos(f)

    ui.secao(f"Máquinas · {n}")
    f = f.sort_values(["unidade", "maquina"])
    aba_uso, aba_inv = st.tabs(["Uso atual", "Inventário"])
    with aba_uso:
        _tabela_uso(f)
    with aba_inv:
        _tabela_inventario(f)
