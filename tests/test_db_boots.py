from backend.db import (
    CURRENT_SCHEMA_VERSION,
    PruneResult,
    add_host,
    init_db,
    prune_old_data,
    upsert_boot,
)
from backend.models import HostIn

HOST = HostIn(hostname="h1", ssh_target="root@1.1.1.1", category="x", group_name="y", tags=[])


def test_v5_creates_boots_table():
    conn = init_db(":memory:")
    cur = conn.execute("PRAGMA user_version")
    assert int(cur.fetchone()[0]) >= 5
    assert CURRENT_SCHEMA_VERSION >= 5
    rows = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name='boots'"
    ).fetchall()
    assert rows, "boots table missing"


def test_upsert_boot_idempotent():
    conn = init_db(":memory:")
    h = add_host(conn, HOST)
    upsert_boot(conn, h.id, 1717000000)
    upsert_boot(conn, h.id, 1717000000)  # 重复
    upsert_boot(conn, h.id, 1717100000)  # 不同 ts
    n = conn.execute("SELECT COUNT(*) FROM boots WHERE host_id=?", (h.id,)).fetchone()[0]
    assert n == 2


def test_prune_old_data_deletes_old_boots():
    conn = init_db(":memory:")
    h = add_host(conn, HOST)
    now = 2_000_000_000
    upsert_boot(conn, h.id, now - 86400 * 400)  # > 365d 前
    upsert_boot(conn, h.id, now - 86400 * 10)   # 近期
    res: PruneResult = prune_old_data(
        conn,
        retention_days=90,
        raw_excerpt_keep_hours=48,
        sessions_keep_days=365,
        now=now,
    )
    assert res.deleted_boots == 1
    remaining = conn.execute("SELECT COUNT(*) FROM boots").fetchone()[0]
    assert remaining == 1


def test_v4_to_v5_migration():
    """模拟旧库(user_version=4 + 无 boots 表)→ _migrate 后应建表并升级。"""
    from backend.db import _migrate, connect
    conn = connect(":memory:")
    # 手工建到 v4 的核心表(只需要 hosts;sessions/samples 不影响 v5 migration)
    conn.executescript("""
        CREATE TABLE hosts(id INTEGER PRIMARY KEY, hostname TEXT, ssh_target TEXT UNIQUE,
                           jump_target TEXT, category TEXT, group_name TEXT, tags TEXT,
                           enabled INTEGER, notes TEXT, created_at INTEGER, updated_at INTEGER);
        PRAGMA user_version = 4;
    """)
    _migrate(conn)
    rows = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name='boots'"
    ).fetchall()
    assert rows, "v4→v5 应当建出 boots 表"
    assert int(conn.execute("PRAGMA user_version").fetchone()[0]) >= 5
