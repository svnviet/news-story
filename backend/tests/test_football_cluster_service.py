from services.football_cluster_service import FootballClusterService


class FakeSports:
    def list_clusters(self, **kw):
        self.kw = kw
        return {
            "cluster_version": "v1",
            "total": 45,
            "items": [
                {"cluster_id": "a", "event_type": "match", "member_count": 10,
                 "key": {"teams": "team:man_utd,team:newcastle", "event_date": "2026-12-02"},
                 "handoff": "send_with_caveats", "title": "MU vs Newcastle",
                 "first_published_at": "x", "last_published_at": "y"},
                {"cluster_id": "b", "event_type": "transfer", "member_count": 2,
                 "key": {"person_id": "person:nico_paz"}, "handoff": None, "title": None},
            ],
        }


def test_pages_and_shapes_rows():
    sports = FakeSports()
    out = FootballClusterService(sports).list_clusters(page=3, event_type="match")
    assert sports.kw["offset"] == 40 and sports.kw["limit"] == 20
    assert out["total_pages"] == 3 and out["page"] == 3
    assert out["clusters"][0]["teams"] == ["man_utd", "newcastle"]
    assert out["clusters"][1]["teams"] == [] and out["clusters"][1]["title"] is None


def test_list_stories_pages_and_shapes():
    class Fake:
        def list_stories(self, **kw):
            self.kw = kw
            return {"cluster_version": "v", "total": 45, "items": [{"cluster_id": "a"}]}

    fake = Fake()
    out = FootballClusterService(fake, page_size=20).list_stories(page=3, validity="valid")
    assert fake.kw == {"validity": "valid", "handoff": None, "team_id": None, "limit": 20, "offset": 40}
    assert (out["total_pages"], out["page"], out["stories"]) == (3, 3, [{"cluster_id": "a"}])


def test_get_story_bundles_story_factsheet_evaluation():
    class Fake:
        def get_story(self, i): return {"s": i}
        def get_factsheet(self, i): return {"f": i}
        def get_evaluation(self, i): return {"e": i}

    assert FootballClusterService(Fake()).get_story("x") == {
        "story": {"s": "x"}, "factsheet": {"f": "x"}, "evaluation": {"e": "x"}
    }


def test_team_filter_uses_team_endpoint_and_keeps_roles():
    class Fake:
        def team_clusters(self, team_id, **kw):
            self.call = (team_id, kw)
            return {"total": 1, "items": [{"cluster_id": "c", "event_type": "transfer", "key": {}, "roles": ["club", "destination"]}]}

    fake = Fake()
    out = FootballClusterService(fake, page_size=20).list_clusters(team_id="team:man_utd", role="club", page=2)
    assert fake.call == ("team:man_utd", {"event_type": None, "role": "club", "order": "recent", "limit": 20, "offset": 20})
    assert out["clusters"][0]["roles"] == ["club", "destination"]


def test_list_teams_names_and_sorts():
    class Fake:
        def list_teams(self, **kw):
            return {"total": 2, "items": [{"team_id": "team:man_utd", "cluster_count": 3}, {"team_id": "team:arsenal", "cluster_count": 5, "by_event_type": {"match": 5}}]}

    out = FootballClusterService(Fake()).list_teams()
    assert [t["name"] for t in out["teams"]] == ["Arsenal", "Man Utd"]
    assert out["teams"][1]["by_event_type"] == {}


def test_list_teams_only_visible_teams():
    class Fake:
        def list_teams(self, **kw):
            return {"total": 2, "items": [{"team_id": "team:man_utd", "cluster_count": 3}, {"team_id": "team:arsenal", "cluster_count": 5}]}

    out = FootballClusterService(Fake(), visible_teams=["team:man_utd"]).list_teams()
    assert [t["team_id"] for t in out["teams"]] == ["team:man_utd"] and out["total"] == 1
