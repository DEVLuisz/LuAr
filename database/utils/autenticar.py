import bcrypt
import streamlit as st
from psycopg2.extras import RealDictCursor

from database.connection import get_connection


def autenticar(usuario, senha):
    """Retorna o registro do usuário se a senha (bcrypt) conferir; senão None."""
    if not usuario or not senha:
        return None
    try:
        conn = get_connection()
    except Exception as e:
        st.error(f"Erro ao conectar no banco: {e}")
        return None
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("SELECT * FROM usuarios WHERE usuario = %s", (usuario,))
            usuario_db = cur.fetchone()
    except Exception as e:
        st.error(f"Erro ao consultar usuários: {e}")
        return None
    finally:
        conn.close()

    if not usuario_db or not usuario_db.get("senha"):
        return None
    try:
        if bcrypt.checkpw(senha.encode("utf-8"), usuario_db["senha"].encode("utf-8")):
            return usuario_db
    except ValueError:
        # Senha gravada fora do formato bcrypt: nega o acesso em vez de quebrar a tela.
        return None
    return None
