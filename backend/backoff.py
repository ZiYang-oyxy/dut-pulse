"""失联主机退避:连续失败越多,下次到期越晚,封顶 cap。纯函数,易测。"""
from __future__ import annotations


def next_due_ts(consecutive_fail: int, *, last_ts: int, base: int, cap: int) -> int:
    if consecutive_fail <= 0:
        return last_ts + base
    delay = min(base * (2 ** consecutive_fail), cap)
    return last_ts + delay
