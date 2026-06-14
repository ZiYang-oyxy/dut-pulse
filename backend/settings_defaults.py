"""Single source of truth for settings keys and their defaults.

The values here ALSO double as type templates: get_all_settings() will
coerce stored JSON back to the same Python type as the default.
"""

from __future__ import annotations

from typing import Any, Final

DEFAULTS: Final[dict[str, Any]] = {
    # state engine
    # BUSY 触发条件:load_5m ≥ load_busy_min(纯绝对阈值)
    # 业务定义:测试机典型负载是少数核被打满,比例阈值会被大机器稀释失效;
    # 只看绝对 load_5m 是否到达「有 N 个任务持续在 R/D 状态」即视为有压力。
    "load_busy_min": 2.0,  # float, load_5m 绝对下限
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
