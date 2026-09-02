import hashlib
import re
import unicodedata

from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

PROMOTION_MARKERS = (
    "ưu đãi",
    "đăng ký ngay",
    "khuyến mãi",
    "khuyến mại",
    "học phí",
    "mở bán",
    "nhận quà",
    "liên hệ",
    "đặt mua",
    "giảm giá",
)


class ContentTypeDetector:
    def detect(self, title: str, text: str) -> dict:
        normalized = f"{title} {text}".lower()
        matches = sorted(
            {marker for marker in PROMOTION_MARKERS if marker in normalized}
        )
        content_type = (
            "promotion"
            if len(matches) >= 2
            or any(marker in title.lower() for marker in ("ưu đãi", "mở bán"))
            else "editorial_news"
        )
        return {
            "content_type": content_type,
            "trend_eligible": content_type == "editorial_news",
            "markers": matches,
        }


class SyndicationDetector:
    def group(
        self, items: list[dict], similarity_threshold: float = 0.92
    ) -> list[dict]:
        texts = [
            self._normalize(
                item.get("snapshot_text")
                or f"{item.get('title_raw', '')} {item.get('summary_raw', '')}"
            )
            for item in items
        ]
        parents = list(range(len(items)))

        def find(index):
            while parents[index] != index:
                parents[index] = parents[parents[index]]
                index = parents[index]
            return index

        def union(left, right):
            left, right = find(left), find(right)
            if left != right:
                parents[right] = left

        if len(items) > 1 and any(texts):
            matrix = TfidfVectorizer(ngram_range=(1, 2)).fit_transform(texts)
            similarities = cosine_similarity(matrix)
            for left in range(len(items)):
                for right in range(left + 1, len(items)):
                    if similarities[left, right] >= similarity_threshold:
                        union(left, right)
        groups = {}
        for index, item in enumerate(items):
            root = find(index)
            seed = groups.setdefault(
                root, hashlib.sha256(texts[root].encode()).hexdigest()[:20]
            )
            item["syndication_group_id"] = seed
        return items

    @staticmethod
    def _normalize(text: str) -> str:
        text = unicodedata.normalize("NFC", text).lower()
        return re.sub(r"\s+", " ", re.sub(r"[^\wÀ-ỹ]+", " ", text)).strip()
