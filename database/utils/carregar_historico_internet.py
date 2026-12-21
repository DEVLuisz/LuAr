import pandas as pd
from database.connection import get_connection

# Série temporal das medições de internet das máquinas escolhidas, agregada por intervalo.
# Somente leitura. Usa o índice idx_testes_maquina_ts (maquina_id, timestamp DESC).
# Medianas (e não médias) porque o ping antigo tem valores absurdos (até ~60 000 ms).
QUERY = """
    SELECT
        date_bin(%s::interval, t.timestamp, TIMESTAMP '2000-01-01') AS intervalo,
        COUNT(*) AS medicoes,
        COUNT(t.download_speed) AS com_download,
        percentile_cont(0.5) WITHIN GROUP (ORDER BY t.download_speed) AS download_mediano,
        percentile_cont(0.5) WITHIN GROUP (ORDER BY t.upload_speed) AS upload_mediano,
        percentile_cont(0.5) WITHIN GROUP (ORDER BY t.ping) AS ping_mediano
    FROM testes_internet t
    WHERE t.maquina_id = ANY(%s)
      AND t.timestamp >= localtimestamp - make_interval(hours => %s)
    GROUP BY 1
    ORDER BY 1
"""


def carregar_historico_internet(maquina_ids, intervalo: str, horas: int) -> pd.DataFrame:
    if not maquina_ids:
        return pd.DataFrame()
    conn = get_connection()
    try:
        df = pd.read_sql_query(QUERY, conn, params=(intervalo, [int(i) for i in maquina_ids], int(horas)))
    finally:
        try:
            conn.close()
        except Exception:
            pass
    if not df.empty:
        df["intervalo"] = pd.to_datetime(df["intervalo"], errors="coerce")
        df["falha_pct"] = (1 - df["com_download"] / df["medicoes"].where(df["medicoes"] > 0)) * 100
    return df
