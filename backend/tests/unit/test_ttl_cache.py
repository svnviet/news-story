from services.ttl_cache import TTLCache


def test_caches_within_ttl_and_recomputes_after(monkeypatch):
    now = [100.0]
    monkeypatch.setattr("services.ttl_cache.time.monotonic", lambda: now[0])
    cache = TTLCache(ttl_seconds=30)
    calls = []

    def compute():
        calls.append(1)
        return len(calls)

    assert cache.get_or_compute("k", compute) == 1
    now[0] = 129.0
    assert cache.get_or_compute("k", compute) == 1
    now[0] = 131.0
    assert cache.get_or_compute("k", compute) == 2


def test_keys_are_independent():
    cache = TTLCache(ttl_seconds=30)
    assert cache.get_or_compute("a", lambda: 1) == 1
    assert cache.get_or_compute("b", lambda: 2) == 2
