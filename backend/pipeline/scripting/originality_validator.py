import re

from pipeline.preprocessing import VietnameseNormalizer
from settings.config import (
    ORIGINALITY_CONSECUTIVE_TOKEN_FAIL,
    ORIGINALITY_COSINE_FAIL_THRESHOLD,
    ORIGINALITY_NGRAM_REVIEW_THRESHOLD,
)
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity


class OriginalityValidator:
    def __init__(self):
        self.normalizer = VietnameseNormalizer()

    def validate(self, script: str, source_items: list[dict]) -> dict:
        best = {"similarity": 0.0, "source_item_id": None, "sentence": "", "reason": ""}
        review = False
        script_sentences = [
            s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", script) if s.strip()
        ]
        for sentence in script_sentences:
            normalized = self.normalizer.normalize(sentence).normalized
            for item in source_items:
                for source in [
                    item.get("title_raw", ""),
                    *re.split(r"(?<=[.!?])\s+", item.get("summary_raw", "")),
                ]:
                    src = self.normalizer.normalize(source).normalized
                    if not src:
                        continue
                    similarity = self._cosine(normalized, src)
                    consecutive = self._longest(normalized.split(), src.split())
                    overlap = self._ngram_overlap(normalized.split(), src.split())
                    reason = (
                        "normalized exact match"
                        if normalized == src
                        else (
                            f"{consecutive} consecutive tokens copied"
                            if consecutive >= ORIGINALITY_CONSECUTIVE_TOKEN_FAIL
                            else "cosine similarity"
                        )
                    )
                    failed = (
                        normalized == src
                        or consecutive >= ORIGINALITY_CONSECUTIVE_TOKEN_FAIL
                        or similarity >= ORIGINALITY_COSINE_FAIL_THRESHOLD
                    )
                    review = review or overlap >= ORIGINALITY_NGRAM_REVIEW_THRESHOLD
                    if similarity > best["similarity"] or failed:
                        best = {
                            "similarity": similarity,
                            "source_item_id": item.get("_id"),
                            "sentence": sentence,
                            "reason": reason,
                            "failed": failed,
                        }
                    if failed:
                        break
        failed = best.get("failed", False)
        return {
            "passed": not failed,
            "max_similarity": round(best["similarity"], 4),
            "matched_source_item_id": best["source_item_id"],
            "matched_script_sentence": best["sentence"],
            "reason": best["reason"],
            "requires_manual_review": review or failed,
        }

    @staticmethod
    def _cosine(a, b):
        try:
            matrix = TfidfVectorizer(ngram_range=(1, 2)).fit_transform([a, b])
            return float(cosine_similarity(matrix[0], matrix[1])[0, 0])
        except ValueError:
            return 0.0

    @staticmethod
    def _longest(a, b):
        row = [0] * (len(b) + 1)
        best = 0
        for x in a:
            next_row = [0]
            for j, y in enumerate(b, 1):
                next_row.append(row[j - 1] + 1 if x == y else 0)
                best = max(best, next_row[-1])
            row = next_row
        return best

    @staticmethod
    def _ngram_overlap(a, b, n=4):
        left, right = set(zip(*(a[i:] for i in range(n)))), set(
            zip(*(b[i:] for i in range(n)))
        )
        return len(left & right) / len(left) if left else 0.0
