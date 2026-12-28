"""Phrases that recur in what story-api published: lowercase groups of 2-4
syllables that stick together, counted over distinct clusters."""

import math
import re
from collections import Counter

STOP = set("""và của là các có được cho trong với những đã không một người này đó khi để từ theo tại về đến
ra vào trên dưới sau trước đang sẽ cũng như rất nhiều hơn thì mà bị do nên vì đây ở lên xuống qua lại
ông bà anh chị em họ tôi chúng ta mình nó thể phải còn chỉ mới đều cả mỗi từng hay hoặc nhưng nếu
ngày tháng năm giờ phút vừa biết cho_biết nói rằng gì nào sao thế vậy cùng tới làm việc bằng giữa""".split())


def sentences(document: dict):
    yield document["title"]
    for fact in document.get("facts") or []:
        yield fact.get("text") or ""


def mine(documents: list[dict], min_documents: int = 25, min_score: float = 3.0) -> list[dict]:
    """``[{text, documents, categories, examples}]``, most frequent first."""
    unigrams, grams, categories, examples = Counter(), Counter(), {}, {}
    total = 0
    for document in documents:
        seen = set()
        for sentence in sentences(document):
            # capitalised words are names: they are the entity registry's business
            for run in re.split(r"[^\w\s]|\d|_", sentence):
                words = run.split()
                if words and words[0][:1].isupper() and len(words) > 1 and words[1][:1].islower():
                    words = [words[0].lower(), *words[1:]]  # sentence-initial capital
                segment = []
                for word in words + ["X"]:
                    if word.islower():
                        segment.append(word)
                        continue
                    unigrams.update(segment)
                    total += len(segment)
                    for size in (2, 3, 4):
                        for i in range(len(segment) - size + 1):
                            gram = segment[i:i + size]
                            if gram[0] in STOP or gram[-1] in STOP:
                                continue
                            text = " ".join(gram)
                            if text not in seen:
                                seen.add(text)
                                grams[text] += 1
                                examples.setdefault(text, [])
                                if len(examples[text]) < 3 and text in sentence:
                                    examples[text].append((sentence, document["cluster_id"]))
                    segment = []
        for text in seen:
            categories.setdefault(text, Counter())[document.get("category") or ""] += 1
    kept = {}
    for text, count in grams.items():
        if count < min_documents:
            continue
        words = text.split()
        # how much more often the words meet than chance would put them together
        expected = total * math.prod(unigrams[w] / total for w in words)
        if math.log(count / max(expected, 1e-9)) / (len(words) - 1) >= min_score:
            kept[text] = count
    for text, count in list(kept.items()):  # drop a fragment that lives inside a longer phrase
        words = text.split()
        for size in range(2, len(words)):
            for i in range(len(words) - size + 1):
                part = " ".join(words[i:i + size])
                if part in kept and count >= 0.8 * kept[part]:
                    del kept[part]
    return [{"text": t, "documents": c, "categories": dict(categories[t]), "examples": examples[t]}
            for t, c in sorted(kept.items(), key=lambda item: -item[1])]
