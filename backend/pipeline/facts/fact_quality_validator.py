import re

from pipeline.preprocessing import VietnameseNormalizer

INVALID_PHRASES = {
    "cac thong tin nao con thieu",
    "thong tin chua ro",
    "chua co thong tin",
    "noi dung dang duoc cap nhat",
    "dang cap nhat",
}


class FactQualityValidator:
    def __init__(self):
        self.normalizer = VietnameseNormalizer()

    def is_meaningful_candidate(self, candidate: dict) -> bool:
        return (
            bool(candidate.get("predicate_explicit"))
            and (
                candidate.get("subject_type") in {"person", "organization"}
                or candidate.get("subject_specific")
            )
            and candidate.get("subject_precedes_predicate")
            and candidate.get("object_token_count", 0) >= 2
            and candidate.get("predicate_count", 0) <= 3
            and not candidate.get("has_repeated_predicate")
            and not self.contains_extraction_artifact(candidate.get("sentence", ""))
        )

    def is_meaningful_unknown(self, text: str) -> bool:
        normalized = self._ascii(text)
        return (
            len(normalized.split()) >= 4
            and normalized not in INVALID_PHRASES
            and not self.contains_extraction_artifact(text)
        )

    @staticmethod
    def contains_extraction_artifact(text: str) -> bool:
        normalized = re.sub(r"\s+", " ", text.lower()).strip()
        return bool(re.search(r"\b[^:]{1,40}:\s*(?:ghi nhận|cho biết)\b", normalized))

    def _ascii(self, text: str) -> str:
        return re.sub(
            r"[^a-z0-9 ]", "", self.normalizer.normalize(text).ascii.lower()
        ).strip()
