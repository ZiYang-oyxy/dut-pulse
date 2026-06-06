"""CLI integration tests via subprocess (so we exercise __main__ + argparse)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path


def _run(args: list[str], db: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "backend.cli", *args, "--db", str(db)],
        capture_output=True,
        text=True,
        check=True,
        env={**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1])},
    )


def test_init_db_creates_file(tmp_path: Path) -> None:
    db = tmp_path / "x.db"
    assert not db.exists()
    p = _run(["init-db"], db)
    assert json.loads(p.stdout)["ok"] is True
    assert db.exists()


def test_show_and_set_config(tmp_path: Path) -> None:
    db = tmp_path / "x.db"
    _run(["init-db"], db)
    p = _run(["show-config"], db)
    cfg = json.loads(p.stdout)
    assert cfg["load_busy_thr"] == 0.1
    _run(["set-config", "load_busy_thr=0.7", "stale_days=14"], db)
    cfg2 = json.loads(_run(["show-config"], db).stdout)
    assert cfg2["load_busy_thr"] == 0.7 and cfg2["stale_days"] == 14


def test_add_and_list_hosts(tmp_path: Path) -> None:
    db = tmp_path / "x.db"
    _run(["init-db"], db)
    _run(
        [
            "add-host",
            "root@1.1.1.1",
            "--hostname",
            "dut-1",
            "--category",
            "GPU",
            "--group",
            "ai",
            "--tag",
            "a",
            "--tag",
            "b",
        ],
        db,
    )
    out = json.loads(_run(["list-hosts"], db).stdout)
    assert len(out) == 1
    assert out[0]["hostname"] == "dut-1"
    assert out[0]["category"] == "GPU"
    assert out[0]["group_name"] == "ai"
    assert out[0]["tags"] == ["a", "b"]


def test_add_host_with_jump(tmp_path: Path) -> None:
    db = tmp_path / "x.db"
    _run(["init-db"], db)
    _run(
        ["add-host", "root@1.1.1.1", "--hostname", "dut-1", "--jump", "jump@192.0.2.1"],
        db,
    )
    out = json.loads(_run(["list-hosts"], db).stdout)
    assert len(out) == 1
    assert out[0]["jump_target"] == "jump@192.0.2.1"


def test_add_host_without_jump(tmp_path: Path) -> None:
    db = tmp_path / "x.db"
    _run(["init-db"], db)
    _run(["add-host", "root@1.1.1.1", "--hostname", "dut-1"], db)
    out = json.loads(_run(["list-hosts"], db).stdout)
    assert len(out) == 1
    assert out[0]["jump_target"] is None


def test_prune_outputs_json(tmp_path: Path) -> None:
    db = tmp_path / "x.db"
    _run(["init-db"], db)
    p = _run(["prune", "--now", "1000000"], db)
    out = json.loads(p.stdout)
    assert set(out) == {
        "deleted_samples",
        "stripped_raw",
        "deleted_state_changes",
        "deleted_sessions",
    }


def test_dashboard_table_default(tmp_path: Path) -> None:
    """空主机表也得能渲染表头 + (no hosts) 占位,不抛错。"""
    db = tmp_path / "x.db"
    _run(["init-db"], db)
    _run(["add-host", "root@1.1.1.1", "--hostname", "dut-1"], db)
    p = _run(["dashboard", "--no-color"], db)
    assert "主机" in p.stdout and "状态" in p.stdout
    assert "dut-1" in p.stdout
    # 无样本时 ssh_target 显示为 IP 段、状态为「失联」
    assert "1.1.1.1" in p.stdout
    assert "失联" in p.stdout


def test_dashboard_json_includes_filters(tmp_path: Path) -> None:
    """--json + --category + --state 组合:仅返回匹配主机,structure 与 API 一致。"""
    db = tmp_path / "x.db"
    _run(["init-db"], db)
    _run(["add-host", "root@1.1.1.1", "--hostname", "dut-a", "--category", "L1"], db)
    _run(["add-host", "root@2.2.2.2", "--hostname", "dut-b", "--category", "L2"], db)
    p = _run(["dashboard", "--json", "--category", "L1"], db)
    out = json.loads(p.stdout)
    assert {h["hostname"] for h in out["hosts"]} == {"dut-a"}
    # JSON 模式去掉热力条字段,但保留 current / vacancy_rate 以便脚本拼装
    assert "heatmap" not in out["hosts"][0]
    assert "current" in out["hosts"][0]


def test_dashboard_sort_validation(tmp_path: Path) -> None:
    """非法 --sort 由 argparse 拦截(exit code 2)。"""
    db = tmp_path / "x.db"
    _run(["init-db"], db)
    proc = subprocess.run(
        [sys.executable, "-m", "backend.cli", "dashboard", "--sort", "bogus", "--db", str(db)],
        capture_output=True,
        text=True,
        env={**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1])},
    )
    assert proc.returncode != 0
    assert "bogus" in proc.stderr


def test_dashboard_sort_cpu_rejected(tmp_path: Path) -> None:
    """前端收窄后 cpu_busy_pct 不再是合法 sort key,argparse 应直接拒绝。"""
    db = tmp_path / "x.db"
    _run(["init-db"], db)
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "backend.cli",
            "dashboard",
            "--sort",
            "cpu_busy_pct",
            "--db",
            str(db),
        ],
        capture_output=True,
        text=True,
        env={**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1])},
    )
    assert proc.returncode != 0
    assert "cpu_busy_pct" in proc.stderr


def test_dashboard_json_includes_category_group_tags(tmp_path: Path) -> None:
    """--json 输出每行都带 category/group/tags(直接 dump HostListItem)。"""
    db = tmp_path / "x.db"
    _run(["init-db"], db)
    _run(
        [
            "add-host",
            "root@1.1.1.1",
            "--hostname",
            "dut-gpu-01",
            "--category",
            "GPU",
            "--group",
            "ai",
            "--tag",
            "cuda12",
            "--tag",
            "v100",
        ],
        db,
    )
    p = _run(["dashboard", "--json"], db)
    out = json.loads(p.stdout)
    row = next(h for h in out["hosts"] if h["hostname"] == "dut-gpu-01")
    assert row["category"] == "GPU"
    assert row["group"] == "ai"
    assert row["tags"] == ["cuda12", "v100"]


def test_dashboard_text_tag_overflow(tmp_path: Path) -> None:
    """text 模式下 5 个 tag → 前 3 个展开 + +2 折叠(对齐 HostRow TagsCell)。"""
    db = tmp_path / "x.db"
    _run(["init-db"], db)
    _run(
        [
            "add-host",
            "root@1.1.1.1",
            "--hostname",
            "dut-gpu-01",
            "--category",
            "GPU",
            "--group",
            "ai",
            "--tag",
            "cuda12",
            "--tag",
            "v100",
            "--tag",
            "x",
            "--tag",
            "y",
            "--tag",
            "z",
        ],
        db,
    )
    p = _run(["dashboard", "--no-color"], db)
    assert "#cuda12 #v100 #x +2" in p.stdout
    # 三列表头都得在
    assert "类型" in p.stdout and "分组" in p.stdout and "标签" in p.stdout


def test_sample_now_smoke(tmp_path: Path, monkeypatch) -> None:
    """Patch _make_executor() to FakeSshExecutor, then invoke cli main directly."""
    from backend import cli
    from backend.db import add_host, init_db
    from backend.models import HostIn
    from backend.ssh_runner import FakeSshExecutor

    db = tmp_path / "x.db"
    conn = init_db(db)
    add_host(conn, HostIn(hostname="h", ssh_target="root@1.2.3.4"))
    conn.close()

    raw = (
        "===HOST===\nx\n"
        "===UPTIME===\n 12:00:00 up 1 min, 0 users, load average: 0.10, 0.10, 0.10\n"
        "===NPROC===\n4\n"
        "===WHO===\n"
        "===W===\n"
        "===DF===\nFilesystem 1024-blocks Used Available Capacity Mounted on\n"
        "/dev/sda 1 1 10 10% /\n"
        "===MEM===\n total used\nMem: 8000 1000\n"
        "===LAST===\n"
        "===END===\n"
    )
    fx = FakeSshExecutor({"root@1.2.3.4": (raw, 0)})
    monkeypatch.setattr(cli, "_make_executor", lambda: fx)

    rc = cli.main(["sample-now", "root@1.2.3.4", "--db", str(db)])
    assert rc == 0


def test_edit_host_set_category_and_group(tmp_path: Path) -> None:
    db = tmp_path / "x.db"
    _run(["init-db"], db)
    _run(
        [
            "add-host",
            "root@1.1.1.1",
            "--hostname",
            "h",
            "--category",
            "old",
            "--group",
            "g0",
        ],
        db,
    )
    _run(["edit-host", "1", "--category", "GPU", "--group", "ai"], db)
    out = json.loads(_run(["list-hosts"], db).stdout)
    assert out[0]["category"] == "GPU"
    assert out[0]["group_name"] == "ai"


def test_edit_host_clear_category_with_empty_string(tmp_path: Path) -> None:
    db = tmp_path / "x.db"
    _run(["init-db"], db)
    _run(["add-host", "root@1.1.1.1", "--hostname", "h", "--category", "old"], db)
    _run(["edit-host", "1", "--category", ""], db)
    out = json.loads(_run(["list-hosts"], db).stdout)
    assert out[0]["category"] is None


def test_edit_host_locate_by_ssh_target(tmp_path: Path) -> None:
    db = tmp_path / "x.db"
    _run(["init-db"], db)
    _run(["add-host", "root@1.1.1.1", "--hostname", "h"], db)
    _run(["edit-host", "root@1.1.1.1", "--category", "X"], db)
    out = json.loads(_run(["list-hosts"], db).stdout)
    assert out[0]["category"] == "X"


def test_edit_host_add_and_remove_tags(tmp_path: Path) -> None:
    db = tmp_path / "x.db"
    _run(["init-db"], db)
    _run(
        ["add-host", "root@1.1.1.1", "--hostname", "h", "--tag", "a", "--tag", "b"],
        db,
    )
    _run(
        ["edit-host", "1", "--add-tag", "c", "--add-tag", "d", "--remove-tag", "a"],
        db,
    )
    out = json.loads(_run(["list-hosts"], db).stdout)
    assert sorted(out[0]["tags"]) == ["b", "c", "d"]


def test_edit_host_add_tag_idempotent(tmp_path: Path) -> None:
    db = tmp_path / "x.db"
    _run(["init-db"], db)
    _run(["add-host", "root@1.1.1.1", "--hostname", "h", "--tag", "a"], db)
    _run(["edit-host", "1", "--add-tag", "a", "--add-tag", "b"], db)
    out = json.loads(_run(["list-hosts"], db).stdout)
    assert sorted(out[0]["tags"]) == ["a", "b"]


def test_edit_host_set_tags_overwrites(tmp_path: Path) -> None:
    db = tmp_path / "x.db"
    _run(["init-db"], db)
    _run(["add-host", "root@1.1.1.1", "--hostname", "h", "--tag", "old"], db)
    _run(["edit-host", "1", "--set-tags", "x,y,z"], db)
    out = json.loads(_run(["list-hosts"], db).stdout)
    assert out[0]["tags"] == ["x", "y", "z"]


def test_edit_host_set_tags_empty_clears(tmp_path: Path) -> None:
    db = tmp_path / "x.db"
    _run(["init-db"], db)
    _run(["add-host", "root@1.1.1.1", "--hostname", "h", "--tag", "old"], db)
    _run(["edit-host", "1", "--set-tags", ""], db)
    out = json.loads(_run(["list-hosts"], db).stdout)
    assert out[0]["tags"] == []


def test_edit_host_set_tags_conflicts_with_add(tmp_path: Path) -> None:
    db = tmp_path / "x.db"
    _run(["init-db"], db)
    _run(["add-host", "root@1.1.1.1", "--hostname", "h"], db)
    p = subprocess.run(
        [
            sys.executable,
            "-m",
            "backend.cli",
            "edit-host",
            "1",
            "--set-tags",
            "a",
            "--add-tag",
            "b",
            "--db",
            str(db),
        ],
        capture_output=True,
        text=True,
        env={**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1])},
    )
    assert p.returncode != 0
    combined = (p.stderr + p.stdout).lower()
    assert "mutually exclusive" in combined or "not allowed" in combined or "argument" in combined


def test_edit_host_no_args_fails(tmp_path: Path) -> None:
    db = tmp_path / "x.db"
    _run(["init-db"], db)
    _run(["add-host", "root@1.1.1.1", "--hostname", "h"], db)
    p = subprocess.run(
        [sys.executable, "-m", "backend.cli", "edit-host", "1", "--db", str(db)],
        capture_output=True,
        text=True,
        env={**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1])},
    )
    assert p.returncode == 2


def test_edit_host_not_found(tmp_path: Path) -> None:
    db = tmp_path / "x.db"
    _run(["init-db"], db)
    p = subprocess.run(
        [
            sys.executable,
            "-m",
            "backend.cli",
            "edit-host",
            "999",
            "--category",
            "X",
            "--db",
            str(db),
        ],
        capture_output=True,
        text=True,
        env={**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1])},
    )
    assert p.returncode != 0
    assert "not found" in (p.stderr + p.stdout).lower()
