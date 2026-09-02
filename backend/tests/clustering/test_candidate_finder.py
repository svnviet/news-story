from datetime import datetime, timezone

from pipeline.clustering.candidate_finder import CandidateFinder

from .test_similarity import item


class CandidateRepository:
    def find_candidates(self, category_id, since, limit):
        return [
            {
                "cluster_id": "semantic-match",
                "candidate_tokens": ["khac", "hoan", "toan"],
            }
        ]


def test_candidates_are_not_dropped_before_vector_scoring():
    source = item("1", "Hà Nội tạm đóng tuyến đường X")
    source.published_at = datetime.now(timezone.utc)
    assert (
        CandidateFinder(CandidateRepository()).find(source)[0]["cluster_id"]
        == "semantic-match"
    )
