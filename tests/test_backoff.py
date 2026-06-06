from backend.backoff import next_due_ts


def test_no_failure_uses_base():
    assert next_due_ts(0, last_ts=100, base=60, cap=1800) == 160


def test_exponential_growth():
    assert next_due_ts(1, last_ts=100, base=60, cap=1800) == 100 + 120
    assert next_due_ts(3, last_ts=100, base=60, cap=1800) == 100 + 480


def test_capped():
    assert next_due_ts(20, last_ts=100, base=60, cap=1800) == 100 + 1800
