"""Picks which published videos go into a weekly recap and in which chapter.
Pure rules over cluster/video-job rows -- no Vimo calls, no writes -- so the
weekly trigger, its dry run and the tests all share one decision."""

import re

# Chapter order and titles by story_clusters.category_id.
CHAPTER_ORDER = [
    "thoi-su",
    "the-gioi",
    "chinh-sach",
    "kinh-doanh",
    "suc-khoe",
    "giao-duc",
    "phap-luat",
    "cong-nghe",
    "the-thao",
    "giai-tri",
    "tam-su",
    "y-kien",
]
CHAPTER_TITLES = {
    "thoi-su": "THỜI SỰ",
    "the-gioi": "THẾ GIỚI",
    "chinh-sach": "CHÍNH SÁCH",
    "kinh-doanh": "KINH DOANH",
    "suc-khoe": "SỨC KHỎE",
    "giao-duc": "GIÁO DỤC",
    "phap-luat": "PHÁP LUẬT",
    "cong-nghe": "CÔNG NGHỆ",
    "the-thao": "THỂ THAO",
    "giai-tri": "GIẢI TRÍ",
    "tam-su": "TÂM SỰ",
    "y-kien": "Ý KIẾN",
}
OTHER = "khac"
CHAPTER_TITLES[OTHER] = "TIN KHÁC"
LEADING_CARD_SECONDS = 2.0  # thumbnail card at the head of every rendered video


def chapter_title(key):
    return CHAPTER_TITLES.get(key) or str(key).replace("-", " ").upper()


class RecapSelector:
    def __init__(
        self,
        clusters,
        video_jobs,
        *,
        max_items=15,
        max_per_chapter=5,
        max_minutes=60,
        exclude_categories=(),
        exclude_keywords=(),
    ):
        self.clusters = clusters
        self.video_jobs = video_jobs
        self.max_items = max_items
        self.max_per_chapter = max_per_chapter
        self.max_seconds = max_minutes * 60
        self.exclude_categories = {c.strip() for c in exclude_categories if c.strip()}
        words = [w.strip() for w in exclude_keywords if w.strip()]
        self._exclude_re = (
            re.compile(
                r"(?<!\w)(?:%s)(?!\w)" % "|".join(re.escape(w) for w in words),
                re.IGNORECASE,
            )
            if words
            else None
        )

    def candidates(self, start, end):
        """Every eligible published video of the period, with the reason a
        video was left out kept separate in `rejected` for the dry run."""
        jobs = self.video_jobs.list_published_between(start, end)
        by_id = self.clusters.get_many([j["cluster_id"] for j in jobs])
        eligible, rejected = [], []
        for job in jobs:
            cluster = by_id.get(job["cluster_id"])
            if not cluster:
                rejected.append({"cluster_id": job["cluster_id"], "reason": "cluster_missing"})
                continue
            reason = self._reject_reason(cluster)
            row = {
                "cluster_id": job["cluster_id"],
                "title": cluster.get("canonical_title") or "",
                "category_id": cluster.get("category_id"),
                "chapter_key": cluster.get("category_id") or OTHER,
                "published_at": job.get("published_at"),
                "duration_seconds": float(job.get("duration_seconds") or 0),
                "youtube_url": job.get("youtube_url"),
                "score": float(((cluster.get("trend") or {}).get("score")) or 0),
                "article_count": int(cluster.get("article_count") or 0),
            }
            if reason:
                rejected.append({**row, "reason": reason})
            else:
                eligible.append(row)
        return eligible, rejected

    def _reject_reason(self, cluster):
        if cluster.get("folded_into_group_id"):
            return "folded_into_same_event_group"
        if cluster.get("category_id") in self.exclude_categories:
            return "excluded_category"
        text = " ".join(
            [cluster.get("canonical_title") or ""] + list(cluster.get("keywords") or [])
        )
        if self._exclude_re and self._exclude_re.search(text):
            return "excluded_keyword"
        return None

    def select(self, start, end):
        """Ordered picks plus what was left out and why.

        Takes stories round-robin across chapters (best story of each chapter
        first) instead of the global top scores, which an entertainment-heavy
        week would fill with one chapter. Within a chapter, stories covered by
        more articles come first, then the higher trend score."""
        eligible, rejected = self.candidates(start, end)
        by_chapter = {}
        for row in sorted(eligible, key=self._importance):
            by_chapter.setdefault(row["chapter_key"], []).append(row)
        chapters = sorted(by_chapter, key=self._chapter_rank)
        picked = []
        for round_index in range(self.max_per_chapter):
            for key in chapters:
                rows = by_chapter[key]
                if round_index < len(rows) and len(picked) < self.max_items:
                    picked.append(rows[round_index])
        for key in chapters:
            for index, row in enumerate(by_chapter[key]):
                if row not in picked:
                    reason = (
                        "over_max_per_chapter"
                        if index >= self.max_per_chapter
                        else "over_max_items"
                    )
                    rejected.append({**row, "reason": reason})
        # Drop the least important story until the recap fits the length budget.
        while picked and self._seconds(picked) > self.max_seconds:
            worst = max(picked, key=self._importance)
            picked.remove(worst)
            rejected.append({**worst, "reason": "over_max_minutes"})
        picked.sort(key=lambda r: (self._chapter_rank(r["chapter_key"]), r["published_at"] or 0))
        return picked, rejected

    @staticmethod
    def _importance(row):
        """Sort key, best first."""
        return (-row["article_count"], -row["score"], row["published_at"] or 0)

    @staticmethod
    def _seconds(rows):
        return sum(max(0.0, r["duration_seconds"] - LEADING_CARD_SECONDS) for r in rows)

    @staticmethod
    def _chapter_rank(key):
        return CHAPTER_ORDER.index(key) if key in CHAPTER_ORDER else len(CHAPTER_ORDER)
