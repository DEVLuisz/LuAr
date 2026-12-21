"""
Arquivamento semanal (19/11/2026): salva em Parquet e apaga do banco os dados mais antigos que N dias.

Tabelas: monitoramento_hardware, testes_internet (monitor_servicos saiu em 19/11/2026). Ver database/historico.py (formato dos arquivos).

Uso (a partir da raiz do projeto, no servidor):

    .venv\\Scripts\\python.exe -m database.arquivar_dados
        -> SIMULAÇÃO: mostra por tabela os dias e as linhas que seriam arquivados. Não grava nem apaga nada.

    .venv\\Scripts\\python.exe -m database.arquivar_dados --apply
        -> arquiva e apaga. É o que a tarefa agendada semanal roda (database\\arquivar_dados.bat).

    .venv\Scripts\python.exe -m database.arquivar_dados --resumir
        -> não apaga nada: só calcula o cache da tela Análise (tarefa diária database\resumir_painel.bat).

Opções: --dias 7 (quantos dias ficam no banco; padrão 7), --max-dias N (no máximo N dias por tabela nesta
execução; útil na 1ª vez, com muito histórico acumulado), --tabela NOME (só uma tabela).

Segurança, para cada tabela e cada dia (um dia inteiro por transação):
  1. transação REPEATABLE READ: a exportação e o DELETE enxergam exatamente as mesmas linhas;
  2. exporta todas as linhas do dia (bruto) e o resumo; confere no arquivo gravado o número de linhas;
  3. DELETE do mesmo dia; se o número de linhas apagadas for diferente do exportado -> ROLLBACK e para;
  4. COMMIT. Se algo falhar antes do COMMIT, nada é apagado (o arquivo da parte pode ficar; na próxima
     execução o dia é exportado de novo como outra parte e quem lê descarta repetidos de internet por id).
Não roda VACUUM FULL: o espaço é reaproveitado pelo autovacuum.
Log: <pasta do arquivo>/arquivamento.log
"""
import argparse
import logging
import os
import shutil
import sys
from datetime import datetime, timedelta

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import pyarrow as pa  # noqa: E402
import pyarrow.parquet as pq  # noqa: E402

from database import historico as H  # noqa: E402

LOTE = 50_000
_TIPOS_PA = {"int64": pa.int64(), "float64": pa.float64(), "string": pa.string(), "bool": pa.bool_(),
             "timestamp": pa.timestamp("us")}

log = logging.getLogger("arquivar_dados")


def schema_bruto(tabela):
    return pa.schema([(c, _TIPOS_PA[t]) for c, t in H.COLUNAS_BRUTO[tabela]])


def configurar_log():
    os.makedirs(H.pasta_arquivo(), exist_ok=True)
    fmt = logging.Formatter("[%(asctime)s] %(levelname)s: %(message)s", "%Y-%m-%d %H:%M:%S")
    log.setLevel(logging.INFO)
    for h in (logging.StreamHandler(sys.stdout),
              logging.FileHandler(os.path.join(H.pasta_arquivo(), "arquivamento.log"), encoding="utf-8")):
        h.setFormatter(fmt)
        log.addHandler(h)


def colunas_extras(conn, tabela):
    """Colunas do banco que o arquivamento não conhece (seriam perdidas). Deve ser vazio."""
    df = H.consultar(conn, "SELECT column_name FROM information_schema.columns "
                           "WHERE table_schema = 'public' AND table_name = %s", (tabela,))
    conhecidas = {c for c, _ in H.COLUNAS_BRUTO[tabela]}
    return sorted(set(df["column_name"]) - conhecidas)


def dias_pendentes(conn, tabela, corte):
    """Dias com linhas anteriores ao corte (usa o índice de timestamp)."""
    with conn.cursor() as cur:
        cur.execute(f'SELECT MIN("timestamp") FROM {tabela} WHERE "timestamp" < %s', (corte,))
        minimo = cur.fetchone()[0]
    if minimo is None:
        return []
    return H.dias_do_periodo(datetime.combine(minimo.date(), datetime.min.time()), corte)


def contar(conn, tabela, inicio, fim):
    with conn.cursor() as cur:
        cur.execute(f'SELECT COUNT(*) FROM {tabela} WHERE "timestamp" >= %s AND "timestamp" < %s', (inicio, fim))
        return cur.fetchone()[0]


def exportar_bruto(conn, tabela, inicio, fim, caminho):
    """Grava as linhas do dia em lotes (sem carregar o dia inteiro na memória). Devolve o nº de linhas."""
    schema = schema_bruto(tabela)
    nomes = [c for c, _ in H.COLUNAS_BRUTO[tabela]]
    tmp = caminho + ".tmp"
    total = 0
    writer = pq.ParquetWriter(tmp, schema, compression="zstd")
    try:
        with conn.cursor(name=f"arq_{tabela}") as cur:
            cur.itersize = LOTE
            cur.execute(H.sql_bruto(tabela), (inicio, fim))
            while True:
                linhas = cur.fetchmany(LOTE)
                if not linhas:
                    break
                colunas = list(zip(*linhas))
                arrays = [pa.array(list(col), type=schema.field(nome).type) for nome, col in zip(nomes, colunas)]
                writer.write_table(pa.Table.from_arrays(arrays, schema=schema))
                total += len(linhas)
    finally:
        writer.close()
    if total == 0:
        os.remove(tmp)
        return 0
    if pq.ParquetFile(tmp).metadata.num_rows != total:
        os.remove(tmp)
        raise RuntimeError(f"{tabela}: arquivo bruto com nº de linhas diferente do exportado")
    os.replace(tmp, caminho)
    return total


def arquivar_dia(conn, tabela, dia):
    """Uma transação: exporta bruto + resumo, apaga e confere. Devolve o nº de linhas arquivadas."""
    inicio, fim = H.limites_dia(dia)
    rotulo = datetime.now().strftime("%Y%m%d%H%M%S%f")
    try:
        n = exportar_bruto(conn, tabela, inicio, fim, H.caminho_nova_parte("bruto", tabela, dia, rotulo))
        if n == 0:
            conn.rollback()
            return 0
        resumo = H.resumo_do_banco(conn, tabela, inicio, fim)
        H.gravar_parquet(resumo, H.caminho_nova_parte("resumo", tabela, dia, rotulo))
        with conn.cursor() as cur:
            cur.execute(f'DELETE FROM {tabela} WHERE "timestamp" >= %s AND "timestamp" < %s', (inicio, fim))
            apagadas = cur.rowcount
        if apagadas != n:
            conn.rollback()
            raise RuntimeError(f"{tabela} {dia}: exportadas {n} linhas, DELETE apagaria {apagadas}. ROLLBACK.")
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    # cache do painel para esse dia não é mais necessário (o resumo arquivado tem prioridade)
    try:
        os.remove(H.caminho_cache(tabela, dia))
    except OSError:
        pass
    shutil.rmtree(os.path.dirname(H.caminho_cache_hora(tabela, dia, 0)), ignore_errors=True)
    return n


def limpar_cache_horas(hoje):
    """Apaga os caches por hora de dias que já fecharam (o dia inteiro passa a ter um cache só)."""
    for tabela in H.TABELAS:
        base = os.path.join(H.pasta_arquivo(), "cache", tabela)
        if not os.path.isdir(base):
            continue
        for nome in os.listdir(base):
            caminho = os.path.join(base, nome)
            if os.path.isdir(caminho) and nome < hoje.strftime("%Y-%m-%d"):
                shutil.rmtree(caminho, ignore_errors=True)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Arquiva em Parquet e apaga do banco os dados antigos do LuAr.")
    ap.add_argument("--apply", action="store_true", help="grava os arquivos e apaga do banco (sem isso: simulação)")
    ap.add_argument("--dias", type=int, default=7, help="dias que ficam no banco (padrão 7)")
    ap.add_argument("--max-dias", type=int, default=0, help="no máximo N dias por tabela nesta execução (0 = todos)")
    ap.add_argument("--tabela", choices=H.TABELAS, help="só esta tabela")
    ap.add_argument("--resumir", action="store_true",
                    help="não arquiva nada: só prepara o cache do painel (dias completos ainda no banco). "
                         "Tarefa diária, para a tela Análise abrir rápido.")
    args = ap.parse_args(argv)
    if args.dias < 2:
        ap.error("--dias precisa ser pelo menos 2 (o painel usa as últimas 24 h e 7 dias do banco)")

    configurar_log()
    import psycopg2.extensions as ext
    from database.connection import get_connection

    hoje = datetime.now().date()
    if args.resumir:
        log.info("Preparando o cache do painel (pasta %s).", H.pasta_arquivo())
        try:
            limpar_cache_horas(hoje)
            H.preparar_cache(get_connection, dias=args.dias + 1, log=log.info)
        except Exception:
            log.exception("Falha ao preparar o cache.")
            return 1
        log.info("Cache pronto.")
        return 0
    corte = datetime.combine(hoje - timedelta(days=args.dias), datetime.min.time())
    modo = "APLICAR" if args.apply else "SIMULAÇÃO"
    log.info("Início (%s). Fica no banco a partir de %s. Pasta: %s", modo, corte, H.pasta_arquivo())

    conn = get_connection()
    conn.set_session(isolation_level=ext.ISOLATION_LEVEL_REPEATABLE_READ)
    erro = False
    try:
        if args.apply:
            # ANTES de apagar: o inventário (última leitura de hardware) de máquina parada só existe no bruto antigo
            for nome in ("maquinas", "inventario"):
                log.info("Cadastro %s salvo (%d registros).", nome, H.atualizar_dimensao(conn, nome))
                conn.rollback()
        tabelas = [args.tabela] if args.tabela else H.TABELAS
        for tabela in tabelas:
            extras = colunas_extras(conn, tabela)
            conn.rollback()
            if extras:
                log.error("%s: colunas desconhecidas no banco %s. Nada foi arquivado desta tabela "
                          "(atualize COLUNAS_BRUTO em database/historico.py).", tabela, extras)
                erro = True
                continue
            dias = dias_pendentes(conn, tabela, corte)
            conn.rollback()
            if args.max_dias:
                dias = dias[: args.max_dias]
            if not dias:
                log.info("%s: nada anterior a %s.", tabela, corte.date())
                continue
            total = 0
            for dia in dias:
                if args.apply:
                    t0 = datetime.now()
                    n = arquivar_dia(conn, tabela, dia)
                    log.info("%s %s: %d linhas arquivadas e apagadas (%.0f s).", tabela, dia, n,
                             (datetime.now() - t0).total_seconds())
                else:
                    n = contar(conn, tabela, *H.limites_dia(dia))
                    conn.rollback()
                    log.info("%s %s: %d linhas seriam arquivadas.", tabela, dia, n)
                total += n
            log.info("%s: total %d linhas em %d dias.", tabela, total, len(dias))

    except Exception:
        log.exception("Falha no arquivamento. O dia em andamento NÃO foi apagado do banco.")
        erro = True
    finally:
        conn.close()
    log.info("Fim (%s)%s.", modo, " com erro" if erro else "")
    return 1 if erro else 0


if __name__ == "__main__":
    sys.exit(main())
