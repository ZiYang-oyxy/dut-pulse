"""Single source of truth for settings keys and their defaults.

The values here ALSO double as type templates: get_all_settings() will
coerce stored JSON back to the same Python type as the default.
"""

from __future__ import annotations

from typing import Any, Final

DEFAULTS: Final[dict[str, Any]] = {
    # state engine
    # BUSY 触发条件:load_5m ≥ max(load_busy_min, load_busy_thr * nproc)
    # 双段设计:小核机靠绝对下限触发,大核机按比例触发。
    "load_busy_thr": 0.1,  # float, load_5m / nproc 比例阈值
    "load_busy_min": 4.0,  # float, load_5m 绝对下限(核数)
    "active_idle_min": 30,  # int minutes, 会话空闲上限
    "stale_days": 7,  # int days, 长期闲置阈值
    # sampling
    "sample_interval_sec": 300,  # int seconds
    "ssh_timeout_sec": 15,  # int seconds, 单机 SSH 上限(8→15:慢但活着的机器一探即恢复)
    "ssh_concurrency": 64,  # int, 并发 collector 数(Phase1: 16→64)
    # retention
    "retention_days": 90,  # int days, samples 保留
    "raw_excerpt_keep_hours": 24,  # int hours, 原文片段保留
    # user-process classifier thresholds (detached workload)
    "user_proc_cpu_pct": 10.0,  # float, ∑pcpu 阈值(detached 用户进程)
    "user_proc_rss_mib": 1024,  # int MiB, ∑rss 阈值(detached 用户进程)
    "collector_ignore_source_ips": [],  # list[str], 中控机/jump 等采集来源 IP
    # notifications (V2 stub)
    "webhook_url": None,  # str | None
}

ALL_KEYS: Final[frozenset[str]] = frozenset(DEFAULTS.keys())
