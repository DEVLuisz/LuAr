-- ============================================================================
-- LuAr 2.0 - estrutura do banco (espelha o banco de produção, PostgreSQL 17)
--
-- Gerado a partir da inspeção do banco real (somente leitura) e revisado.
-- Todos os comandos usam IF NOT EXISTS: rodar de novo não altera nada existente.
--
-- Convenção de horário: colunas `timestamp` são horário de Brasília SEM fuso.
-- ============================================================================

CREATE TABLE IF NOT EXISTS unidades (
    id    INTEGER PRIMARY KEY,
    nome  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS maquinas (
    id          SERIAL PRIMARY KEY,
    nome        TEXT NOT NULL,
    unidade_id  INTEGER NOT NULL REFERENCES unidades(id)
);

CREATE TABLE IF NOT EXISTS testes_internet (
    id              SERIAL PRIMARY KEY,
    maquina_id      INTEGER NOT NULL REFERENCES maquinas(id),
    download_speed  REAL,                      -- Mbps
    upload_speed    REAL,                      -- Mbps
    ping            REAL,                      -- ms
    timestamp       TIMESTAMP,
    tipo_conexao    TEXT,
    ip              INET
);

CREATE TABLE IF NOT EXISTS monitoramento_hardware (
    id                  SERIAL PRIMARY KEY,
    maquina_id          INTEGER REFERENCES maquinas(id),
    uso_cpu             NUMERIC,
    uso_ram             NUMERIC,
    uso_disco           NUMERIC,
    ram_total           NUMERIC,
    disco_total         NUMERIC,
    sistema_operacional TEXT,
    timestamp           TIMESTAMP,
    modelo_cpu          TEXT,
    ram_info            TEXT,                  -- JSON
    disco_info          TEXT,                  -- JSON
    gpu_info            TEXT,                  -- JSON
    tipo_dispositivo    TEXT,
    uso_disco_io        NUMERIC
);

CREATE TABLE IF NOT EXISTS servicos (
    id          SERIAL PRIMARY KEY,
    nome        TEXT NOT NULL,
    protocolo   TEXT NOT NULL CHECK (protocolo = ANY (ARRAY['ping','icmp','http','https','tcp','tls','postgres'])),
    host        TEXT NOT NULL,
    porta       INTEGER,
    unidade_id  INTEGER NOT NULL REFERENCES unidades(id)
);

CREATE TABLE IF NOT EXISTS monitor_servicos (
    id           SERIAL PRIMARY KEY,
    servico_id   INTEGER NOT NULL REFERENCES servicos(id),
    timestamp    TIMESTAMP NOT NULL,
    status       BOOLEAN NOT NULL,
    latencia_ms  NUMERIC,
    mensagem     TEXT
);

CREATE TABLE IF NOT EXISTS usuarios (
    id          SERIAL PRIMARY KEY,
    usuario     TEXT NOT NULL UNIQUE,
    senha       TEXT NOT NULL,                 -- hash bcrypt ($2b$...)
    nome        TEXT NOT NULL,
    tipo        TEXT NOT NULL CHECK (tipo = ANY (ARRAY['admin','gerente'])),
    unidade_id  INTEGER REFERENCES unidades(id)
);

-- Estado de manutenção (tabela sem uso pela aplicação deste repositório; origem a confirmar).
CREATE TABLE IF NOT EXISTS maintenance_state (
    key       TEXT PRIMARY KEY,
    last_run  TIMESTAMPTZ NOT NULL
);

-- ---------------------------------------------------------------------------
-- Índices. Os dois primeiros são os de consulta "último registro por máquina" (DISTINCT ON).
-- Índices criados e removidos com CONCURRENTLY, em produção, em 2026-11-10.
-- ---------------------------------------------------------------------------
CREATE INDEX IF NOT EXISTS idx_testes_maquina_ts   ON testes_internet (maquina_id, "timestamp" DESC);
CREATE INDEX IF NOT EXISTS idx_hw_maquina_ts       ON monitoramento_hardware (maquina_id, "timestamp" DESC);
CREATE INDEX IF NOT EXISTS idx_mh_ts               ON monitoramento_hardware ("timestamp");
CREATE INDEX IF NOT EXISTS idx_testes_internet_timestamp ON testes_internet ("timestamp");
CREATE INDEX IF NOT EXISTS idx_monitor_servico_ts  ON monitor_servicos (servico_id, "timestamp" DESC);

-- ---------------------------------------------------------------------------
-- Unidades usadas pelo agente (UNIDADES_MAP) e pelo dashboard.
-- Os nomes têm que ser idênticos nos dois lugares.
-- ---------------------------------------------------------------------------
INSERT INTO unidades (id, nome) VALUES
    (1,  'POSTO IPIRANGA'),
    (2,  'POSTO RAVANELLO'),
    (3,  'POSTO CARRETÃO'),
    (4,  'POSTO DRAGÃO'),
    (5,  'POSTO COSTA BRAVA'),
    (6,  'POSTO NORTE SUL'),
    (7,  'TRR BOM JESUS'),
    (8,  'TRR CERES - CORONEL VIVIDA'),
    (9,  'TRR CERES'),
    (10, 'JLM'),
    (11, 'MOTOR OIL')
ON CONFLICT (id) DO NOTHING;

-- ---------------------------------------------------------------------------
-- PENDENTE (não executar sem decisão)
-- ---------------------------------------------------------------------------
-- * maquinas: 5 nomes aparecem em mais de uma unidade (ex.: PAULO-CEZAR-DESKTOP em 3).
--   Um UNIQUE(nome) só é possível depois de decidir qual registro manter e reapontar
--   testes_internet e monitoramento_hardware.
-- * Retenção: monitoramento_hardware cresce ~170 MB/dia. Não há política de limpeza.
