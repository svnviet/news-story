from datetime import datetime, timedelta, timezone

from pipeline.trending.trend_calculator import TrendCalculator


def test_more_independent_sources_raise_trend_and_old_story_not_breaking():
    now = datetime.now(timezone.utc)
    one = [{"source_id": "a", "published_at": now}]
    many = [{"source_id": x, "published_at": now} for x in "abcd"]
    calculator = TrendCalculator()
    assert (
        calculator.calculate(many, now=now)["score"]
        > calculator.calculate(one, now=now)["score"]
    )
    old = [
        {"source_id": str(i), "published_at": now - timedelta(days=3)}
        for i in range(10)
    ]
    assert calculator.calculate(old, now=now)["level"] != "breaking"
