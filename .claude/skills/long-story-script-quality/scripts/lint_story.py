"""Lint a curated story's narration for retention and "AI tell" problems.

Usage: STORY_API_TOKEN=... python lint_story.py <curated_id> [base_url]
Read-only: only GETs the story. The token is never printed.
Rules are distilled from public video-script / journalism skills (see SKILL.md).
"""
import json
import os
import re
import sys
import urllib.request

WPS = 4.8  # words per second, same constant as the curation API
COLD_OPEN_MAX_S = 15
CHECKPOINT_MAX_S = 90
CHAPTER_MIN_S, CHAPTER_MAX_S = 60, 180
SCENE_MAX_S = 30
SENTENCE_MAX_WORDS = 35

TELLS = [  # Vietnamese equivalents of the "AI tell" lists
    "chào mừng", "xin chào", "hôm nay chúng ta", "hãy cùng", "trong video này", "trước khi bắt đầu",
    "đăng ký kênh", "subscribe", "bấm like", "chuông thông báo",
    "không thể phủ nhận", "đóng vai trò quan trọng", "bức tranh toàn cảnh", "một cách toàn diện",
    "trong bối cảnh", "nhìn chung", "đáng chú ý là", "điều đáng nói", "cần lưu ý rằng",
    "gây chấn động", "gây sốc", "bước ngoặt", "kịch tính", "bom tấn", "hành trình",
]
CTA = ["đăng ký", "subscribe", "bình luận", "chia sẻ video", "theo dõi kênh", "bấm like"]
LOOP = re.compile(r"\?|ở phần sau|sau đây|chúng ta sẽ thấy|sẽ quay lại|chưa dừng ở đó|nhưng", re.I)


def get(url):
    req = urllib.request.Request(url, headers={"X-Story-Api-Token": os.environ["STORY_API_TOKEN"]})
    return json.load(urllib.request.urlopen(req, timeout=60))


def secs(text):
    return len(text.split()) / WPS


def main():
    cid = sys.argv[1]
    base = sys.argv[2] if len(sys.argv) > 2 else "http://127.0.0.1:8003/story-intelligence/curation"
    story = get(f"{base}/stories/{cid}")
    scenes, chapters = story["scenes"], story["chapters"]
    issues = []

    t, start, last_loop = 0.0, {}, 0.0
    longest_gap, gap_at = 0.0, ""
    chap_len = {}
    for i, s in enumerate(scenes):
        d = secs(s["narration"])
        start.setdefault(s["chapter_id"], t)
        chap_len[s["chapter_id"]] = chap_len.get(s["chapter_id"], 0) + d
        low = s["narration"].lower()
        for w in TELLS:
            if w in low:
                issues.append(f"{s['scene_id']} tell '{w}'")
        for w in CTA:
            if w in low:
                issues.append(f"{s['scene_id']} CTA '{w}' (allow exactly one, at the end)")
        for sent in re.split(r"(?<=[.!?])\s+", s["narration"]):
            if len(sent.split()) > SENTENCE_MAX_WORDS:
                issues.append(f"{s['scene_id']} sentence {len(sent.split())} words (hard to say in one breath)")
        if d > SCENE_MAX_S:
            issues.append(f"{s['scene_id']} lasts {d:.0f}s > {SCENE_MAX_S}s (visual stagnation)")
        if len(s["headline"]) > 60:
            issues.append(f"{s['scene_id']} headline {len(s['headline'])} chars > 60")
        if LOOP.search(s["narration"]):
            if t - last_loop > longest_gap:
                longest_gap, gap_at = t - last_loop, s["scene_id"]
            last_loop = t
        t += d
    if t - last_loop > longest_gap:
        longest_gap, gap_at = t - last_loop, "end"

    first = secs(scenes[0]["narration"])
    print(f"story {cid}: {len(scenes)} scenes, {t/60:.1f} min")
    print(f"cold open: scene_01 = {first:.0f}s (limit {COLD_OPEN_MAX_S}s) -> {'OK' if first <= COLD_OPEN_MAX_S else 'TOO LONG'}")
    print(f"longest stretch without a question/open loop: {longest_gap:.0f}s before {gap_at} (limit {CHECKPOINT_MAX_S}s)")
    print("chapters (YouTube needs first at 00:00, >=3, each >=10s):")
    for c in chapters:
        n = chap_len.get(c["chapter_id"], 0)
        flag = "" if CHAPTER_MIN_S <= n <= CHAPTER_MAX_S else "  <-- outside 60-180s"
        print(f"  {int(start.get(c['chapter_id'], 0)//60):02d}:{int(start.get(c['chapter_id'], 0)%60):02d} {c['title']} ({n:.0f}s){flag}")
    print(f"{len(issues)} issues")
    for x in issues[:80]:
        print(" -", x)


if __name__ == "__main__":
    main()
