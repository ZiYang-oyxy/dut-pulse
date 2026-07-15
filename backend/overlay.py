"""通用 overlay provider 插件机制(无业务语义)。

仓外 provider 通过 DUT_PULSE_PLUGINS_DIR 提供,为每台 host 附加叠加信息。
本模块只定义契约 + 加载器 + 规范化边界(见 normalize_overlay,Task 1),不含任何业务逻辑。
插件与本进程同权限运行:"仓外"是代码组织边界,不是安全边界,按可信代码对待。
"""

from __future__ import annotations

import importlib.util
import logging
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol, runtime_checkable

log = logging.getLogger("dut_pulse.overlay")

_ENTRY_FILENAME = "dut_pulse_overlay.py"


@dataclass(frozen=True)
class HostRef:
    id: int
    hostname: str
    group: str | None
    category: str | None


@dataclass(frozen=True)
class OverlayEntry:
    start_ts: int  # Unix epoch seconds
    end_ts: int  # Unix epoch seconds
    label: str
    detail: str


@dataclass(frozen=True)
class HostOverlay:
    marker: bool
    marker_label: str | None
    marker_tooltip: str | None
    entries: list[OverlayEntry] = field(default_factory=list)


@dataclass
class OverlayTelemetry:
    """进程内 provider 调用状态；不代表上游数据本身的刷新时间。"""

    enabled: bool
    last_success_ts: int | None = None
    last_error_ts: int | None = None
    consecutive_failures: int = 0
    last_latency_ms: float | None = None
    last_result_count: int = 0
    last_operation: str | None = None
    last_error_type: str | None = None

    def success(self, *, ts: int, latency_ms: float, result_count: int, operation: str) -> None:
        self.last_success_ts = ts
        self.consecutive_failures = 0
        self.last_latency_ms = round(max(0.0, latency_ms), 1)
        self.last_result_count = max(0, result_count)
        self.last_operation = operation
        self.last_error_type = None

    def failure(self, *, ts: int, latency_ms: float, error: Exception, operation: str) -> None:
        self.last_error_ts = ts
        self.consecutive_failures += 1
        self.last_latency_ms = round(max(0.0, latency_ms), 1)
        self.last_result_count = 0
        self.last_operation = operation
        self.last_error_type = type(error).__name__

    def snapshot(self) -> dict[str, object]:
        return {
            "scope": "process",
            "process_id": os.getpid(),
            "enabled": self.enabled,
            "last_success_ts": self.last_success_ts,
            "last_error_ts": self.last_error_ts,
            "consecutive_failures": self.consecutive_failures,
            "last_latency_ms": self.last_latency_ms,
            "last_result_count": self.last_result_count,
            "last_operation": self.last_operation,
            "last_error_type": self.last_error_type,
        }


@runtime_checkable
class OverlayProvider(Protocol):
    async def fetch_markers(self, hosts: list[HostRef], now_ts: int) -> dict[int, HostOverlay]: ...

    async def fetch_host(self, host: HostRef, now_ts: int) -> HostOverlay | None: ...


def load_overlay_provider() -> OverlayProvider | None:
    """从 DUT_PULSE_PLUGINS_DIR 加载 provider;失败一律返回 None,绝不抛出。

    用 importlib.util.spec_from_file_location + 唯一 module name 加载,
    不修改 sys.path、不被 sys.modules 缓存污染(换目录可拿到新 provider)。
    """
    plugins_dir = os.environ.get("DUT_PULSE_PLUGINS_DIR", "").strip()
    if not plugins_dir:
        log.debug("overlay provider not configured (DUT_PULSE_PLUGINS_DIR unset)")
        return None

    entry = Path(plugins_dir) / _ENTRY_FILENAME
    try:
        resolved = entry.resolve()
        if not resolved.is_file():
            raise FileNotFoundError(f"overlay entry not found: {resolved}")
        # 唯一 module name(基于绝对路径),避免 sys.modules 缓存复用旧模块。
        mod_name = "dut_pulse_overlay_" + str(abs(hash(str(resolved))))
        spec = importlib.util.spec_from_file_location(mod_name, resolved)
        if spec is None or spec.loader is None:
            raise ImportError(f"cannot create spec for {resolved}")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        get_provider = getattr(module, "get_provider", None)
        if not callable(get_provider):
            raise AttributeError("plugin has no callable get_provider()")
        provider = get_provider()
        if not isinstance(provider, OverlayProvider):
            raise TypeError(f"get_provider() returned {type(provider)!r}, expected OverlayProvider")
        log.info("overlay provider loaded from %s", resolved)
        return provider
    except Exception as exc:
        log.warning("overlay provider configured but failed to load: %s", exc, exc_info=True)
        return None


_MAX_ENTRIES = 64
_MAX_TEXT = 200


def _clean_text(v: object) -> str | None:
    if v is None:
        return None
    if not isinstance(v, str):
        return None
    return v[:_MAX_TEXT] or None


def normalize_overlay(raw: object) -> dict | None:
    """把 provider 返回的 HostOverlay 校验+转成纯 JSON dict;任何畸形输入返回 None,不抛出。

    输出仅含 bool|str|int|list|dict|None。entries 按 start_ts 升序、丢弃 end<start、设上限。
    """
    try:
        if not isinstance(raw, HostOverlay):
            return None
        entries_out: list[dict] = []
        raw_entries = raw.entries if isinstance(raw.entries, (list, tuple)) else []
        for e in raw_entries:
            if not isinstance(e, OverlayEntry):
                continue
            if (
                isinstance(e.start_ts, bool)
                or not isinstance(e.start_ts, int)
                or isinstance(e.end_ts, bool)
                or not isinstance(e.end_ts, int)
            ):
                continue
            if e.end_ts < e.start_ts:
                continue
            label = _clean_text(e.label)
            detail = _clean_text(e.detail)
            if label is None or detail is None:
                continue
            entries_out.append(
                {"start_ts": e.start_ts, "end_ts": e.end_ts, "label": label, "detail": detail}
            )
        entries_out.sort(key=lambda d: (d["start_ts"], d["end_ts"]))
        entries_out = entries_out[:_MAX_ENTRIES]
        return {
            "marker": bool(raw.marker),
            "marker_label": _clean_text(raw.marker_label),
            "marker_tooltip": _clean_text(raw.marker_tooltip),
            "entries": entries_out,
        }
    except Exception:
        return None
