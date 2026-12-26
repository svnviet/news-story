"""Where does the word that starts here end?

Vietnamese names of bodies capitalise only the first syllable of each word
("Trung tâm Dữ liệu quốc gia", "Cục Văn thư"), so a span that stops at the
last capital letter cuts a word in half. The segmenter reads the sentence and
knows that "Dữ liệu" is one word, but that "Việt Trung | thành lập" is two.
"""

import logging
import unicodedata
from functools import lru_cache

logger = logging.getLogger(__name__)


@lru_cache(maxsize=512)
def _word_ends(text: str) -> dict[int, int]:
    """start offset of every syllable -> end offset of the word it belongs to."""
    from underthesea import word_tokenize

    ends, cursor = {}, 0
    try:
        words = word_tokenize(text)
    except Exception:
        logger.exception("word segmentation failed")
        return ends
    for word in words:
        start = text.find(unicodedata.normalize("NFC", word), cursor)
        if start < 0:
            continue
        cursor = start + len(word)
        offset = start
        for syllable in word.split(" "):
            ends[offset] = cursor
            offset += len(syllable) + 1
    return ends


def word_end(text: str, syllable_start: int, syllable_end: int) -> int:
    """End of the word containing the syllable, extended only over lower-case
    syllables: "Dữ" -> end of "Dữ liệu"; "Việt" in "Việt Nam" is left alone."""
    end = _word_ends(text).get(syllable_start, syllable_end)
    rest = text[syllable_end:end]
    return end if rest.strip() and rest == rest.lower() else syllable_end
