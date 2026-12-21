"""
Controle de perfil do dashboard: só o perfil "admin" (TI) edita os setores das máquinas.
Qualquer outro perfil (ex.: "gerente" = Marcelo) é só visualização, independente de LUAR_ADMIN_TIPOS.
A regra fica aqui (pasta dashboard/) para valer logo após salvar: o Streamlit recarrega os módulos
desta pasta, mas não os de database/ (que só mudam ao reiniciar o painel).
"""
import streamlit as st


def usuario_pode_gerenciar() -> bool:
    usuario = st.session_state.get("usuario") or {}
    return str(usuario.get("tipo") or "").strip().lower() == "admin"
