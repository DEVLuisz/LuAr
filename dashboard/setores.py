"""
Setores das unidades: subdivisão usada SÓ no painel (não altera o banco).

A escolha de cada máquina fica em `setores_maquinas.json` (nesta pasta, ou no caminho de
LUAR_SETORES_ARQUIVO), indexada por `maquina_id`. Assim a mesma escolha vale na Visão Geral
e no Hardware. Se a máquina mudar de unidade no banco, a escolha antiga é ignorada.
"""
import json
import os
import threading
import unicodedata
from datetime import datetime

# unidade do banco: setores que podem ser escolhidos (ordem = ordem do select)
SETORES = {
    "POSTO IPIRANGA": ["Posto Ipiranga", "Loja Ipiranga"],
    "POSTO CARRETÃO": ["Posto Carretão", "Loja Carretão", "Matriz"],
    "POSTO NORTE SUL": ["Posto Norte Sul", "Loja Norte Sul"],
    "POSTO COSTA BRAVA": ["Posto Costa Brava", "Loja Costa Brava"],
    "POSTO RAVANELLO": ["Posto Ravanello", "Loja Ravanello"],
    "POSTO DRAGÃO": ["Posto Dragão", "Loja Dragão"],
    "JLM": ["T.I", "RH"],
    "MOTOR OIL": ["Motor Oil", "Lubrificante"],
}

_LOCK = threading.Lock()


def _arquivo():
    return os.environ.get("LUAR_SETORES_ARQUIVO") or os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                                                  "setores_maquinas.json")


def _norm(txt):
    s = unicodedata.normalize("NFKD", str(txt or "")).encode("ascii", "ignore").decode()
    return " ".join(s.upper().split())


_SETORES_NORM = {_norm(u): lista for u, lista in SETORES.items()}


def opcoes(unidade):
    """Setores da unidade do banco (lista vazia se ela não tem setores)."""
    return list(_SETORES_NORM.get(_norm(unidade), []))


def carregar():
    """{maquina_id (str): {"setor", "unidade", ...}}. Arquivo ausente ou inválido = nenhum setor."""
    try:
        with open(_arquivo(), encoding="utf-8") as f:
            dados = json.load(f)
        maquinas = dados.get("maquinas", {}) if isinstance(dados, dict) else {}
        return {str(k): v for k, v in maquinas.items() if isinstance(v, dict)}
    except (OSError, ValueError):
        return {}


def setor_da_maquina(maquina_id, unidade, mapa=None):
    """Setor salvo, se ainda for válido para a unidade atual da máquina no banco."""
    reg = (carregar() if mapa is None else mapa).get(str(maquina_id))
    if not reg:
        return None
    setor = reg.get("setor")
    return setor if setor in opcoes(unidade) else None


def aplicar(df):
    """Acrescenta `unidade_banco` e `setor`; a coluna `unidade` passa a mostrar o setor (quando houver)."""
    df = df.copy()
    df["unidade_banco"] = df["unidade"]
    if "maquina_id" not in df.columns:
        df["setor"] = None
        return df
    mapa = carregar()
    df["setor"] = [setor_da_maquina(mid, uni, mapa) for mid, uni in zip(df["maquina_id"], df["unidade_banco"])]
    df["unidade"] = df["setor"].where(df["setor"].notna(), df["unidade_banco"])
    return df


def salvar(alteracoes, unidade_por_id, nome_por_id=None, usuario=None):
    """
    Grava as escolhas. alteracoes = {maquina_id: setor ou "" (= voltar para a unidade)}.
    Só aceita máquinas conhecidas (`unidade_por_id`) e setores da unidade delas.
    Devolve (gravadas, recusadas).
    """
    nome_por_id = nome_por_id or {}
    unidade_por_id = {str(k): v for k, v in unidade_por_id.items()}
    nome_por_id = {str(k): v for k, v in nome_por_id.items()}
    gravadas, recusadas = 0, 0
    with _LOCK:
        mapa = carregar()
        for mid, setor in (alteracoes or {}).items():
            mid = str(mid)
            unidade = unidade_por_id.get(mid)
            if unidade is None:
                recusadas += 1
                continue
            if not setor:
                if mapa.pop(mid, None) is not None:
                    gravadas += 1
                continue
            if setor not in opcoes(unidade):
                recusadas += 1
                continue
            mapa[mid] = {
                "setor": setor,
                "unidade": unidade,
                "maquina": nome_por_id.get(mid),
                "alterado_por": usuario,
                "alterado_em": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            }
            gravadas += 1
        if gravadas:
            caminho = _arquivo()
            tmp = caminho + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"versao": 1, "maquinas": mapa}, f, ensure_ascii=False, indent=2, sort_keys=True)
            os.replace(tmp, caminho)
    return gravadas, recusadas
