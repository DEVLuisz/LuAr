"""Tela "Visão Geral": internet das máquinas (download, upload, latência)."""
import altair as alt
import pandas as pd
import streamlit as st

import setores
import tabela_setor
import ui
from config_unidades import UNIDADES_CONFIG
from database.utils.carregar_dados_atuais import carregar_dados_atuais
from database.utils.carregar_historico_internet import carregar_historico_internet

PLANO_PADRAO = 100
LIMITE_DESATUALIZADA_MIN = 90  # agente mede a cada 30-35 min

PERIODOS = {  # rótulo: (agrupamento, horas)
    "24 horas": ("1 hour", 24),
    "3 dias": ("3 hours", 72),
    "7 dias": ("6 hours", 168),
}

STATUS = {  # chave: (rótulo, cor, ordem)
    "ok": ("OK", ui.GOOD, 3),
    "abaixo": ("Abaixo do plano", ui.WARNING, 2),
    "falha": ("Falha no download", ui.CRITICAL, 0),
    "desatualizada": ("Desatualizada", ui.NEUTRAL, 1),
}
SITUACOES = {
    "Todas": None,
    "OK": {"ok"},
    "Abaixo de 80% do plano": {"abaixo"},
    "Falha no download": {"falha"},
    "Sem medição recente": {"desatualizada"},
}


@st.cache_data(ttl=30, show_spinner=False)
def _dados_atuais():
    return carregar_dados_atuais()


@st.cache_data(ttl=300, show_spinner=False)
def _historico(ids, intervalo, horas):
    return carregar_historico_internet(ids, intervalo, horas)


def _plano(unidade, campo):
    try:
        return float(UNIDADES_CONFIG.get(unidade, {}).get(campo, PLANO_PADRAO))
    except Exception:
        return float(PLANO_PADRAO)


def tipo_conexao(raw):
    if raw is None or (isinstance(raw, float) and pd.isna(raw)):
        return "Desconhecida"
    s = str(raw).strip().lower()
    if "wi" in s or "wlan" in s:
        return "Wi-Fi"
    if "eth" in s or "lan" in s:
        return "Ethernet"
    if s in ("", "unknown"):
        return "Desconhecida"
    return str(raw)


def _preparar(df):
    df = df.copy()
    agora = ui.agora_br()
    if "timestamp" in df.columns and not pd.api.types.is_datetime64_any_dtype(df["timestamp"]):
        df["timestamp"] = pd.to_datetime(df["timestamp"], errors="coerce")
    for col in ("ultimo_download_valido", "ultimo_download_ts", "ip", "tipo_conexao", "ping", "upload_speed"):
        if col not in df.columns:
            df[col] = None
    df["unidade"] = df["unidade"].fillna("Sem Unidade")
    df = setores.aplicar(df)  # "unidade" passa a mostrar o setor; o plano continua o da unidade do banco
    df["conexao"] = df["tipo_conexao"].apply(tipo_conexao)
    df["plano_down"] = df["unidade_banco"].apply(lambda u: _plano(u, "plano_download"))
    df["plano_up"] = df["unidade_banco"].apply(lambda u: _plano(u, "plano_upload"))
    df["pct_down"] = pd.to_numeric(df["download_speed"], errors="coerce") / df["plano_down"] * 100
    df["pct_up"] = pd.to_numeric(df["upload_speed"], errors="coerce") / df["plano_up"] * 100
    idade = (agora - df["timestamp"]).dt.total_seconds() / 60

    def status(i):
        if pd.isna(df.at[i, "timestamp"]) or idade.at[i] > LIMITE_DESATUALIZADA_MIN:
            return "desatualizada"
        if pd.isna(df.at[i, "download_speed"]):
            return "falha"
        if df.at[i, "pct_down"] < 80:
            return "abaixo"
        return "ok"

    df["status"] = [status(i) for i in df.index]
    return df


# ------------------------------------------------------------------ células da tabela
def _celula_velocidade(valor, pct, plano):
    if valor is None or pd.isna(valor):
        return "<span class='lu-dim'>-</span>"
    cor = ui.GOOD if pct >= 80 else ui.WARNING if pct >= 50 else ui.CRITICAL
    largura = max(2.0, min(100.0, pct))
    return (
        f"<div class='lu-speed' title='{pct:.0f}% do plano de {plano:.0f} Mbps'>"
        f"<div class='lu-speed-top'><span class='lu-mono'>{float(valor):.1f} Mbps</span>"
        f"<span class='lu-dim'>{pct:.0f}%</span></div>"
        f"<div class='lu-bar-track'><div class='lu-bar-fill' style='width:{largura:.0f}%;--c:{cor}'></div></div></div>"
    )


def _celula_download(r):
    if r["download_speed"] is None or pd.isna(r["download_speed"]):
        ultimo = r.get("ultimo_download_valido")
        if ultimo is not None and not pd.isna(ultimo):
            quando = ui.fmt_ts(r.get("ultimo_download_ts"))
            return (f"<span style='color:{ui.CRITICAL}'>falhou</span> · último {float(ultimo):.1f} Mbps"
                    f" <span class='lu-dim'>({ui.esc(quando)})</span>")
        return f"<span style='color:{ui.CRITICAL}'>falhou</span>"
    return _celula_velocidade(r["download_speed"], r["pct_down"], r["plano_down"])


def _linhas_tabela(df):
    agora = ui.agora_br()
    linhas = []
    for _, r in df.iterrows():
        rot, cor, _ = STATUS[r["status"]]
        ping = r.get("ping")
        linhas.append([
            ui.pill(rot, cor),
            f"<span class='lu-strong'>{ui.esc(r['maquina'])}</span>",
            ui.esc(r["unidade"]),
            _celula_download(r),
            _celula_velocidade(r["upload_speed"], r["pct_up"], r["plano_up"]),
            f"<span class='lu-mono'>{float(ping):.1f} ms</span>" if ping is not None and not pd.isna(ping) else "-",
            f"<span class='lu-tag'>{ui.esc(r['conexao'])}</span>",
            f"<span class='lu-mono lu-dim'>{ui.esc(r.get('ip'))}</span>",
            f"{ui.tempo_relativo(r['timestamp'], agora)}<br><span class='lu-dim'>{ui.fmt_ts(r['timestamp'])}</span>",
        ])
    return linhas


# ------------------------------------------------------------------ gráficos
def _grafico_por_unidade(df, coluna_pct, titulo):
    base = (
        df.dropna(subset=[coluna_pct])
        .groupby("unidade_banco", as_index=False)  # gráfico só com as unidades do banco (sem setor)
        .agg(pct=(coluna_pct, "median"), maquinas=("maquina", "count"))
        .rename(columns={"unidade_banco": "unidade"})
    )
    if base.empty:
        ui.vazio("Sem medições válidas para os filtros.")
        return
    base["pct_barra"] = base["pct"].clip(upper=150)
    base["faixa"] = pd.cut(base["pct"], [-1, 50, 80, 1e9], labels=["< 50%", "50–80%", "≥ 80%"]).astype(str)
    cores = alt.Scale(domain=["≥ 80%", "50–80%", "< 50%"], range=[ui.GOOD, ui.WARNING, ui.CRITICAL])
    y = alt.Y("unidade:N", sort="-x", title=None, axis=alt.Axis(labelLimit=200))
    barras = alt.Chart(base).mark_bar(cornerRadiusEnd=4, height={"band": 0.62}).encode(
        x=alt.X("pct_barra:Q", title=titulo, scale=alt.Scale(domain=[0, 150])),
        y=y,
        color=alt.Color("faixa:N", scale=cores, title=None),
        tooltip=[alt.Tooltip("unidade:N", title="Unidade"),
                 alt.Tooltip("pct:Q", title="% do plano", format=".0f"),
                 alt.Tooltip("maquinas:Q", title="Máquinas")],
    )
    rotulos = alt.Chart(base).mark_text(align="left", dx=6, fontSize=11, color=ui.INK_2).encode(
        x="pct_barra:Q", y=y, text=alt.Text("pct:Q", format=".0f"))
    meta = alt.Chart(pd.DataFrame({"x": [80]})).mark_rule(color=ui.INK_2, strokeDash=[4, 4], opacity=0.5).encode(x="x:Q")
    ui.mostrar(alt.layer(barras, meta, rotulos), altura=max(160, 34 * len(base)))


def _graficos_historico(df):
    c_tit, c_per = st.columns([3, 1.2])
    with c_tit:
        ui.titulo_grafico("Tendência da internet", "Medianas de todas as máquinas filtradas")
    with c_per:
        periodo = st.radio("Período", list(PERIODOS), index=list(PERIODOS).index("24 horas"), key="vg_periodo",
                                    horizontal=True, label_visibility="collapsed")
    intervalo, horas = PERIODOS[periodo]
    ids = tuple(sorted(int(i) for i in df["maquina_id"].dropna().unique())) if "maquina_id" in df.columns else ()
    try:
        hist = _historico(ids, intervalo, horas)
    except Exception:
        st.error("Não foi possível carregar o histórico agora. Tente novamente em instantes.")
        return
    if hist is None or hist.empty:
        ui.vazio("Sem medições no período para as máquinas filtradas.")
        return

    c1, c2 = st.columns([1.6, 1])
    with c1:
        ui.titulo_grafico("Velocidade mediana (Mbps)")
        longo = hist.melt(id_vars="intervalo", value_vars=["download_mediano", "upload_mediano"],
                          var_name="serie", value_name="mbps")
        longo["serie"] = longo["serie"].map({"download_mediano": "Download", "upload_mediano": "Upload"})
        ui.mostrar(ui.grafico_linhas(longo, "intervalo", "mbps", "serie", "Mbps",
                                     cores={"Download": ui.SERIES[0], "Upload": ui.SERIES[1]},
                                     rotulos_diretos=False), altura=260)
    with c2:
        ui.titulo_grafico("Medições sem download (%)")
        barras = alt.Chart(hist).mark_bar(cornerRadiusTopLeft=3, cornerRadiusTopRight=3, color=ui.SERIES[7]).encode(
            x=alt.X("intervalo:T", title=None, axis=alt.Axis(format="%d/%m %H:%M", labelOverlap=True)),
            y=alt.Y("falha_pct:Q", title="% das medições", scale=alt.Scale(domain=[0, 100])),
            tooltip=[alt.Tooltip("intervalo:T", title="Início", format="%d/%m %H:%M"),
                     alt.Tooltip("falha_pct:Q", title="Sem download (%)", format=".1f"),
                     alt.Tooltip("medicoes:Q", title="Medições"),
                     alt.Tooltip("ping_mediano:Q", title="Latência mediana (ms)", format=".1f")],
        )
        ui.mostrar(barras, altura=260)


# ------------------------------------------------------------------ tela
def exibir_visao_geral():
    ui.cabecalho("Internet", "Visão Geral", "Última medição de cada máquina e tendência das unidades")
    tabela_setor.aviso_salvo()

    try:
        df = _dados_atuais()
    except Exception:
        st.error("Não foi possível consultar o banco agora. Tente novamente em instantes.")
        return
    if df is None or df.empty:
        ui.vazio("Nenhuma medição de internet encontrada.")
        return
    df = _preparar(df)

    # ---------------- filtros
    with st.container(key="lu_filtros_vg"):
        c1, c2, c3, c4 = st.columns([2.2, 1.2, 1.5, 1.6])
        unidades = c1.multiselect("Unidades", sorted(df["unidade_banco"].unique()), placeholder="Todas as unidades",
                                  key="vg_unidades")
        conexoes = ["Todas"] + sorted(df["conexao"].unique())
        conexao = c2.selectbox("Conexão", conexoes, key="vg_conexao")
        situacao = c3.selectbox("Situação", list(SITUACOES), key="vg_situacao")
        busca = c4.text_input("Buscar máquina", "", placeholder="Nome da máquina", key="vg_busca")

    f = df
    if unidades:
        f = f[f["unidade_banco"].isin(unidades)]  # filtro só com as unidades do banco
    if conexao != "Todas":
        f = f[f["conexao"] == conexao]
    if busca:
        f = f[f["maquina"].astype(str).str.contains(busca, case=False, na=False, regex=False)]
    escopo = f  # KPIs e gráficos ignoram o filtro de situação (é um recorte da tabela)
    if SITUACOES[situacao]:
        f = f[f["status"].isin(SITUACOES[situacao])]

    # ---------------- KPIs
    n = len(escopo)
    down = pd.to_numeric(escopo["download_speed"], errors="coerce")
    up = pd.to_numeric(escopo["upload_speed"], errors="coerce")
    ping = pd.to_numeric(escopo["ping"], errors="coerce")
    falhas = int((escopo["status"] == "falha").sum())
    desat = int((escopo["status"] == "desatualizada").sum())
    abaixo = int((escopo["status"] == "abaixo").sum())
    ui.kpis([
        ui.kpi("Máquinas", n, sub=f"em {escopo['unidade_banco'].nunique()} unidades"),
        ui.kpi("Download mediano", ui.fmt_num(down.median()), "Mbps",
               sub=f"{abaixo} abaixo de 80% do plano", cor=ui.SERIES[0]),
        ui.kpi("Upload mediano", ui.fmt_num(up.median()), "Mbps", sub="última medição", cor=ui.SERIES[1]),
        ui.kpi("Latência mediana", ui.fmt_num(ping.median()), "ms", sub="última medição", cor=ui.ACCENT_2),
        ui.kpi("Falhas de download", falhas, sub=f"{(falhas / n * 100 if n else 0):.0f}% das máquinas",
               cor=ui.CRITICAL if falhas else ui.GOOD),
        ui.kpi("Desatualizadas", desat, sub=f"sem medição há +{LIMITE_DESATUALIZADA_MIN} min",
               cor=ui.WARNING if desat else ui.GOOD),
    ])

    if escopo.empty:
        ui.vazio("Nenhuma máquina para os filtros escolhidos.")
        return

    # ---------------- gráficos
    ui.secao("Histórico")
    with st.container(key="lu_card_vg_hist"):
        _graficos_historico(escopo)

    ui.secao("Desempenho por unidade")
    c1, c2 = st.columns(2)
    with c1, st.container(key="lu_card_vg_down"):
        ui.titulo_grafico("Download em relação ao plano", "Mediana da última medição das máquinas · linha = 80%")
        _grafico_por_unidade(escopo, "pct_down", "% do plano de download")
    with c2, st.container(key="lu_card_vg_up"):
        ui.titulo_grafico("Upload em relação ao plano", "Mediana da última medição das máquinas · linha = 80%")
        _grafico_por_unidade(escopo, "pct_up", "% do plano de upload")

    # ---------------- tabela
    ui.secao(f"Máquinas · {len(f)}")
    if f.empty:
        ui.vazio("Nenhuma máquina nesta situação.")
        return
    f = f.sort_values(["unidade", "maquina"])
    tabela_setor.tabela(["Status", "Máquina", "Unidade", "Download", "Upload", "Latência", "Conexão", "IP",
                         "Última medição"], _linhas_tabela(f), f, key="vg_tabela")
    st.markdown("<div class='lu-note'>Barras: velocidade em relação ao plano contratado da unidade "
                "(verde ≥ 80%, amarelo 50–80%, vermelho &lt; 50%). Quando o download da última medição falha, "
                "aparece o último valor válido dos 7 dias."
                "{}</div>".format(" Administradores trocam o setor passando o mouse na coluna Unidade."
                                  if tabela_setor.usuario_pode_gerenciar() else ""), unsafe_allow_html=True)
