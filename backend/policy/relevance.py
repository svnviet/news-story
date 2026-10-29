"""Decide whether a government document affects ordinary citizens.

Topic ids follow the crawler's `gov_items.topic`. When the crawler has not
classified an item yet we fall back to keyword rules. Add a topic by adding
an entry to TOPIC_KEYWORDS; nothing else changes (open/closed).
"""

TOPIC_KEYWORDS: dict[str, tuple[str, ...]] = {
    "tro_cap_an_sinh": ("trợ giúp xã hội", "trợ cấp xã hội", "bảo trợ xã hội", "người cao tuổi", "người khuyết tật", "hộ nghèo"),
    "luong_huu_bao_hiem": ("lương hưu", "bảo hiểm xã hội", "bảo hiểm y tế", "bảo hiểm thất nghiệp", "lương cơ sở", "phụ cấp", "tiền lương"),
    "nguoi_co_cong": ("người có công", "liệt sĩ", "thương binh", "thanh niên xung phong", "ưu đãi người có công"),
    "dat_dai": ("đất đai", "quyền sử dụng đất", "bồi thường, hỗ trợ, tái định cư", "giá đất"),
    "ngan_hang_tai_chinh": ("lãi suất", "tín dụng", "thuế thu nhập cá nhân", "thuế giá trị gia tăng", "ngân hàng"),
}


def classify_topic(title: str, crawler_topic: str | None, extra_text: str = "") -> str | None:
    """Topic id, or None when the document is not citizen-facing."""
    if crawler_topic:
        return crawler_topic
    haystack = f"{title} {extra_text}".lower()
    scores = {
        topic: sum(haystack.count(keyword) for keyword in keywords)
        for topic, keywords in TOPIC_KEYWORDS.items()
    }
    best = max(scores, key=scores.get)
    return best if scores[best] > 0 else None
