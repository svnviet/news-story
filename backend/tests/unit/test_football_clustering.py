from datetime import datetime, timedelta

from football.clustering import Article, group_articles
from football.entities import EntityExtractor, fold

EXTRACTOR = EntityExtractor()
T0 = datetime(2026, 11, 23, 10, 0)


def article(aid, language, source, title, hours=0, text=""):
    signals = EXTRACTOR.extract(title, text)
    import re

    tokens = frozenset(re.findall(r"[^\W\d_]{4,}", fold(title)))
    return Article(aid, language, source, T0 + timedelta(hours=hours), title, signals, tokens)


def test_aliases_match_across_languages_and_accents():
    for title in ("Bayern Munich beat Dortmund", "El Bayern München gana", "Baviera ferma il Dortmund", "Bayern: Borussia Dortmund en crise"):
        entities = EXTRACTOR.extract(title).entities
        assert "team:bayern" in entities, title


def test_weak_alias_needs_a_capital_letter():
    assert "team:como" in EXTRACTOR.extract("Como, Fabregas presenta la sfida").entities
    assert "team:como" not in EXTRACTOR.extract("come como siempre, entrena a diario").entities


def test_scores_and_event_type_come_from_the_title():
    signals = EXTRACTOR.extract("Barcelona 3-2 Villarreal: resumen, goles y resultado")
    assert signals.scores == {"3-2"} and signals.event_type == "result"
    assert EXTRACTOR.extract("Arsenal: Raya ruled out with shoulder injury").event_type == "staff"


def test_same_event_in_three_languages_is_one_group():
    articles = [
        article("a1", "en", "guardian", "Arsenal goalkeeper Raya ruled out of Dortmund game with shoulder injury"),
        article("a2", "es", "marca", "Raya, baja con el Arsenal para el partido ante el Dortmund por lesión de hombro", hours=2),
        article("a3", "it", "tmw", "Arsenal, Raya fuori contro il Dortmund per infortunio alla spalla", hours=3),
    ]
    groups = group_articles(articles)
    assert len(groups) == 1 and groups[0].languages == ["en", "es", "it"]


def test_conflicting_scores_between_the_same_teams_do_not_merge():
    articles = [
        article("a1", "es", "as", "Barcelona 3-2 Villarreal: resumen y goles"),
        article("a2", "es", "marca", "Barcelona 1-0 Villarreal: resumen y goles", hours=1),
    ]
    assert len(group_articles(articles)) == 2


def test_two_unspecific_articles_about_the_same_club_are_not_one_story():
    articles = [
        article("a1", "en", "guardian", "Arsenal fans react to the new kit launch"),
        article("a2", "es", "marca", "El Arsenal estrena su nueva imagen corporativa", hours=1),
        article("a3", "it", "gazzetta", "Arsenal, il bilancio del club cresce ancora", hours=2),
    ]
    assert all(len(g.members) == 1 for g in group_articles(articles))


def test_events_further_apart_than_the_window_do_not_merge():
    articles = [
        article("a1", "en", "guardian", "Liverpool 4-0 Man Utd: Pochettino endures a miserable debut"),
        article("a2", "fr", "lequipe", "Liverpool 4-0 Manchester United : Pochettino vit un cauchemar", hours=100),
    ]
    assert len(group_articles(articles)) == 2


def test_a_group_never_grows_past_the_cap():
    from football.clustering import MAX_GROUP_SIZE

    articles = [article(f"a{i}", "en", f"s{i}", "Liverpool 4-0 Man Utd: Pochettino debut", hours=i % 5) for i in range(MAX_GROUP_SIZE + 6)]
    assert max(len(g.members) for g in group_articles(articles)) <= MAX_GROUP_SIZE
