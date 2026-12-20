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


def test_cluster_videos_passes_items_and_total():
    class Fake:
        def cluster_content_items(self, cid):
            return {"total": 2, "items": [{"id": "a", "position": 1}, {"id": "b", "position": 2}]}

    out = FootballClusterService(Fake()).cluster_videos("c1")
    assert out["total"] == 2 and [i["id"] for i in out["items"]] == ["a", "b"]


def test_cluster_videos_attaches_finished_video_and_publication_by_item_id():
    class Fake:
        def cluster_content_items(self, cid):
            return {"total": 2, "items": [{"id": "i1"}, {"id": "i2"}]}

        def list_videos(self, **kw):
            return {"total": 1, "items": [{"video_project_id": "v1", "item_id": "i1", "completed_at": "t"}]}

    class Pubs:
        def get(self, vid):
            return {"status": "published", "public_url": "https://youtu.be/x"}

    out = FootballClusterService(Fake(), publications=Pubs()).cluster_videos("c1")
    first, second = out["items"]
    assert first["video"]["file_path"] == "/story-intelligence/football/videos/v1/file"
    assert first["video"]["publication"]["youtube_url"] == "https://youtu.be/x"
    assert "video" not in second


def test_cluster_videos_still_lists_items_when_video_lookup_fails():
    class Fake:
        def cluster_content_items(self, cid):
            return {"total": 1, "items": [{"id": "i1"}]}

        def list_videos(self, **kw):
            raise RuntimeError("sports down")

    out = FootballClusterService(Fake()).cluster_videos("c1")
    assert out["total"] == 1 and "video" not in out["items"][0]
