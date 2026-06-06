from __future__ import annotations

import pytest

from backend.ssh_runner import AsyncSshExecutor, parse_target


@pytest.mark.parametrize(
    "target, expected",
    [
        ("root@1.2.3.4", ("root", "1.2.3.4", 22)),
        ("alice@host.example.com", ("alice", "host.example.com", 22)),
        ("u@h:2222", ("u", "h", 2222)),
    ],
)
def test_parse_target_ok(target: str, expected: tuple[str, str, int]) -> None:
    assert parse_target(target) == expected


@pytest.mark.parametrize("bad", ["", "no-at-sign", "@host", "u@", "u@h:abc"])
def test_parse_target_bad(bad: str) -> None:
    with pytest.raises(ValueError):
        parse_target(bad)


def test_constructor_smoke() -> None:
    ex = AsyncSshExecutor()
    assert ex.known_hosts is None
