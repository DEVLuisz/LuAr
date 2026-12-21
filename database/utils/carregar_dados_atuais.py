import pandas as pd
from database.connection import get_connection

# Última medição de cada máquina (por id: máquinas com o mesmo nome em unidades diferentes
# aparecem separadas) e o último download válido dos últimos 7 dias, para o painel mostrar
# o valor anterior quando a medição mais recente falhou.
# Usa o índice idx_testes_maquina_ts (maquina_id, timestamp DESC): não varre a tabela inteira.
QUERY = """
    SELECT
        m.id AS maquina_id,
        m.nome AS maquina,
        COALESCE(u.nome, 'Sem Unidade') AS unidade,
        ti.download_speed,
        ti.upload_speed,
        ti.ping,
        ti.ip,
        ti.timestamp,
        COALESCE(ti.tipo_conexao, 'unknown') AS tipo_conexao,
        dv.download_speed AS ultimo_download_valido,
        dv.timestamp AS ultimo_download_ts
    FROM maquinas m
    JOIN LATERAL (
        SELECT t.* FROM testes_internet t
        WHERE t.maquina_id = m.id
        ORDER BY t.timestamp DESC
        LIMIT 1
    ) ti ON TRUE
    LEFT JOIN LATERAL (
        SELECT t.download_speed, t.timestamp FROM testes_internet t
        WHERE t.maquina_id = m.id
          AND t.download_speed IS NOT NULL
          AND t.timestamp >= localtimestamp - interval '7 days'
        ORDER BY t.timestamp DESC
        LIMIT 1
    ) dv ON TRUE
    LEFT JOIN unidades u ON m.unidade_id = u.id
    ORDER BY m.nome, m.id
"""


def carregar_dados_atuais():
    conn = get_connection()
    try:
        df = pd.read_sql_query(QUERY, conn)
    finally:
        conn.close()

    for col in ("timestamp", "ultimo_download_ts"):
        if col in df.columns:
            df[col] = pd.to_datetime(df[col], errors="coerce")

    if "tipo_conexao" not in df.columns:
        df["tipo_conexao"] = "unknown"
    for col in ("ultimo_download_valido", "ultimo_download_ts"):
        if col not in df.columns:
            df[col] = None

    return df
