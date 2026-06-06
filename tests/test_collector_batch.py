from backend.collector import sample_many
from backend.db import add_host, init_db
from backend.models import HostIn
from backend.settings_defaults import DEFAULTS
from backend.ssh_runner import FakeSshExecutor

GOOD = (
    "===HOST===\nh\n===UPTIME===\n 1 user, load average: 0.0, 0.0, 0.0\n"
    "===NPROC===\n8\n===WHO===\n===W===\n===DF===\n"
    "Filesystem 1024-blocks Used Available Capacity Mounted\n/dev/sda 100 50 50 50% /\n"
    "===MEM===\ntotal used\nMem: 1000 100\n===LAST===\n===PSF===\n===TMUX===\n===END===\n"
)


class CommitCountingConn:
    """Wraps a sqlite3.Connection, counting commit() calls; delegates other attrs."""

    def __init__(self, raw):
        self._raw = raw
        self.commits = 0

    def commit(self):
        self.commits += 1
        return self._raw.commit()

    def __getattr__(self, name):
        return getattr(self._raw, name)


async def test_sample_many_commits_once(tmp_path):
    raw = init_db(tmp_path / "db.sqlite")
    h1 = add_host(raw, HostIn(hostname="h1", ssh_target="root@h1"))
    h2 = add_host(raw, HostIn(hostname="h2", ssh_target="root@h2"))

    conn = CommitCountingConn(raw)
    conn.commits = 0  # reset after add_host's commits

    ex = FakeSshExecutor({"root@h1": (GOOD, 0), "root@h2": (GOOD, 0)})
    cfg = dict(DEFAULTS)
    res = await sample_many([h1, h2], ex, conn, cfg, now=1000)

    assert len(res) == 2
    assert conn.commits == 1
    rows = raw.execute("SELECT COUNT(*) c FROM samples").fetchone()
    assert rows["c"] == 2
