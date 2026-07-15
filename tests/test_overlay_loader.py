import textwrap
from pathlib import Path

from backend.overlay import HostRef, load_overlay_provider


def _write_provider(dir_path: Path, marker_val: bool) -> None:
    (dir_path / "dut_pulse_overlay.py").write_text(
        textwrap.dedent(
            f"""
            from backend.overlay import HostOverlay

            class _P:
                async def fetch_markers(self, hosts, now_ts):
                    return {{h.id: HostOverlay(marker={marker_val}, marker_label="x",
                             marker_tooltip=None, entries=[]) for h in hosts}}
                async def fetch_host(self, host, now_ts):
                    return HostOverlay(marker={marker_val}, marker_label="x",
                             marker_tooltip=None, entries=[])

            def get_provider():
                return _P()
            """
        )
    )


def test_no_env_returns_none(monkeypatch):
    monkeypatch.delenv("DUT_PULSE_PLUGINS_DIR", raising=False)
    assert load_overlay_provider() is None


def test_bad_dir_returns_none_with_warning(monkeypatch, tmp_path, caplog):
    monkeypatch.setenv("DUT_PULSE_PLUGINS_DIR", str(tmp_path))  # 空目录,无入口文件
    with caplog.at_level("WARNING"):
        assert load_overlay_provider() is None
    assert any("overlay provider" in r.message for r in caplog.records)


def test_valid_provider_loaded(monkeypatch, tmp_path):
    _write_provider(tmp_path, True)
    monkeypatch.setenv("DUT_PULSE_PLUGINS_DIR", str(tmp_path))
    p = load_overlay_provider()
    assert p is not None
    assert hasattr(p, "fetch_markers") and hasattr(p, "fetch_host")


async def test_reload_not_cached(monkeypatch, tmp_path):
    # 两个不同目录各有自己的 provider,换目录再加载须拿到新的(不被 sys.modules 缓存)
    d1 = tmp_path / "a"
    d1.mkdir()
    _write_provider(d1, True)
    d2 = tmp_path / "b"
    d2.mkdir()
    _write_provider(d2, False)
    monkeypatch.setenv("DUT_PULSE_PLUGINS_DIR", str(d1))
    p1 = load_overlay_provider()
    monkeypatch.setenv("DUT_PULSE_PLUGINS_DIR", str(d2))
    p2 = load_overlay_provider()
    ov1 = await p1.fetch_markers([HostRef(1, "h", None, None)], 0)
    ov2 = await p2.fetch_markers([HostRef(1, "h", None, None)], 0)
    assert ov1[1].marker is True and ov2[1].marker is False
