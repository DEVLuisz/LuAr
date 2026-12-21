"""
Tabela de máquinas com a coluna "Unidade" editável (setor), usada na Visão Geral e no Hardware.

O HTML das células é o mesmo de `ui.tabela`; o componente (componentes/tabela_setor/index.html)
desenha a tabela num iframe e, para administradores, troca a célula de unidade por um select que
aparece ao passar o mouse. "Salvar alterações" devolve as escolhas, gravadas por `setores.salvar`.
"""
import os

import pandas as pd
import streamlit as st
import streamlit.components.v1 as components

import setores
import ui
from permissoes import usuario_pode_gerenciar

_componente = components.declare_component(
    "lu_tabela_setor", path=os.path.join(os.path.dirname(os.path.abspath(__file__)), "componentes", "tabela_setor"))


def _registros(df):
    regs = []
    for _, r in df.iterrows():
        setor = r.get("setor")
        regs.append({
            "id": str(int(r["maquina_id"])),
            "unidade_banco": str(r.get("unidade_banco", r["unidade"])),
            "setor": None if setor is None or pd.isna(setor) else str(setor),
            "opcoes": setores.opcoes(r.get("unidade_banco", r["unidade"])),
        })
    return regs


def processar_retorno(valor, df, chave_nonce, pode_editar, usuario=None):
    """Grava o que o componente devolveu (uma vez por clique). Devolve (gravadas, recusadas) ou None."""
    if not isinstance(valor, dict) or not valor.get("nonce"):
        return None
    if st.session_state.get(chave_nonce) == valor["nonce"]:
        return None
    st.session_state[chave_nonce] = valor["nonce"]
    if not pode_editar:
        return (0, len(valor.get("alteracoes") or {}))
    unidade_por_id = {str(int(m)): u for m, u in zip(df["maquina_id"], df["unidade_banco"])}
    nome_por_id = {str(int(m)): str(n) for m, n in zip(df["maquina_id"], df["maquina"])}
    return setores.salvar(valor.get("alteracoes") or {}, unidade_por_id, nome_por_id, usuario)


def tabela(colunas, linhas, df, key):
    """Mostra a tabela. `df` (já com setores.aplicar) deve estar na mesma ordem de `linhas`."""
    if "unidade_banco" not in df.columns or "Unidade" not in colunas:
        ui.tabela(colunas, linhas)
        return
    pode_editar = usuario_pode_gerenciar()
    valor = _componente(
        colunas=list(colunas), linhas=linhas, col_unidade=colunas.index("Unidade"),
        registros=_registros(df), pode_editar=pode_editar, css=ui.css_tabela(),
        key=key, default=None,
    )
    usuario = (st.session_state.get("usuario") or {}).get("usuario")
    res = processar_retorno(valor, df, f"{key}__nonce", pode_editar, usuario)
    if res is None:
        return
    gravadas, recusadas = res
    if recusadas and not gravadas:
        st.error("Não foi possível salvar: setor inválido ou sem permissão.")
        return
    st.session_state["lu_setor_aviso"] = (f"{gravadas} máquina(s) atualizada(s)."
                                          + (f" {recusadas} ignorada(s)." if recusadas else ""))
    st.rerun()


def aviso_salvo():
    """Mostra (uma vez) a confirmação do último salvamento."""
    msg = st.session_state.pop("lu_setor_aviso", None)
    if msg:
        st.toast(f"Setores salvos. {msg}", icon="✅")
