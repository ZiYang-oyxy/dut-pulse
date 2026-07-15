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
