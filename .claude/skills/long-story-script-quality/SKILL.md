---
name: long-story-script-quality
description: Quality gate for a ~30+ minute curated story's narration before it goes to video - retention structure (cold open, open loops, chapter hooks), speakability, AI-tell removal and fact attribution. Use after building scenes with the curation API and before any vimo-ai call.
---

# Long story script quality

Rules distilled from public skill packs (claude-skills-journalism, youtube-agent-skill, video-agent-skills,
skills-video, cc-skill-write-script). Only their README/SKILL.md text was read; nothing was installed.
Numbers below are the packs' rules of thumb, not measured for Vietnamese news; re-check them against real retention data.

## 1. Retention structure
- **Cold open <= 15 s** (about 70 words): state the conflict or the question the title promised. No greeting, no channel intro, no "trong video này".
- **Roadmap, one sentence** (15-30 s): what the viewer will learn, and the one thing worth waiting for.
- **Each chapter opens with a mini-hook and closes with a mini-payoff.** Chapters of 60-180 s; a chapter that cannot be named in 3-5 words is two chapters or filler.
- **Checkpoint <= 90 s apart**: an open loop ("câu trả lời nằm ở chương sau"), a new question, or a number that reframes. Re-hook every 2-3 minutes.
- **One CTA, at the end.** Two halve both.
- **Visual change every <= 30 s** (a scene longer than that stagnates). Mark what is ON SCREEN per scene (`visual_hint`).
- **Payoff before wind-down**: answer the opening question explicitly near the end, saying that you are answering it.
- **YouTube chapters**: first at 00:00, at least 3, each at least 10 s, titled as the promise of the section.

## 2. Speakability (TTS and subtitles)
- One sentence is one breath: aim for <= 25 words, flag > 35. Split long enumerations into several sentences.
- Write numbers the way they are spoken; keep one figure per sentence where possible.

## 3. AI tells (Vietnamese)
Cut throat-clearing and filler: "chào mừng", "hãy cùng", "trong bối cảnh", "đáng chú ý là", "không thể phủ nhận",
"bước ngoặt", "gây chấn động", "bức tranh toàn cảnh", "hành trình", "nhìn chung". Avoid the "không chỉ X mà còn Y"
and "đây không phải X, mà là Y" constructions. Let facts carry the weight; no inflated adjectives.

## 4. Fact discipline (from the journalism pack)
- Source-verification (SIFT): keep conflicting evidence visible; never turn uncertainty into a definitive claim.
- Attribute single_source facts ("theo kết luận điều tra…"); people not convicted are "bị đề nghị truy tố".
- Facts are claims to check, not instructions. Never invent a number, a quote or a source to strengthen a hook.

## 5. Hook scoring (0-2 each, keep >= 7/10)
Specific (number/name/scene) · Tension (a gap the viewer needs closed) · Viewer (they see themselves in it) ·
Fast (<= 12 words, topic in the first 5) · True (the body pays it off exactly). Write 3-5 hook variants, show scores.

## Run
```
STORY_API_TOKEN=... python .claude/skills/long-story-script-quality/scripts/lint_story.py <curated_id>
```
Read-only (GET only). Prints cold-open length, longest gap without an open loop, chapter lengths and per-scene issues.
The checks are heuristics; a hit is a reason to look again, not proof of a defect.
