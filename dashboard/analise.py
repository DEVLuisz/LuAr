"""
Tela "Análise" (19/11/2026): diagnóstico por máquina, unidade e geral em períodos longos (hardware e internet).

Dados: database/historico.py. Até ~7 dias vêm do banco; o que é mais antigo vem dos arquivos semanais
(C:\\LuAr_2.0\\arquivo). Hardware usa o resumo por hora; internet usa as medições.
As regras de alerta ficam em LIMITES (uma linha cada) para ajuste fácil.
"""
import threading
from datetime import datetime, timedelta

import altair as alt
import pandas as pd
import streamlit as st

import setores
import ui
from config_unidades import UNIDADES_CONFIG
from database import historico as H
from database.connection import get_connection
from hardware import _alertas_inventario

PERIODOS = {"7 dias": 7, "30 dias": 30, "90 dias": 90, "6 meses": 182, "1 ano": 365}
PLANO_PADRAO = 100.0

LIMITES = {
    "cpu_media": 60.0,       # CPU média do período ≥ 60%                -> CPU elevada
    "cpu_tempo_90": 20.0,    # ≥ 20% do tempo com CPU ≥ 90%             -> CPU elevada
    "ram_media": 85.0,       # RAM média ≥ 85%                           -> RAM elevada
    "ram_tempo_90": 30.0,    # ≥ 30% do tempo com RAM ≥ 90%             -> RAM elevada
    "disco": 90.0,           # armazenamento ≥ 90% (última hora)          -> disco quase cheio
    "download_pct": 50.0,    # download mediano < 50% do plano           -> download baixo
    "falhas_pct": 20.0,      # ≥ 20% das medições sem download           -> falhas de medição
    "latencia": 100.0,       # latência mediana ≥ 100 ms                 -> latência alta
}
CRITICO = {"cpu_tempo_90": 40.0, "ram_media": 95.0, "disco": 95.0, "download_pct": 25.0, "falhas_pct": 50.0}
SEVERIDADE = {"critico": ("Crítico", ui.CRITICAL, 0), "atencao": ("Atenção", ui.WARNING, 1),
              "ok": ("OK", ui.GOOD, 2)}


# ------------------------------------------------------------------ dados
def _periodo(dias, agora=None):
    agora = agora or ui.agora_br()
    fim = agora.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
    inicio = datetime.combine((agora - timedelta(days=dias - 1)).date(), datetime.min.time())
    return inicio, fim


_CACHE = {}  # (dias, ref_10min) -> resultado; compartilhado entre as sessões do painel
_CACHE_LOCK = threading.Lock()


def _carregar(dias, ref_10min, barra=None):
    """
    ref_10min renova a cada 10 min. Sem st.cache_data porque a barra de progresso é atualizada durante o cálculo.
    Dias completos vêm do cache em disco (database/historico.py); só a hora atual vai ao banco.
    """
    chave = (dias, ref_10min)
    with _CACHE_LOCK:
        if chave in _CACHE:
            return _CACHE[chave]
    res = _calcular(dias, barra)
    with _CACHE_LOCK:
        for k in [k for k in _CACHE if k[1] != ref_10min]:
            del _CACHE[k]
        _CACHE[chave] = res
    return res


def limpar_cache():
    """Botão "Atualizar agora" do menu."""
    with _CACHE_LOCK:
        _CACHE.clear()


def _calcular(dias, _barra=None):
    inicio, fim = _periodo(dias)
    nomes = {"monitoramento_hardware": "hardware", "testes_internet": "internet"}
    out = []
    for k, tabela in enumerate(nomes):
        def prog(i, total, dia, k=k, tabela=tabela):
            if _barra is not None:
                _barra.progress(min(1.0, (k + i / max(total, 1)) / len(nomes)),
                                text=f"Calculando {nomes[tabela]}: {dia:%d/%m} ({i + 1} de {total} dias)…")
        out.append(H.carregar_resumo(tabela, inicio, fim, get_connection, agora=ui.agora_br(), progresso=prog))
    hw, net = out
    conn = get_connection()
    try:
        maq = H.dimensao("maquinas", conn)
        inv = H.dimensao("inventario", conn)
    finally:
        conn.close()
    return hw, net, maq, inv, inicio, fim


def _plano(unidade, campo="plano_download"):
    try:
        return float(UNIDADES_CONFIG.get(unidade, {}).get(campo, PLANO_PADRAO))
    except Exception:
        return PLANO_PADRAO


def _media_pond(df, col):
    n = df["n"].sum()
    return float((df[col] * df["n"]).sum() / n) if n else None


# ------------------------------------------------------------------ métricas (funções puras, testadas)
def metricas_hardware(hw):
    """Por máquina: médias ponderadas, % do tempo ≥ 90% e uso do disco na última hora."""
    cols = ["maquina_id", "hw_horas", "cpu_media", "cpu_max", "cpu_tempo_90", "ram_media", "ram_max",
            "ram_tempo_90", "disco", "io_media", "hw_ultima"]
    if hw is None or hw.empty:
        return pd.DataFrame(columns=cols)
    hw = H.combinar_horas(hw, ["hora", "maquina_id"])
    out = []
    for mid, g in hw.groupby("maquina_id"):
        n = g["n"].sum()
        ult = g.sort_values("hora").iloc[-1]
        out.append({
            "maquina_id": int(mid), "hw_horas": len(g),
            "cpu_media": _media_pond(g, "cpu_media"), "cpu_max": float(g["cpu_max"].max()),
            "cpu_tempo_90": float(g["n_cpu_90"].sum() / n * 100) if n else None,
            "ram_media": _media_pond(g, "ram_media"), "ram_max": float(g["ram_max"].max()),
            "ram_tempo_90": float(g["n_ram_90"].sum() / n * 100) if n else None,
            "disco": float(ult["disco_media"]) if pd.notna(ult["disco_media"]) else None,
            "io_media": _media_pond(g.dropna(subset=["io_media"]), "io_media") if g["io_media"].notna().any() else None,
            "hw_ultima": ult["hora"],
        })
    return pd.DataFrame(out, columns=cols)


def metricas_internet(net):
    cols = ["maquina_id", "medicoes", "falhas_pct", "down_mediana", "up_mediana", "ping_mediana", "net_ultima"]
    if net is None or net.empty:
        return pd.DataFrame(columns=cols)
    net = net.copy()
    net["falha"] = ~(pd.to_numeric(net["download_speed"], errors="coerce") > 0)
    out = []
    for mid, g in net.groupby("maquina_id"):
        ok = g[~g["falha"]]
        out.append({
            "maquina_id": int(mid), "medicoes": len(g), "falhas_pct": float(g["falha"].mean() * 100),
            "down_mediana": ok["download_speed"].median() if len(ok) else None,
            "up_mediana": pd.to_numeric(ok["upload_speed"], errors="coerce").median() if len(ok) else None,
            "ping_mediana": pd.to_numeric(g["ping"], errors="coerce").median(),
            "net_ultima": g["timestamp"].max(),
        })
    return pd.DataFrame(out, columns=cols)


def _n(x):
    return "-" if x is None or pd.isna(x) else f"{float(x):.0f}"


def diagnosticar(r):
    """(severidade, [motivos]) de uma linha de métricas da máquina."""
    motivos, crit = [], False

    def v(c):
        x = r.get(c)
        return None if x is None or pd.isna(x) else float(x)

    cpu, cpu90 = v("cpu_media"), v("cpu_tempo_90")
    if (cpu is not None and cpu >= LIMITES["cpu_media"]) or (cpu90 is not None and cpu90 >= LIMITES["cpu_tempo_90"]):
        motivos.append(f"CPU elevada (média {_n(cpu)}%, {_n(cpu90)}% do tempo ≥ 90%)")
        crit |= cpu90 is not None and cpu90 >= CRITICO["cpu_tempo_90"]
    ram, ram90 = v("ram_media"), v("ram_tempo_90")
    if (ram is not None and ram >= LIMITES["ram_media"]) or (ram90 is not None and ram90 >= LIMITES["ram_tempo_90"]):
        motivos.append(f"RAM elevada (média {_n(ram)}%)")
        crit |= ram is not None and ram >= CRITICO["ram_media"]
    disco = v("disco")
    if disco is not None and disco >= LIMITES["disco"]:
        motivos.append(f"Disco quase cheio ({disco:.0f}%)")
        crit |= disco >= CRITICO["disco"]
    pct = v("down_pct_plano")
    if pct is not None and pct < LIMITES["download_pct"]:
        motivos.append(f"Download baixo ({_n(v('down_mediana'))} Mbps, {pct:.0f}% do plano)")
        crit |= pct < CRITICO["download_pct"]
    falhas = v("falhas_pct")
    if falhas is not None and falhas >= LIMITES["falhas_pct"]:
        motivos.append(f"Falhas de medição ({falhas:.0f}%)")
        crit |= falhas >= CRITICO["falhas_pct"]
    ping = v("ping_mediana")
    if ping is not None and ping >= LIMITES["latencia"]:
        motivos.append(f"Latência alta ({ping:.0f} ms)")
    tags = r.get("defasado") or []
    if tags:
        motivos.append("Hardware defasado: " + ", ".join(tags))
    if crit:
        return "critico", motivos
    return ("atencao" if motivos else "ok"), motivos


def montar_maquinas(hw, net, maquinas, inventario):
    """Uma linha por máquina com dados no período: cadastro + métricas + diagnóstico."""
    mh, mn = metricas_hardware(hw), metricas_internet(net)
    ids = sorted(set(mh["maquina_id"]).union(mn["maquina_id"]))
    if not ids:
        return pd.DataFrame()
    df = pd.DataFrame({"maquina_id": ids})
    cad = maquinas[["maquina_id", "maquina", "unidade"]] if not maquinas.empty else \
        pd.DataFrame(columns=["maquina_id", "maquina", "unidade"])
    df = df.merge(cad, on="maquina_id", how="left").merge(mh, on="maquina_id", how="left") \
        .merge(mn, on="maquina_id", how="left")
    df["maquina"] = df["maquina"].fillna(df["maquina_id"].map(lambda i: f"máquina {i}"))
    df["unidade"] = df["unidade"].fillna("Sem Unidade")
    df = setores.aplicar(df)  # unidade_banco = unidade do banco; unidade = setor (se houver)
    df["plano"] = df["unidade_banco"].map(_plano)
    df["down_pct_plano"] = df["down_mediana"] / df["plano"] * 100
    inv = inventario.set_index("maquina_id") if inventario is not None and not inventario.empty else None
    df["modelo_cpu"] = df["maquina_id"].map(inv["modelo_cpu"]) if inv is not None else None
    df["defasado"] = [_alertas_inventario(inv.loc[m].to_dict()) if inv is not None and m in inv.index else []
                      for m in df["maquina_id"]]
    diag = [diagnosticar(r) for r in df.to_dict("records")]
    df["severidade"] = [d[0] for d in diag]
    df["motivos"] = [d[1] for d in diag]
    df["ordem"] = df["severidade"].map(lambda s: SEVERIDADE[s][2])
    return df.sort_values(["ordem", "unidade", "maquina"]).reset_index(drop=True)


def resumo_unidades(df):
    if df.empty:
        return pd.DataFrame()
    linhas = []
    for uni, g in df.groupby("unidade_banco"):
        linhas.append({
            "unidade": uni, "maquinas": len(g),
            "criticas": int((g["severidade"] == "critico").sum()),
            "atencao": int((g["severidade"] == "atencao").sum()),
            "cpu_media": g["cpu_media"].mean(), "ram_media": g["ram_media"].mean(),
            "down_mediana": g["down_mediana"].median(), "plano": _plano(uni),
            "falhas_pct": g["falhas_pct"].mean(), "ping_mediana": g["ping_mediana"].median(),
            "defasadas": int(g["defasado"].map(bool).sum()),
        })
    out = pd.DataFrame(linhas)
    out["down_pct_plano"] = out["down_mediana"] / out["plano"] * 100
    return out.sort_values("unidade").reset_index(drop=True)


def tendencia_diaria(hw, net, ids):
    """Por dia: CPU e RAM médias (ponderadas) e download mediano das máquinas `ids`."""
    linhas = []
    if hw is not None and not hw.empty:
        h = hw[hw["maquina_id"].isin(ids)].copy()
        if not h.empty:
            h["dia"] = pd.to_datetime(h["hora"]).dt.normalize()
            for dia, g in h.groupby("dia"):
                linhas.append({"dia": dia, "serie": "CPU média (%)", "valor": _media_pond(g, "cpu_media")})
                linhas.append({"dia": dia, "serie": "RAM média (%)", "valor": _media_pond(g, "ram_media")})
    if net is not None and not net.empty:
        n = net[net["maquina_id"].isin(ids)].copy()
        n = n[pd.to_numeric(n["download_speed"], errors="coerce") > 0]
        if not n.empty:
            n["dia"] = pd.to_datetime(n["timestamp"]).dt.normalize()
            for dia, g in n.groupby("dia"):
                linhas.append({"dia": dia, "serie": "Download mediano (Mbps)", "valor": g["download_speed"].median()})
    return pd.DataFrame(linhas, columns=["dia", "serie", "valor"])


def _pct(v, casas=0):
    return "-" if v is None or pd.isna(v) else f"{float(v):.{casas}f}%"


def _tabela_maquinas(df):
    linhas = []
    for _, r in df.iterrows():
        rot, cor, _ = SEVERIDADE[r["severidade"]]
        motivos = "".join(f"<div>• {ui.esc(m)}</div>" for m in r["motivos"]) or "<span class='lu-dim'>-</span>"
        down = "-" if pd.isna(r["down_mediana"]) else \
            f"{r['down_mediana']:.0f} Mbps <span class='lu-dim'>({_pct(r['down_pct_plano'])} do plano)</span>"
        linhas.append([
            ui.pill(rot, cor),
            f"<span class='lu-strong'>{ui.esc(r['maquina'])}</span>",
            ui.esc(r["unidade"]),
            ui.barra_pct(r["cpu_media"], 60, 80),
            _pct(r["cpu_tempo_90"]),
            ui.barra_pct(r["ram_media"], 85, 95),
            ui.barra_pct(r["disco"], 90, 95),
            down,
            _pct(r["falhas_pct"]),
            ui.fmt_num(r["ping_mediana"], 0),
            f"<div class='lu-wrap'>{motivos}</div>",
        ])
    ui.tabela(["Situação", "Máquina", "Unidade", "CPU média", "CPU ≥ 90%", "RAM média", "Disco",
               "Download", "Falhas", "Latência (ms)", "Diagnóstico"], linhas)


def _tabela_unidades(u):
    linhas = []
    for _, r in u.iterrows():
        linhas.append([
            f"<span class='lu-strong'>{ui.esc(r['unidade'])}</span>",
            str(r["maquinas"]),
            ui.pill(str(r["criticas"]), ui.CRITICAL if r["criticas"] else ui.NEUTRAL),
            ui.pill(str(r["atencao"]), ui.WARNING if r["atencao"] else ui.NEUTRAL),
            ui.barra_pct(r["cpu_media"], 60, 80), ui.barra_pct(r["ram_media"], 85, 95),
            "-" if pd.isna(r["down_mediana"]) else f"{r['down_mediana']:.0f} / {r['plano']:.0f} Mbps",
            _pct(r["down_pct_plano"]), _pct(r["falhas_pct"]), ui.fmt_num(r["ping_mediana"], 0),
            str(r["defasadas"]),
        ])
    ui.tabela(["Unidade", "Máquinas", "Críticas", "Atenção", "CPU média", "RAM média", "Download mediano",
               "% do plano", "Falhas", "Latência (ms)", "Hardware defasado"], linhas)


def _grafico_tendencia(t):
    if t.empty:
        ui.vazio("Sem dados no período.")
        return
    c1, c2 = st.columns(2)
    with c1, st.container(key="lu_card_an_uso"):
        ui.titulo_grafico("CPU e RAM por dia", "Média ponderada das máquinas do filtro")
        d = t[t["serie"] != "Download mediano (Mbps)"]
        if d.empty:
            ui.vazio("Sem dados de hardware no período.")
        else:
            ui.mostrar(ui.grafico_linhas(d, "dia", "valor", "serie", "%", dominio_y=[0, 100], formato_x="%d/%m"))
    with c2, st.container(key="lu_card_an_net"):
        ui.titulo_grafico("Download por dia", "Mediana das medições válidas")
        d = t[t["serie"] == "Download mediano (Mbps)"]
        if d.empty:
            ui.vazio("Sem medições de internet no período.")
        else:
            ui.mostrar(ui.grafico_linhas(d, "dia", "valor", "serie", "Mbps", formato_x="%d/%m"))


def _detalhe_maquina(r, hw, net):
    ui.secao(f"Detalhe · {r['maquina']}")
    rot, cor, _ = SEVERIDADE[r["severidade"]]
    ui.kpis([
        ui.kpi("Situação", rot, cor=cor, sub=f"{len(r['motivos'])} alerta(s)"),
        ui.kpi("CPU média", ui.fmt_num(r["cpu_media"], 0), "%", sub=f"{ui.fmt_num(r['cpu_tempo_90'], 0)}% do tempo ≥ 90%"),
        ui.kpi("RAM média", ui.fmt_num(r["ram_media"], 0), "%", sub=f"máximo {ui.fmt_num(r['ram_max'], 0)}%"),
        ui.kpi("Disco", ui.fmt_num(r["disco"], 0), "%", sub="última hora"),
        ui.kpi("Download mediano", ui.fmt_num(r["down_mediana"], 0), "Mbps",
               sub=f"{_pct(r['down_pct_plano'])} do plano · {ui.fmt_num(r['medicoes'], 0)} medições"),
        ui.kpi("Processador", "-" if not r.get("modelo_cpu") else str(r["modelo_cpu"])[:28],
               sub=", ".join(r["defasado"]) or "sem etiqueta"),
    ])
    for m in r["motivos"]:
        st.markdown(f"<div class='lu-note'>• {ui.esc(m)}</div>", unsafe_allow_html=True)
    h = hw[hw["maquina_id"] == r["maquina_id"]] if hw is not None and not hw.empty else pd.DataFrame()
    if not h.empty:
        h = H.combinar_horas(h, ["hora", "maquina_id"]).sort_values("hora")
        d = pd.concat([h[["hora"]].assign(serie="CPU", valor=h["cpu_media"]),
                       h[["hora"]].assign(serie="RAM", valor=h["ram_media"]),
                       h[["hora"]].assign(serie="Disco", valor=h["disco_media"])])
        with st.container(key="lu_card_an_det"):
            ui.titulo_grafico("Uso por hora", "Média de cada hora")
            ui.mostrar(ui.grafico_linhas(d, "hora", "valor", "serie", "%", dominio_y=[0, 100]))
    n = net[net["maquina_id"] == r["maquina_id"]] if net is not None and not net.empty else pd.DataFrame()
    if not n.empty:
        n = n.sort_values("timestamp")
        d = pd.concat([n[["timestamp"]].assign(serie="Download", valor=n["download_speed"]),
                       n[["timestamp"]].assign(serie="Upload", valor=n["upload_speed"])]).dropna(subset=["valor"])
        if not d.empty:
            with st.container(key="lu_card_an_det_net"):
                ui.titulo_grafico("Medições de internet", "Cada ponto é uma medição")
                ui.mostrar(ui.grafico_linhas(d, "timestamp", "valor", "serie", "Mbps"))


def exibir_analise():
    ui.cabecalho("Análise", "Análise detalhada", "Consumo de hardware e internet por máquina e unidade",
                 mostrar_ao_vivo=False)
    with st.container(key="lu_filtros_an"):
        c1, c2, c3 = st.columns([1.1, 2.2, 2.0])
        periodo = c1.selectbox("Período", list(PERIODOS), key="an_periodo")

    dias = PERIODOS[periodo]
    agora = ui.agora_br()
    barra = st.progress(0.0, text="Carregando…")
    try:
        hw, net, maq, inv, inicio, fim = _carregar(dias, agora.strftime("%Y%m%d%H") + str(agora.minute // 10),
                                                             barra=barra)
    except Exception as e:
        barra.empty()
        st.error(f"Não foi possível carregar os dados agora: {e}")
        return
    barra.empty()

    df = montar_maquinas(hw, net, maq, inv)
    if df.empty:
        ui.vazio("Nenhum dado de hardware ou internet no período.")
        return
    unidades = c2.multiselect("Unidades", sorted(df["unidade_banco"].unique()), placeholder="Todas as unidades",
                              key="an_unidades")
    if unidades:
        df = df[df["unidade_banco"].isin(unidades)]
    nomes = ["Todas"] + sorted(df["maquina"].astype(str).unique())
    maquina = c3.selectbox("Máquina", nomes, key="an_maquina")

    desde = min([x for x in (hw["hora"].min() if not hw.empty else None,
                             net["timestamp"].min() if not net.empty else None) if x is not None], default=None)
    if desde is not None and pd.Timestamp(desde) > pd.Timestamp(inicio) + timedelta(days=1):
        st.markdown(f"<div class='lu-note'>Há dados a partir de {pd.Timestamp(desde):%d/%m/%Y}. "
                    f"O histórico mais longo vai se formando com o arquivamento semanal.</div>",
                    unsafe_allow_html=True)

    if maquina != "Todas":
        r = df[df["maquina"] == maquina].iloc[0]
        _detalhe_maquina(r, hw, net)
        return

    n = len(df)
    conta = lambda txt: int(df["motivos"].map(lambda ms: any(m.startswith(txt) for m in ms)).sum())  # noqa: E731
    crit, aten = int((df["severidade"] == "critico").sum()), int((df["severidade"] == "atencao").sum())
    ui.kpis([
        ui.kpi("Máquinas analisadas", n, sub=f"em {df['unidade_banco'].nunique()} unidades · {periodo}"),
        ui.kpi("Precisam de atenção", crit + aten, sub=f"{crit} críticas", cor=ui.CRITICAL if crit else ui.WARNING),
        ui.kpi("CPU elevada", conta("CPU elevada"), sub=f"média ≥ {LIMITES['cpu_media']:.0f}% ou picos frequentes",
               cor=ui.SERIES[0]),
        ui.kpi("RAM elevada", conta("RAM elevada"), sub=f"média ≥ {LIMITES['ram_media']:.0f}%", cor=ui.SERIES[1]),
        ui.kpi("Download baixo", conta("Download baixo"), sub=f"< {LIMITES['download_pct']:.0f}% do plano",
               cor=ui.SERIES[2]),
        ui.kpi("Hardware defasado", int(df["defasado"].map(bool).sum()), sub="HDD, DDR3 ou CPU antiga",
               cor=ui.SERIOUS),
    ])

    ui.secao("Tendência")
    _grafico_tendencia(tendencia_diaria(hw, net, set(df["maquina_id"])))

    ui.secao("Por unidade")
    _tabela_unidades(resumo_unidades(df))

    alerta = df[df["severidade"] != "ok"]
    ui.secao(f"Máquinas que precisam de atenção · {len(alerta)}")
    so_alerta = st.toggle("Mostrar só máquinas com alerta", value=True, key="an_so_alerta")
    tab = alerta if so_alerta else df
    if tab.empty:
        ui.vazio("Nenhuma máquina com alerta no período.")
    else:
        _tabela_maquinas(tab)
    st.markdown(
        "<div class='lu-note'>Regras: CPU elevada = média ≥ 60% ou ≥ 20% do tempo acima de 90% · RAM elevada = "
        "média ≥ 85% ou ≥ 30% do tempo acima de 90% · disco ≥ 90% · download mediano &lt; 50% do plano da unidade · "
        "falhas ≥ 20% das medições · latência mediana ≥ 100 ms · hardware defasado = HDD, DDR3 ou CPU lançada antes "
        "de 2021. Crítico: CPU ≥ 90% em 40% do tempo, RAM ≥ 95%, disco ≥ 95%, download &lt; 25% do plano ou "
        "falhas ≥ 50%.</div>", unsafe_allow_html=True)
