"""
Verificação SOMENTE LEITURA do banco contra database/schema.sql.

    python -m database.verificar_schema          (a partir da raiz do projeto)

Não altera nada: a sessão é aberta como read-only.
Mostra:
  - tabelas e colunas esperadas que estão faltando (ou sobrando)
  - índices recomendados que estão faltando
  - valores existentes em usuarios.tipo e se algum deles é reconhecido como admin
  - unidades cujo nome difere do esperado pelo agente/dashboard
  - máquinas duplicadas (mesmo nome e unidade)
"""
import os
import re
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
SCHEMA_PATH = os.path.join(ROOT, "database", "schema.sql")

UNIDADES_ESPERADAS = {
    1: "POSTO IPIRANGA", 2: "POSTO RAVANELLO", 3: "POSTO CARRETÃO", 4: "POSTO DRAGÃO",
    5: "POSTO COSTA BRAVA", 6: "POSTO NORTE SUL", 7: "TRR BOM JESUS",
    8: "TRR CERES - CORONEL VIVIDA", 9: "TRR CERES", 10: "JLM", 11: "MOTOR OIL",
}

INDICES_ESPERADOS = [
    "idx_testes_maquina_ts", "idx_hw_maquina_ts", "idx_mh_ts",
    "idx_testes_internet_timestamp", "idx_monitor_servico_ts",
]


def tabelas_esperadas(sql_texto):
    """Lê o schema.sql e devolve {tabela: set(colunas)} a partir dos CREATE TABLE."""
    esperadas = {}
    padrao = re.compile(r"CREATE TABLE IF NOT EXISTS (\w+)\s*\((.*?)\n\);", re.S | re.I)
    for nome, corpo in padrao.findall(sql_texto):
        colunas = set()
        for linha in corpo.splitlines():
            linha = linha.strip()
            if not linha or linha.startswith("--"):
                continue
            primeiro = linha.split()[0].lower()
            if primeiro in ("primary", "unique", "foreign", "constraint", "check"):
                continue
            colunas.add(primeiro.strip(","))
        esperadas[nome] = colunas
    return esperadas


def carregar_env():
    try:
        from dotenv import load_dotenv
        load_dotenv(os.path.join(ROOT, ".env"))
    except Exception:
        pass


def conectar_readonly():
    import psycopg2
    carregar_env()
    conn = psycopg2.connect(
        host=os.getenv("DB_HOST"),
        port=os.getenv("DB_PORT"),
        dbname=os.getenv("DB_NAME"),
        user=os.getenv("DB_USER"),
        password=os.getenv("DB_PASS"),
        connect_timeout=10,
    )
    conn.set_session(readonly=True, autocommit=True)
    return conn


def verificar(conn, esperadas, admin_tipos):
    relatorio = []
    cur = conn.cursor()

    cur.execute("SELECT table_name, column_name FROM information_schema.columns WHERE table_schema = 'public'")
    existentes = {}
    for tabela, coluna in cur.fetchall():
        existentes.setdefault(tabela, set()).add(coluna)

    for tabela, colunas in esperadas.items():
        if tabela not in existentes:
            relatorio.append(("FALTA TABELA", tabela, ""))
            continue
        faltam = colunas - existentes[tabela]
        for c in sorted(faltam):
            relatorio.append(("FALTA COLUNA", f"{tabela}.{c}", ""))

    cur.execute("SELECT indexname FROM pg_indexes WHERE schemaname = 'public'")
    indices = {r[0] for r in cur.fetchall()}
    for ind in INDICES_ESPERADOS:
        if ind not in indices:
            relatorio.append(("FALTA ÍNDICE", ind, "rode a seção de índices do schema.sql"))

    try:
        cur.execute("SELECT tipo, COUNT(*) FROM usuarios GROUP BY tipo ORDER BY 1")
        tipos = cur.fetchall()
        reconhecidos = {t for t, _ in tipos if str(t or "").strip().lower() in admin_tipos}
        for t, n in tipos:
            marca = "perfil com permissão de gerenciar serviços" if t in reconhecidos else "SEM permissão de gerenciar serviços"
            relatorio.append(("TIPO DE USUÁRIO", f"'{t}' ({n} usuário(s))", marca))
        if not reconhecidos:
            relatorio.append(("ATENÇÃO", "nenhum tipo corresponde a LUAR_ADMIN_TIPOS",
                              f"valores atuais: {sorted(admin_tipos)}. Ninguém conseguirá editar serviços."))
    except Exception as e:
        relatorio.append(("ERRO", "usuarios.tipo", str(e)))

    try:
        cur.execute("SELECT id, nome FROM unidades ORDER BY id")
        for uid, nome in cur.fetchall():
            esperado = UNIDADES_ESPERADAS.get(uid)
            if esperado is None:
                relatorio.append(("UNIDADE EXTRA", f"{uid} - {nome}", "não existe no agente"))
            elif esperado != nome:
                relatorio.append(("UNIDADE DIFERENTE", f"{uid}", f"banco '{nome}' / esperado '{esperado}'"))
        cur.execute("SELECT id FROM unidades")
        presentes = {r[0] for r in cur.fetchall()}
        for uid in sorted(set(UNIDADES_ESPERADAS) - presentes):
            relatorio.append(("UNIDADE FALTA", f"{uid} - {UNIDADES_ESPERADAS[uid]}", ""))
    except Exception as e:
        relatorio.append(("ERRO", "unidades", str(e)))

    try:
        cur.execute("""SELECT nome, unidade_id, COUNT(*) FROM maquinas
                       GROUP BY nome, unidade_id HAVING COUNT(*) > 1 ORDER BY 3 DESC LIMIT 50""")
        for nome, uid, n in cur.fetchall():
            relatorio.append(("MÁQUINA DUPLICADA", f"{nome} (unidade {uid})", f"{n} registros"))
    except Exception as e:
        relatorio.append(("ERRO", "maquinas", str(e)))

    cur.close()
    return relatorio


def main():
    from database.perfis import admin_tipos

    with open(SCHEMA_PATH, encoding="utf-8") as f:
        esperadas = tabelas_esperadas(f.read())

    conn = conectar_readonly()  # carrega o .env antes de ler LUAR_ADMIN_TIPOS
    try:
        relatorio = verificar(conn, esperadas, admin_tipos())
    finally:
        conn.close()

    if not relatorio:
        print("OK: banco compatível com database/schema.sql.")
        return 0
    for categoria, item, detalhe in relatorio:
        print(f"[{categoria}] {item}" + (f"  - {detalhe}" if detalhe else ""))
    criticos = [r for r in relatorio if r[0] in ("FALTA TABELA", "FALTA COLUNA", "ERRO", "ATENÇÃO")]
    return 1 if criticos else 0


if __name__ == "__main__":
    sys.exit(main())
