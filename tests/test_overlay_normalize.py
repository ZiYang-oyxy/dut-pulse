from backend.overlay import HostOverlay, OverlayEntry, normalize_overlay


def test_normal_sorted():
    ov = HostOverlay(
        marker=True,
        marker_label="alice",
        marker_tooltip="t",
        entries=[
            OverlayEntry(200, 300, "b", "d2"),
            OverlayEntry(100, 150, "a", "d1"),
        ],
    )
    out = normalize_overlay(ov)
    assert out["marker"] is True
    assert out["marker_label"] == "alice"
    assert [e["start_ts"] for e in out["entries"]] == [100, 200]  # 升序


def test_drops_bad_range():
    ov = HostOverlay(
        marker=False,
        marker_label=None,
        marker_tooltip=None,
        entries=[OverlayEntry(300, 100, "x", "y")],
    )  # end<start
    out = normalize_overlay(ov)
    assert out["entries"] == []


def test_malformed_returns_none():
    assert normalize_overlay(object()) is None  # 非 dataclass
    assert normalize_overlay({"marker": True}) is None  # dict 不是 HostOverlay


def test_bounds_truncate():
    entries = [OverlayEntry(i, i + 1, "x" * 500, "y" * 500) for i in range(200)]
    ov = HostOverlay(marker=True, marker_label="l", marker_tooltip=None, entries=entries)
    out = normalize_overlay(ov)
    assert len(out["entries"]) == 64  # 条数上限
    assert len(out["entries"][0]["label"]) <= 200  # 文案上限


def test_bool_timestamps_dropped():
    # bool 是 int 子类,不能当合法时间戳
    ov = HostOverlay(
        marker=True,
        marker_label="l",
        marker_tooltip=None,
        entries=[OverlayEntry(True, False, "a", "b")],
    )
    out = normalize_overlay(ov)
    assert out["entries"] == []


def test_non_iterable_entries_fail_open():
    # entries 为 truthy 非可迭代:不抛,保留 marker,entries 空
    ov = HostOverlay(marker=True, marker_label="l", marker_tooltip=None, entries=42)
    out = normalize_overlay(ov)
    assert out is not None
    assert out["marker"] is True
    assert out["entries"] == []


def test_zero_duration_kept_and_bad_label_dropped():
    ov = HostOverlay(
        marker=True,
        marker_label="l",
        marker_tooltip=None,
        entries=[
            OverlayEntry(100, 100, "ok", "d"),  # 零时长应保留(end==start)
            OverlayEntry(200, 300, 42, "d"),  # label 非字符串应丢弃
        ],
    )
    out = normalize_overlay(ov)
    assert len(out["entries"]) == 1
    assert out["entries"][0]["start_ts"] == 100
