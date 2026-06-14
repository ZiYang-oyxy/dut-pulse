-- DUT Pulse 持久层 PG 版 schema (TimescaleDB 16+)。
-- 与 backend/schema.sql 字段语义等价,差异:
--   * AUTOINCREMENT  -> GENERATED ALWAYS AS IDENTITY
--   * INTEGER 时间戳 -> BIGINT (epoch 秒)
--   * REAL           -> DOUBLE PRECISION
--   * TEXT JSON      -> JSONB (tags, reasons_json, settings.value)
--   * BOOLEAN 替代 INTEGER 0/1 (reachable, enabled)
--   * samples 转 hypertable, 按 ts 每日分区 (86400 秒)
-- 整脚本幂等: 多次执行只补缺失对象, 不动已存在对象。

CREATE EXTENSION IF NOT EXISTS timescaledb;

-- ---------- hosts ----------
CREATE TABLE IF NOT EXISTS hosts (
  id          BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  hostname    TEXT NOT NULL,
  ssh_target  TEXT NOT NULL UNIQUE,
  jump_target TEXT,
  category    TEXT,
  group_name  TEXT,
  tags        JSONB,
  enabled     BOOLEAN NOT NULL DEFAULT TRUE,
  notes       TEXT,
  created_at  BIGINT NOT NULL,
  updated_at  BIGINT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_hosts_enabled ON hosts(enabled);
-- tags JSONB GIN 索引: 支持 tags @> '["prod"]' 这类毫秒级查询
-- (Phase 1 痛点 #14: SQLite 用 LIKE 模糊匹配的瓶颈在 PG 上一并解决)。
CREATE INDEX IF NOT EXISTS idx_hosts_tags_gin ON hosts USING GIN (tags);

-- ---------- samples (hypertable) ----------
-- 注意: hypertable 的主键必须包含分区键 (ts), 所以是 (id, ts) 复合主键。
CREATE TABLE IF NOT EXISTS samples (
  id            BIGINT GENERATED ALWAYS AS IDENTITY,
  host_id       BIGINT NOT NULL REFERENCES hosts(id) ON DELETE CASCADE,
  ts            BIGINT NOT NULL,
  reachable     BOOLEAN NOT NULL,
  load_5m       DOUBLE PRECISION,
  nproc         INTEGER,
  load_ratio    DOUBLE PRECISION,
  cpu_idle_pct  DOUBLE PRECISION,
  mem_used_pct  DOUBLE PRECISION,
  disk_root_pct INTEGER,
  active_users  INTEGER,
  min_idle_sec  INTEGER,
  top_user      TEXT,
  top_user_from TEXT,
  raw_excerpt   TEXT,
  state         TEXT NOT NULL
                CHECK (state IN ('BUSY','OCCUPIED','IDLE_R','FREE','UNREACH','AUTHFAIL')),
  error         TEXT,
  reasons_json  JSONB,
  PRIMARY KEY (id, ts)
);
ALTER TABLE samples ADD COLUMN IF NOT EXISTS cpu_idle_pct DOUBLE PRECISION;

-- 转 hypertable: 按 ts (epoch 秒) 每天一个 chunk (86400)。
-- if_not_exists => TRUE 保证幂等, migrate_data => TRUE 允许已有数据时也能转。
SELECT create_hypertable(
    'samples', by_range('ts', 86400::BIGINT),
    if_not_exists => TRUE, migrate_data => TRUE
);

CREATE INDEX IF NOT EXISTS idx_samples_host_ts ON samples (host_id, ts DESC);
CREATE INDEX IF NOT EXISTS idx_samples_ts      ON samples (ts);

-- 整数时间维度 hypertable 需要一个 integer_now() 函数,告诉 retention/CAGG
-- "当前的 ts 值是多少"。我们的 ts 是 epoch 秒,所以直接返回 extract(epoch from now())。
CREATE OR REPLACE FUNCTION samples_now() RETURNS BIGINT
LANGUAGE SQL STABLE AS $$ SELECT EXTRACT(EPOCH FROM NOW())::BIGINT $$;
SELECT set_integer_now_func('samples', 'samples_now', replace_if_exists => TRUE);

-- ---------- 保留 + 压缩策略 ----------
-- 保留: 90 天前的 chunk 整片 DROP (O(1) 释放磁盘, 替代手写 DELETE prune)。
-- 压缩: 7 天前的 chunk 列式压缩, 按 host_id 分段 -> 同主机时间序列连续存放。
-- segmentby='host_id' + orderby='ts DESC' 让单主机时间序列在压缩块内连续。
ALTER TABLE samples SET (
  timescaledb.compress,
  timescaledb.compress_segmentby = 'host_id',
  timescaledb.compress_orderby   = 'ts DESC'
);
-- 整数维 policy 要求 BIGINT 秒数 (drop_after / compress_after)。
SELECT add_compression_policy('samples', BIGINT '604800',  if_not_exists => TRUE); -- 7 天
SELECT add_retention_policy  ('samples', BIGINT '7776000', if_not_exists => TRUE); -- 90 天

-- ---------- state_changes ----------
CREATE TABLE IF NOT EXISTS state_changes (
  id         BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  host_id    BIGINT NOT NULL REFERENCES hosts(id) ON DELETE CASCADE,
  ts         BIGINT NOT NULL,
  from_state TEXT,
  to_state   TEXT NOT NULL,
  who        TEXT
);
CREATE INDEX IF NOT EXISTS idx_changes_host_ts ON state_changes(host_id, ts DESC);

-- ---------- sessions ----------
-- "user" 是 SQL 保留字, PG 里必须双引号引起来 (SQLite 宽松所以原表能直接用)。
CREATE TABLE IF NOT EXISTS sessions (
  id        BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  host_id   BIGINT NOT NULL REFERENCES hosts(id) ON DELETE CASCADE,
  "user"    TEXT NOT NULL,
  from_ip   TEXT,
  tty       TEXT,
  login_ts  BIGINT NOT NULL,
  logout_ts BIGINT,
  UNIQUE (host_id, "user", tty, login_ts)
);
CREATE INDEX IF NOT EXISTS idx_sessions_host_login ON sessions(host_id, login_ts DESC);

-- ---------- settings ----------
CREATE TABLE IF NOT EXISTS settings (
  key   TEXT PRIMARY KEY,
  value JSONB NOT NULL
);

-- ---------- boots ----------
CREATE TABLE IF NOT EXISTS boots (
  id      BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  host_id BIGINT NOT NULL REFERENCES hosts(id) ON DELETE CASCADE,
  boot_ts BIGINT NOT NULL,
  UNIQUE (host_id, boot_ts)
);
CREATE INDEX IF NOT EXISTS idx_boots_host_ts ON boots(host_id, boot_ts DESC);

-- ---------- host_latest (Phase 2 投影) ----------
CREATE TABLE IF NOT EXISTS host_latest (
  host_id       BIGINT PRIMARY KEY REFERENCES hosts(id) ON DELETE CASCADE,
  ts            BIGINT NOT NULL,
  state         TEXT   NOT NULL,
  reachable     BOOLEAN NOT NULL,
  load_5m       DOUBLE PRECISION,
  nproc         INTEGER,
  load_ratio    DOUBLE PRECISION,
  disk_root_pct INTEGER,
  mem_used_pct  DOUBLE PRECISION,
  active_users  INTEGER,
  min_idle_sec  INTEGER,
  top_user      TEXT,
  top_user_from TEXT
);
ALTER TABLE host_latest ADD COLUMN IF NOT EXISTS cpu_idle_pct DOUBLE PRECISION;

-- ---------- host_credentials ----------
CREATE TABLE IF NOT EXISTS host_credentials (
  host_id      BIGINT PRIMARY KEY REFERENCES hosts(id) ON DELETE CASCADE,
  auth_type    TEXT NOT NULL CHECK (auth_type IN ('password')),
  username     TEXT NOT NULL,
  secret_enc   TEXT NOT NULL,
  created_at   BIGINT NOT NULL,
  updated_at   BIGINT NOT NULL,
  last_used_at BIGINT,
  last_error   TEXT
);
