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
    assert fake.kw == {"validity": "valid", "handoff": None, "limit": 20, "offset": 40}
    assert (out["total_pages"], out["page"], out["stories"]) == (3, 3, [{"cluster_id": "a"}])
