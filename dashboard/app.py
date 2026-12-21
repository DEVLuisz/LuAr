import os
import sys

import streamlit as st
from dotenv import load_dotenv

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
if ROOT_DIR not in sys.path:
    sys.path.append(ROOT_DIR)

import ui  # noqa: E402
from database.utils.autenticar import autenticar  # noqa: E402
from analise import exibir_analise, limpar_cache as _limpar_cache_analise  # noqa: E402
from hardware import exibir_dashboard_hardware  # noqa: E402
from visao_geral import exibir_visao_geral  # noqa: E402

load_dotenv()

st.set_page_config(page_title="LuAr · Monitoramento", page_icon="📡", layout="wide",
                   initial_sidebar_state="expanded")
ui.aplicar_tema()

MENU = {  # opção do menu: texto exibido
    "Visão Geral": "◉  Visão geral",
    "Monitoramento de Hardware": "▣  Hardware",
    "Análise": "◈  Análise",
}

if 'usuario' not in st.session_state:
    st.session_state.usuario = None


# ------------------------------------------------------------------ login
def tela_login():
    st.markdown(
        f"<div class='lu-login-head'><div class='lu-brand-mark'>{ui.LOGO_LUA}</div>"
        "<div class='lu-eyebrow'>Monitoramento de rede e hardware</div>"
        "<div class='lu-title'>LuAr</div>"
        "<div class='lu-subtitle'>Entre com seu usuário para acessar o painel</div></div>",
        unsafe_allow_html=True,
    )
    _, centro, _ = st.columns([1, 1.1, 1])
    with centro:
        slot = st.empty()  # esvaziado no login para não sobrar o formulário durante o rerun
        with slot.container(key="lu_card_login"):
            usuario = st.text_input("Usuário", placeholder="seu.usuario")
            senha = st.text_input("Senha", type="password", placeholder="••••••••")
            entrar = st.button("Entrar", use_container_width=True)
        if entrar:
            user = autenticar(usuario, senha)
            if user:
                st.session_state.usuario = user
                slot.empty()
                st.rerun()
            else:
                st.error("Usuário ou senha inválidos.")


if st.session_state.usuario is None:
    tela_login()
    st.stop()

usuario = st.session_state.usuario


# ------------------------------------------------------------------ menu lateral
with st.sidebar:
    st.markdown(
        f"<div class='lu-brand'><div class='lu-brand-mark'>{ui.LOGO_LUA}</div><div>"
        "<div class='lu-brand-name'>LuAr</div><div class='lu-brand-sub'>Monitoramento 2.2</div></div></div>",
        unsafe_allow_html=True,
    )
    st.markdown("<div class='lu-side-label'>Navegação</div>", unsafe_allow_html=True)
    menu = st.radio("Menu", list(MENU), format_func=MENU.get, label_visibility="collapsed",
                    key="menu_principal")

    st.markdown("<div class='lu-side-label'>Dados</div>", unsafe_allow_html=True)
    if st.button("↻  Atualizar agora", use_container_width=True):
        st.cache_data.clear()
        _limpar_cache_analise()
        st.rerun()

    nome = str(usuario.get('nome') or usuario.get('usuario') or "?")
    st.markdown("<div class='lu-side-label'>Sessão</div>", unsafe_allow_html=True)
    st.markdown(
        f"<div class='lu-user'><div class='lu-avatar'>{ui.esc(nome[:1].upper())}</div><div>"
        f"<div class='lu-user-name'>{ui.esc(nome)}</div>"
        f"<div class='lu-user-role'>{ui.esc(ui.nome_perfil(usuario.get('tipo')))}</div></div></div>",
        unsafe_allow_html=True,
    )
    if st.button("Sair", use_container_width=True):
        st.session_state.usuario = None
        st.rerun()


# ------------------------------------------------------------------ páginas
if menu == "Visão Geral":
    exibir_visao_geral()

elif menu == "Monitoramento de Hardware":
    exibir_dashboard_hardware()

elif menu == "Análise":
    exibir_analise()
