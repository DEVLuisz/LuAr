"""
Tema visual do painel LuAr: CSS, componentes HTML (KPIs, tabelas, barras) e estilo dos gráficos Altair.

Todo texto vindo do banco/agentes deve passar por `esc()` antes de entrar em HTML.
"""
import html as _html
from datetime import datetime
from zoneinfo import ZoneInfo

import altair as alt
import pandas as pd
import streamlit as st

TZ_BR = ZoneInfo("America/Sao_Paulo")

# ---------------------------------------------------------------- paleta
# Interface (não-dados)
ACCENT = "#22d3ee"
ACCENT_2 = "#8b5cf6"
BG = "#070b12"
SURFACE = "#0e1521"
SURFACE_2 = "#131c2b"
BORDER = "rgba(148, 197, 255, 0.10)"
INK = "#e6edf7"
INK_2 = "#a9b6c9"
MUTED = "#6f7d92"
GRID = "#1c2738"
AXIS = "#2a3850"

# Séries categóricas (ordem fixa, validada para fundo escuro: CVD/contraste OK)
SERIES = ["#3987e5", "#d95926", "#199e70", "#c98500", "#d55181", "#008300", "#9085e9", "#e66767"]

# Status (reservado: sempre acompanhado de rótulo/ícone)
GOOD = "#0ca30c"
WARNING = "#fab219"
SERIOUS = "#ec835a"
CRITICAL = "#d03b3b"
NEUTRAL = "#56637a"

FONT = "Inter, 'Segoe UI', system-ui, sans-serif"
MONO = "'JetBrains Mono', 'Cascadia Mono', Consolas, monospace"


# Símbolo do LuAr: lua crescente (SVG inline, centralizado pelo .lu-brand-mark).
LOGO_LUA = (
    "<svg viewBox='0 0 24 24' aria-label='LuAr' role='img'>"
    "<path d='M20.5 14.2A8.6 8.6 0 1 1 9.8 3.5a7 7 0 0 0 10.7 10.7z' fill='currentColor'/></svg>"
)

PERFIS = {"admin": "Administrador", "gerente": "Visualização"}


def nome_perfil(tipo):
    """Texto do perfil no menu lateral (admin -> Administrador, gerente -> Visualização)."""
    return PERFIS.get(str(tipo or "").strip().lower(), str(tipo or "-"))


def esc(v):
    """Escapa texto para HTML. Nulo vira '-'."""
    if v is None or (not isinstance(v, str) and pd.isna(v)):
        return "-"
    return _html.escape(str(v))


def agora_br():
    """Agora em Brasília, sem fuso (mesma convenção dos timestamps do banco)."""
    return datetime.now(TZ_BR).replace(tzinfo=None)


def tempo_relativo(ts, agora=None):
    """'há 12 min', 'há 3 h', 'há 2 dias'."""
    if ts is None or pd.isna(ts):
        return "-"
    try:
        ts = pd.Timestamp(ts)
        if ts.tzinfo is not None:
            ts = ts.tz_convert(TZ_BR).tz_localize(None)
        seg = ((agora or agora_br()) - ts.to_pydatetime()).total_seconds()
    except Exception:
        return "-"
    if seg < 60:
        return "agora"
    minutos = int(seg // 60)
    if minutos < 60:
        return f"há {minutos} min"
    horas = minutos // 60
    if horas < 48:
        return f"há {horas} h"
    return f"há {horas // 24} dias"


def fmt_ts(ts):
    if ts is None or pd.isna(ts):
        return "-"
    try:
        return pd.Timestamp(ts).strftime("%d/%m %H:%M")
    except Exception:
        return esc(ts)


def fmt_num(v, casas=1):
    if v is None or pd.isna(v):
        return "-"
    return f"{float(v):.{casas}f}"


# ---------------------------------------------------------------- CSS
# Tabelas, pílulas e barras: usado pelo painel e pelo componente de tabela (iframe).
_CSS_TABELA = f"""
/* ---------- tabelas ---------- */
.lu-table-wrap {{
  border: 1px solid var(--lu-border); border-radius: 14px; overflow: auto; max-height: 560px;
  background: rgba(10,16,26,0.85);
}}
table.lu-table {{ width: 100%; border-collapse: separate; border-spacing: 0; font-size: 13px; }}
table.lu-table thead th {{
  position: sticky; top: 0; z-index: 1; text-align: left; padding: 11px 12px;
  background: #0d1522; color: var(--lu-muted); font-family: {MONO}; font-weight: 500;
  font-size: 10px; letter-spacing: 1.6px; text-transform: uppercase; border-bottom: 1px solid var(--lu-border);
  white-space: nowrap;
}}
table.lu-table td {{ padding: 9px 12px; border-bottom: 1px solid rgba(148,197,255,0.06); color: var(--lu-ink); vertical-align: middle; white-space: nowrap; }}
table.lu-table tbody tr:hover td {{ background: rgba(34,211,238,0.045); }}
table.lu-table tbody tr:last-child td {{ border-bottom: none; }}
.lu-strong {{ font-weight: 600; }}
.lu-dim {{ color: var(--lu-muted); font-size: 12px; }}
.lu-mono {{ font-family: {MONO}; font-size: 12px; font-variant-numeric: tabular-nums; }}
.lu-wrap {{ white-space: normal; min-width: 180px; max-width: 340px; color: var(--lu-ink-2); font-size: 12px; }}

.lu-pill {{
  display:inline-flex; align-items:center; gap:6px; padding: 2px 9px 2px 7px; border-radius: 999px;
  font-size: 11px; font-weight: 500; white-space: nowrap;
  border: 1px solid color-mix(in srgb, var(--c) 45%, transparent);
  background: color-mix(in srgb, var(--c) 14%, transparent); color: var(--lu-ink);
}}
.lu-pill::before {{ content:""; width:7px; height:7px; border-radius:50%; background: var(--c); box-shadow: 0 0 8px var(--c); }}
.lu-tag {{
  display:inline-block; padding: 1px 7px; border-radius: 6px; font-family: {MONO}; font-size: 10px;
  border: 1px solid rgba(148,197,255,0.18); color: var(--lu-ink-2); margin-left: 4px;
}}
.lu-bar {{ display:flex; align-items:center; gap: 8px; min-width: 130px; }}
.lu-bar-track {{ flex: 1; height: 6px; border-radius: 4px; background: rgba(148,197,255,0.09); overflow: hidden; min-width: 70px; }}
.lu-bar-fill {{ height: 100%; border-radius: 4px; background: var(--c); box-shadow: 0 0 10px color-mix(in srgb, var(--c) 60%, transparent); }}
.lu-bar-val {{ font-family: {MONO}; font-size: 12px; min-width: 40px; text-align: right; font-variant-numeric: tabular-nums; }}
.lu-speed {{ display:flex; flex-direction:column; gap: 4px; min-width: 150px; }}
.lu-speed .lu-bar-track {{ flex: none; height: 6px; width: 100%; }}
.lu-speed-top {{ display:flex; justify-content:space-between; gap: 8px; align-items: baseline; }}
"""

_CSS = f"""
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=JetBrains+Mono:wght@400;500;600&display=swap');

:root {{
  --lu-bg: {BG}; --lu-surface: {SURFACE}; --lu-surface-2: {SURFACE_2};
  --lu-border: {BORDER}; --lu-ink: {INK}; --lu-ink-2: {INK_2}; --lu-muted: {MUTED};
  --lu-accent: {ACCENT}; --lu-accent-2: {ACCENT_2};
  --lu-good: {GOOD}; --lu-warn: {WARNING}; --lu-serious: {SERIOUS}; --lu-crit: {CRITICAL};
}}

html, body, .stApp, [data-testid="stAppViewContainer"] {{
  font-family: {FONT};
}}
.stApp {{
  background:
    radial-gradient(1200px 600px at 85% -10%, rgba(139,92,246,0.10), transparent 60%),
    radial-gradient(900px 500px at -10% 10%, rgba(34,211,238,0.08), transparent 60%),
    {BG};
  color: var(--lu-ink);
}}
.stApp::before {{
  content: ""; position: fixed; inset: 0; pointer-events: none; z-index: 0;
  background-image:
    linear-gradient(rgba(148,197,255,0.035) 1px, transparent 1px),
    linear-gradient(90deg, rgba(148,197,255,0.035) 1px, transparent 1px);
  background-size: 48px 48px;
  mask-image: linear-gradient(to bottom, black, transparent 70%);
}}
[data-testid="stHeader"] {{ background: transparent; }}
[data-testid="stDecoration"], footer, [data-testid="stAppDeployButton"] {{ display: none !important; }}
.block-container {{ padding-top: 2.2rem; padding-bottom: 3rem; max-width: 1500px; }}

/* ---------- sidebar ---------- */
[data-testid="stSidebar"] {{
  background: linear-gradient(180deg, #0a111c 0%, #070b12 100%);
  border-right: 1px solid var(--lu-border);
}}
[data-testid="stSidebar"] [role="radiogroup"] {{ gap: 4px; display: flex; flex-direction: column; align-items: stretch; }}
[data-testid="stSidebar"] [data-testid="stRadio"], [data-testid="stSidebar"] [data-testid="stRadio"] > div {{ width: 100%; }}
[data-testid="stSidebar"] [role="radiogroup"] label {{
  box-sizing: border-box; max-width: none;
  width: 100%; padding: 9px 12px; border-radius: 10px; margin: 0;
  border: 1px solid transparent; transition: all .15s ease;
}}
[data-testid="stSidebar"] [role="radiogroup"] label:hover {{
  background: rgba(34,211,238,0.06); border-color: var(--lu-border);
}}
[data-testid="stSidebar"] [role="radiogroup"] label:has(input:checked) {{
  background: linear-gradient(90deg, rgba(34,211,238,0.16), rgba(139,92,246,0.08));
  border-color: rgba(34,211,238,0.35);
  box-shadow: inset 3px 0 0 var(--lu-accent);
}}
[data-testid="stSidebar"] [role="radiogroup"] label > div:first-child {{ display: none; }}
[data-testid="stSidebar"] [role="radiogroup"] label p {{ font-size: 14px; font-weight: 500; }}

.lu-brand {{ display:flex; align-items:center; gap:12px; padding: 4px 4px 18px; }}
.lu-brand-mark {{
  width: 40px; height: 40px; border-radius: 12px; display:grid; place-items:center;
  background: linear-gradient(135deg, var(--lu-accent), var(--lu-accent-2));
  box-shadow: 0 0 24px rgba(34,211,238,0.35); color: #04131a; font-weight: 700; font-size: 18px;
}}
.lu-brand-mark svg {{ width: 58%; height: 58%; display: block; }}
.lu-brand-name {{ font-size: 20px; font-weight: 700; letter-spacing: .5px; color: var(--lu-ink); line-height: 1.1; }}
.lu-brand-sub {{ font-family: {MONO}; font-size: 10px; letter-spacing: 2px; color: var(--lu-muted); text-transform: uppercase; }}
.lu-user {{
  display:flex; align-items:center; gap:10px; padding: 10px 12px; margin: 8px 0 16px;
  background: var(--lu-surface); border: 1px solid var(--lu-border); border-radius: 12px;
}}
.lu-avatar {{
  width: 32px; height: 32px; border-radius: 50%; display:grid; place-items:center;
  background: rgba(139,92,246,0.18); color: #c4b5fd; font-weight: 600; font-size: 13px;
  border: 1px solid rgba(139,92,246,0.35);
}}
.lu-user-name {{ font-size: 13px; font-weight: 600; color: var(--lu-ink); }}
.lu-user-role {{ font-family: {MONO}; font-size: 10px; letter-spacing: 1.5px; color: var(--lu-muted); text-transform: uppercase; }}
.lu-side-label {{
  font-family: {MONO}; font-size: 10px; letter-spacing: 2px; color: var(--lu-muted);
  text-transform: uppercase; margin: 18px 4px 6px;
}}

/* ---------- cabeçalho da página ---------- */
.lu-page {{ display:flex; justify-content:space-between; align-items:flex-end; gap: 16px; flex-wrap: wrap; margin-bottom: 18px; }}
.lu-eyebrow {{ font-family: {MONO}; font-size: 11px; letter-spacing: 3px; color: var(--lu-accent); text-transform: uppercase; }}
.lu-title {{
  font-size: 30px; font-weight: 700; margin: 4px 0 2px; line-height: 1.15;
  background: linear-gradient(90deg, #f3f7ff 0%, #b9e9f5 55%, #c9b8ff 100%);
  -webkit-background-clip: text; background-clip: text; color: transparent;
}}
.lu-subtitle {{ color: var(--lu-ink-2); font-size: 14px; }}
.lu-live {{
  display:inline-flex; align-items:center; gap:8px; padding: 6px 12px; border-radius: 999px;
  border: 1px solid var(--lu-border); background: rgba(14,21,33,0.7);
  font-family: {MONO}; font-size: 11px; color: var(--lu-ink-2); white-space: nowrap;
}}
.lu-live i {{
  width: 8px; height: 8px; border-radius: 50%; background: var(--lu-good);
  box-shadow: 0 0 0 0 rgba(12,163,12,0.7); animation: lu-pulse 2s infinite;
}}
@keyframes lu-pulse {{
  0% {{ box-shadow: 0 0 0 0 rgba(12,163,12,0.6); }}
  70% {{ box-shadow: 0 0 0 8px rgba(12,163,12,0); }}
  100% {{ box-shadow: 0 0 0 0 rgba(12,163,12,0); }}
}}

/* ---------- seções ---------- */
.lu-section {{ display:flex; align-items:center; gap: 12px; margin: 26px 0 10px; }}
.lu-section span {{
  font-family: {MONO}; font-size: 11px; letter-spacing: 2.5px; text-transform: uppercase; color: var(--lu-ink-2);
  white-space: nowrap;
}}
.lu-section::after {{
  content:""; flex:1; height:1px;
  background: linear-gradient(90deg, rgba(34,211,238,0.35), transparent);
}}
.lu-chart-title {{ font-size: 14px; font-weight: 600; color: var(--lu-ink); margin: 2px 0 0; }}
.lu-chart-sub {{ font-size: 12px; color: var(--lu-muted); margin-bottom: 4px; }}
.lu-note {{ font-size: 12px; color: var(--lu-muted); margin-top: 4px; }}

/* ---------- KPIs ---------- */
.lu-kpis {{ display:grid; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); gap: 12px; margin: 6px 0 4px; }}
.lu-kpi {{
  position: relative; overflow: hidden; padding: 14px 16px 13px; border-radius: 14px;
  background: linear-gradient(160deg, rgba(19,28,43,0.95), rgba(10,16,26,0.95));
  border: 1px solid var(--lu-border);
}}
.lu-kpi::before {{
  content:""; position:absolute; left:0; top:0; right:0; height:2px;
  background: linear-gradient(90deg, var(--lu-kpi-c, var(--lu-accent)), transparent 80%);
}}
.lu-kpi-label {{ font-family: {MONO}; font-size: 10px; letter-spacing: 1.8px; text-transform: uppercase; color: var(--lu-muted); }}
.lu-kpi-value {{ font-size: 28px; font-weight: 600; color: var(--lu-ink); margin-top: 6px; line-height: 1.1; }}
.lu-kpi-value small {{ font-size: 13px; font-weight: 500; color: var(--lu-ink-2); margin-left: 4px; }}
.lu-kpi-sub {{ font-size: 12px; color: var(--lu-ink-2); margin-top: 4px; }}

/* ---------- containers com borda (filtros e cartões) ---------- */
[data-testid="stVerticalBlockBorderWrapper"]:has(> div > [class*="st-key-lu_card"]),
[class*="st-key-lu_card"], [class*="st-key-lu_filtros"] {{
  background: rgba(14,21,33,0.72);
  border: 1px solid var(--lu-border) !important;
  border-radius: 16px;
  padding: 14px 16px 10px;
  backdrop-filter: blur(6px);
}}
[class*="st-key-lu_filtros"] {{
  background: linear-gradient(90deg, rgba(34,211,238,0.05), rgba(139,92,246,0.04)), rgba(14,21,33,0.72);
}}
[class*="st-key-lu_filtros"] [data-testid="stWidgetLabel"] p, [class*="st-key-lu_card"] [data-testid="stWidgetLabel"] p {{
  font-family: {MONO}; font-size: 10px !important; letter-spacing: 1.6px; text-transform: uppercase; color: var(--lu-muted) !important;
}}

/* widgets */
[data-baseweb="select"] > div, [data-testid="stTextInput"] input, [data-testid="stNumberInput"] input {{
  background: {SURFACE_2} !important; border-color: rgba(148,197,255,0.14) !important; border-radius: 10px !important;
}}
[data-baseweb="tag"] {{ background: rgba(34,211,238,0.14) !important; border: 1px solid rgba(34,211,238,0.3); }}
[data-baseweb="tag"] span {{ color: #b9f3fc !important; }}
.stButton > button, [data-testid="stFormSubmitButton"] > button {{
  border-radius: 10px; border: 1px solid rgba(34,211,238,0.35);
  background: linear-gradient(90deg, rgba(34,211,238,0.12), rgba(139,92,246,0.10));
  color: var(--lu-ink); font-weight: 500; transition: all .15s ease;
}}
.stButton > button:hover, [data-testid="stFormSubmitButton"] > button:hover {{
  border-color: var(--lu-accent); box-shadow: 0 0 18px rgba(34,211,238,0.25); color: #fff;
}}
/* rádios horizontais da área principal viram controle segmentado */
[data-testid="stMain"] [data-testid="stRadio"] [role="radiogroup"] {{
  display: inline-flex; flex-wrap: wrap; gap: 2px; padding: 3px; border-radius: 11px;
  background: {SURFACE_2}; border: 1px solid rgba(148,197,255,0.12); float: right;
}}
[data-testid="stMain"] [data-testid="stRadio"] [role="radiogroup"] label {{
  margin: 0; padding: 4px 11px; border-radius: 8px; cursor: pointer; transition: all .15s ease;
}}
[data-testid="stMain"] [data-testid="stRadio"] [role="radiogroup"] label > div:first-child {{ display: none; }}
[data-testid="stMain"] [data-testid="stRadio"] [role="radiogroup"] label p {{ font-size: 12px; color: var(--lu-ink-2); }}
[data-testid="stMain"] [data-testid="stRadio"] [role="radiogroup"] label:has(input:checked) {{
  background: linear-gradient(90deg, rgba(34,211,238,0.22), rgba(139,92,246,0.16));
  box-shadow: 0 0 12px rgba(34,211,238,0.18);
}}
[data-testid="stMain"] [data-testid="stRadio"] [role="radiogroup"] label:has(input:checked) p {{ color: #fff; }}
[data-testid="stTabs"] [role="tablist"] {{ gap: 6px; border-bottom: 1px solid var(--lu-border); }}
[data-testid="stTabs"] [role="tab"] {{ padding: 8px 14px; border-radius: 10px 10px 0 0; }}
[data-testid="stTabs"] [role="tab"][aria-selected="true"] p {{ color: var(--lu-accent); }}
[data-testid="stExpander"] details {{ background: rgba(14,21,33,0.6); border: 1px solid var(--lu-border); border-radius: 12px; }}

{_CSS_TABELA}
/* ---------- login ---------- */
.lu-login-head {{ text-align:center; margin: 6vh 0 18px; }}
.lu-login-head .lu-brand-mark {{ width: 64px; height: 64px; font-size: 28px; margin: 0 auto 14px; border-radius: 18px; }}
.lu-empty {{
  padding: 28px; text-align: center; border: 1px dashed rgba(148,197,255,0.18); border-radius: 14px;
  color: var(--lu-ink-2); background: rgba(14,21,33,0.5);
}}
</style>
"""


def aplicar_tema():
    st.markdown(_CSS, unsafe_allow_html=True)


# ---------------------------------------------------------------- componentes
def cabecalho(eyebrow, titulo, subtitulo="", mostrar_ao_vivo=True):
    live = (
        f"<div class='lu-live'><i></i>ATUALIZADO {agora_br().strftime('%H:%M')}</div>"
        if mostrar_ao_vivo else ""
    )
    st.markdown(
        f"<div class='lu-page'><div><div class='lu-eyebrow'>{esc(eyebrow)}</div>"
        f"<div class='lu-title'>{esc(titulo)}</div>"
        f"<div class='lu-subtitle'>{esc(subtitulo)}</div></div>{live}</div>",
        unsafe_allow_html=True,
    )


def secao(texto):
    st.markdown(f"<div class='lu-section'><span>{esc(texto)}</span></div>", unsafe_allow_html=True)


def titulo_grafico(titulo, sub=""):
    st.markdown(
        f"<div class='lu-chart-title'>{esc(titulo)}</div>"
        + (f"<div class='lu-chart-sub'>{esc(sub)}</div>" if sub else ""),
        unsafe_allow_html=True,
    )


def kpi(label, valor, unidade="", sub="", cor=ACCENT):
    """Retorna o HTML de um indicador. Junte vários com kpis()."""
    u = f"<small>{esc(unidade)}</small>" if unidade else ""
    s = f"<div class='lu-kpi-sub'>{sub}</div>" if sub else ""
    return (f"<div class='lu-kpi' style='--lu-kpi-c:{cor}'><div class='lu-kpi-label'>{esc(label)}</div>"
            f"<div class='lu-kpi-value'>{esc(valor)}{u}</div>{s}</div>")


def kpis(itens):
    st.markdown(f"<div class='lu-kpis'>{''.join(itens)}</div>", unsafe_allow_html=True)


def vazio(texto):
    st.markdown(f"<div class='lu-empty'>{esc(texto)}</div>", unsafe_allow_html=True)


def pill(texto, cor):
    return f"<span class='lu-pill' style='--c:{cor}'>{esc(texto)}</span>"


def cor_uso(v, aviso=70.0, critico=90.0):
    if v is None or pd.isna(v):
        return NEUTRAL
    v = float(v)
    if v >= critico:
        return CRITICAL
    if v >= aviso:
        return WARNING
    return GOOD


def barra_pct(v, aviso=70.0, critico=90.0):
    if v is None or pd.isna(v):
        return "<span class='lu-dim'>-</span>"
    try:
        v = float(v)
    except Exception:
        return esc(v)
    pct = max(0.0, min(100.0, v))
    cor = cor_uso(v, aviso, critico)
    return (f"<div class='lu-bar'><div class='lu-bar-track'><div class='lu-bar-fill' "
            f"style='width:{pct:.0f}%;--c:{cor}'></div></div><span class='lu-bar-val'>{pct:.0f}%</span></div>")


def css_tabela():
    """CSS das tabelas com as variáveis de cor, para páginas fora do app (componente em iframe)."""
    return (f":root {{ --lu-border: {BORDER}; --lu-ink: {INK}; --lu-ink-2: {INK_2}; --lu-muted: {MUTED};"
            f" --lu-accent: {ACCENT}; --lu-accent-2: {ACCENT_2}; --lu-surface: {SURFACE}; --lu-surface-2: {SURFACE_2}; }}\n"
            + _CSS_TABELA)


def tabela(colunas, linhas):
    """colunas: lista de títulos; linhas: lista de listas de HTML já escapado."""
    head = "".join(f"<th>{esc(c)}</th>" for c in colunas)
    body = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in linha) + "</tr>" for linha in linhas)
    st.markdown(
        f"<div class='lu-table-wrap'><table class='lu-table'><thead><tr>{head}</tr></thead>"
        f"<tbody>{body}</tbody></table></div>",
        unsafe_allow_html=True,
    )


# ---------------------------------------------------------------- gráficos
def estilizar(chart, altura=280, pad_dir=12):
    """Aplica o tema escuro do painel a um gráfico Altair (use st.altair_chart(..., theme=None))."""
    return (
        chart.properties(height=altura)
        .configure(background="transparent", font=FONT, padding={"left": 4, "right": pad_dir, "top": 8, "bottom": 4})
        .configure_view(stroke=None)
        .configure_axis(
            labelColor=MUTED, titleColor=INK_2, gridColor=GRID, domainColor=AXIS, tickColor=AXIS,
            labelFontSize=11, titleFontSize=11, titleFontWeight=500, gridDash=[2, 4], labelPadding=6,
        )
        .configure_axisX(grid=False, tickSize=4)
        .configure_axisY(domain=False, ticks=False)
        .configure_legend(
            orient="top", labelColor=INK_2, titleColor=MUTED, labelFontSize=11, titleFontSize=10,
            symbolStrokeWidth=3, symbolType="stroke", columnPadding=16, labelLimit=180,
        )
        .configure_text(font=FONT)
    )


def mostrar(chart, altura=280, pad_dir=12):
    st.altair_chart(estilizar(chart, altura, pad_dir), use_container_width=True, theme=None)


def grafico_linhas(df, x, y, serie, titulo_y, dominio_y=None, cores=None, formato_y=".1f",
                   rotulos_diretos=False, formato_x="%d/%m %H:%M"):
    """Linhas com régua vertical e tooltip no ponto mais próximo."""
    dominio = list(dict.fromkeys(df[serie].tolist())) if cores is None else list(cores.keys())
    paleta = SERIES[: len(dominio)] if cores is None else list(cores.values())
    cor = alt.Color(f"{serie}:N", title=None, scale=alt.Scale(domain=dominio, range=paleta))
    escala_y = alt.Scale(domain=dominio_y) if dominio_y else alt.Scale(zero=True, nice=True)

    base = alt.Chart(df).encode(x=alt.X(f"{x}:T", title=None, axis=alt.Axis(format=formato_x, labelOverlap=True, tickCount=8)))
    hover = alt.selection_point(fields=[x], nearest=True, on="pointerover", empty=False, clear="pointerout")

    linhas = base.mark_line(strokeWidth=2, interpolate="monotone").encode(
        y=alt.Y(f"{y}:Q", title=titulo_y, scale=escala_y), color=cor)
    tooltip = [alt.Tooltip(f"{serie}:N", title="Série"),
               alt.Tooltip(f"{x}:T", title="Horário", format="%d/%m %H:%M"),
               alt.Tooltip(f"{y}:Q", title=titulo_y, format=formato_y)]
    # alvos invisíveis (maiores que a marca) que acionam a régua e o tooltip
    alvos = base.mark_point(size=260, opacity=0).encode(y=f"{y}:Q", tooltip=tooltip).add_params(hover)
    regua = base.mark_rule(color=INK_2, strokeWidth=1, strokeDash=[3, 3], opacity=0.55).transform_filter(hover)
    pontos = base.mark_point(size=70, filled=True, stroke=BG, strokeWidth=2, opacity=1).encode(
        y=f"{y}:Q", color=cor).transform_filter(hover)

    camadas = [linhas, regua, pontos, alvos]
    if rotulos_diretos:
        ultimo = (
            alt.Chart(df).transform_filter(f"isValid(datum['{y}'])")
            .transform_window(rank="rank()", sort=[alt.SortField(x, order="descending")], groupby=[serie])
            .transform_filter("datum.rank == 1")
        )
        camadas.append(ultimo.mark_text(align="left", dx=8, fontSize=11, fontWeight=500, color=INK_2).encode(
            x=f"{x}:T", y=f"{y}:Q", text=alt.Text(f"{serie}:N")))
    return alt.layer(*camadas)
