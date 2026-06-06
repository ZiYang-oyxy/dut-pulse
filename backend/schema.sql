-- v1 initial schema
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS hosts (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  hostname    TEXT NOT NULL,
  ssh_target  TEXT NOT NULL UNIQUE,
  jump_target TEXT,
  category    TEXT,
  group_name  TEXT,
  tags        TEXT,                          -- JSON array
  enabled     INTEGER NOT NULL DEFAULT 1,
  notes       TEXT,
  created_at  INTEGER NOT NULL,
  updated_at  INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_hosts_enabled ON hosts(enabled);

CREATE TABLE IF NOT EXISTS samples (
  id            INTEGER PRIMARY KEY AUTOINCREMENT,
  host_id       INTEGER NOT NULL REFERENCES hosts(id) ON DELETE CASCADE,
  ts            INTEGER NOT NULL,
  reachable     INTEGER NOT NULL,
  load_5m       REAL,
  nproc         INTEGER,
  load_ratio    REAL,
  cpu_idle_pct  REAL,
  mem_used_pct  REAL,
  disk_root_pct INTEGER,
  active_users  INTEGER,
  min_idle_sec  INTEGER,
  top_user      TEXT,
  top_user_from TEXT,
  raw_excerpt   TEXT,
  state         TEXT NOT NULL CHECK(state IN ('BUSY','OCCUPIED','IDLE_R','FREE','UNREACH')),
  error         TEXT,
  reasons_json  TEXT                            -- JSON array of decision reason strings
);
CREATE INDEX IF NOT EXISTS idx_samples_host_ts ON samples(host_id, ts DESC);
CREATE INDEX IF NOT EXISTS idx_samples_ts ON samples(ts);

CREATE TABLE IF NOT EXISTS state_changes (
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  host_id    INTEGER NOT NULL REFERENCES hosts(id) ON DELETE CASCADE,
  ts         INTEGER NOT NULL,
  from_state TEXT,
  to_state   TEXT NOT NULL,
  who        TEXT
);
CREATE INDEX IF NOT EXISTS idx_changes_host_ts ON state_changes(host_id, ts DESC);

CREATE TABLE IF NOT EXISTS sessions (
  id        INTEGER PRIMARY KEY AUTOINCREMENT,
  host_id   INTEGER NOT NULL REFERENCES hosts(id) ON DELETE CASCADE,
  user      TEXT NOT NULL,
  from_ip   TEXT,
  tty       TEXT,
  login_ts  INTEGER NOT NULL,
  logout_ts INTEGER,
  UNIQUE(host_id, user, tty, login_ts)
);
CREATE INDEX IF NOT EXISTS idx_sessions_host_login ON sessions(host_id, login_ts DESC);

CREATE TABLE IF NOT EXISTS settings (
  key   TEXT PRIMARY KEY,
  value TEXT NOT NULL                        -- JSON
);

CREATE TABLE IF NOT EXISTS boots (
  id       INTEGER PRIMARY KEY AUTOINCREMENT,
  host_id  INTEGER NOT NULL REFERENCES hosts(id) ON DELETE CASCADE,
  boot_ts  INTEGER NOT NULL,
  UNIQUE(host_id, boot_ts)
);
CREATE INDEX IF NOT EXISTS idx_boots_host_ts ON boots(host_id, boot_ts DESC);

-- v6: per-host latest-sample projection (read-path: skip ROW_NUMBER over samples).
CREATE TABLE IF NOT EXISTS host_latest (
  host_id       INTEGER PRIMARY KEY REFERENCES hosts(id) ON DELETE CASCADE,
  ts            INTEGER NOT NULL,
  state         TEXT NOT NULL,
  reachable     INTEGER NOT NULL,
  load_5m       REAL,
  nproc         INTEGER,
  load_ratio    REAL,
  disk_root_pct INTEGER,
  mem_used_pct  REAL,
  active_users  INTEGER,
  min_idle_sec  INTEGER,
  top_user      TEXT,
  top_user_from TEXT
);

-- v7: materialized heatmap buckets — completed buckets only (their dominant
-- state is settled and won't change). Trailing/incomplete bucket is queried
-- live from samples by compute_heatmap.
CREATE TABLE IF NOT EXISTS heatmap_buckets (
  host_id      INTEGER NOT NULL REFERENCES hosts(id) ON DELETE CASCADE,
  window_kind  TEXT NOT NULL,
  bucket_start INTEGER NOT NULL,
  state        TEXT NOT NULL,
  PRIMARY KEY (host_id, window_kind, bucket_start)
);
CREATE INDEX IF NOT EXISTS idx_heatmap_buckets_window
  ON heatmap_buckets(window_kind, bucket_start);
