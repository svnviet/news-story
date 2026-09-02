"""Duplicated from sync/extract_normalizer/vietnamese_keywords.py -- kept as
a separate copy rather than a shared import so story_intelligence has no
runtime dependency on sync/ (see story_intelligence/CLAUDE.md and
planning/repo-split-plan.md §4 item 2). Keep both copies in sync manually
if the extraction logic changes; they're expected to diverge once
story_intelligence becomes a separate repo.
"""

import logging
import re
import unicodedata
from functools import lru_cache
from typing import Any, List, Optional

try:
    from keybert import KeyBERT
except ImportError:
    KeyBERT = None

try:
    from underthesea import word_tokenize
except ImportError:
    word_tokenize = None


class VietnameseKeywordExtractor:
    """
    High-performance Vietnamese keyword extractor using KeyBERT + underthesea.
    - Automatically handles model loading, tokenization, and chunking.
    - Optimized for long texts and production-scale crawling.
    """

    DEFAULT_STOPWORDS = {
        "à",
        "á",
        "ạ",
        "ả",
        "ã",
        "â",
        "ầ",
        "ấ",
        "ậ",
        "ẩ",
        "ẫ",
        "ă",
        "ằ",
        "ắ",
        "ặ",
        "ẳ",
        "ẵ",
        "ý",
        "y",
        "i",
        "bị",
        "bởi",
        "cả",
        "các",
        "cái",
        "cách",
        "chẳng",
        "chỉ",
        "chi",
        "cho",
        "chúng",
        "chưa",
        "chuyện",
        "có",
        "cũng",
        "của",
        "cuộc",
        "cần",
        "cứ",
        "đã",
        "đang",
        "được",
        "đến",
        "để",
        "điều",
        "đâu",
        "đều",
        "dù",
        "gì",
        "khiến",
        "khi",
        "không",
        "là",
        "làm",
        "lại",
        "lần",
        "lên",
        "lúc",
        "mà",
        "mọi",
        "một",
        "này",
        "nơi",
        "ông",
        "nên",
        "nếu",
        "như",
        "nhưng",
        "nữa",
        "phải",
        "qua",
        "ra",
        "rồi",
        "sẽ",
        "so",
        "sự",
        "tại",
        "theo",
        "thì",
        "và",
        "vẫn",
        "vào",
        "về",
        "với",
        "vừa",
        "hơn",
        "trong",
        "trên",
        "dưới",
        "trước",
        "sau",
        "đây",
        "đó",
        "từ",
        "tên",
        "trúng",
        "tuần",
        "tới",
        "kia",
        "nọ",
        "ấy",
        "việc",
        "quanh",
        "ta",
        "họ",
    }

    def __init__(
        self,
        model_name: str = "keepitreal/vietnamese-sbert",
        fallback_model: str = "sentence-transformers/paraphrase-MiniLM-L6-v2",
        top_n: int = 8,
        nr_candidates: int = 30,
        chunk_size: int = 2000,
        diversity: float = 0.7,
        stopwords: Optional[set] = None,
    ):
        self.model_name = model_name
        self.fallback_model = fallback_model
        self.top_n = top_n
        self.nr_candidates = nr_candidates
        self.chunk_size = chunk_size
        self.diversity = diversity
        self.stopwords = stopwords or self.DEFAULT_STOPWORDS
        self._model = self._load_model()

    # -------------------------------------------------------------------------
    # Model management
    # -------------------------------------------------------------------------
    @staticmethod
    @lru_cache(maxsize=1)
    def _cached_model(name: str) -> Optional[Any]:
        """Cache the model globally."""
        if KeyBERT is None:
            return None
        try:
            logging.info(f"Loading KeyBERT model: {name}")
            return KeyBERT(model=name)
        except Exception as e:
            logging.error(f"Failed to load model {name}: {e}")
            return None

    def _load_model(self) -> Optional[Any]:
        """Load main model with fallback."""
        if KeyBERT is None:
            logging.info("KeyBERT is unavailable; using Underthesea phrase ranking.")
            return None
        model = self._cached_model(self.model_name)
        if not model:
            logging.warning(f"Falling back to smaller model: {self.fallback_model}")
            model = self._cached_model(self.fallback_model)
        if not model:
            logging.error("❌ Could not load any KeyBERT model.")
        return model

    # -------------------------------------------------------------------------
    # Text preprocessing
    # -------------------------------------------------------------------------
    @staticmethod
    def normalize_text(text: str) -> str:
        """Clean punctuation, normalize accents, and unify spacing."""
        text = unicodedata.normalize("NFC", text)
        text = re.sub(r"[\r\n]+", " ", text)
        text = re.sub(
            r"[^\w\s.!?;:áàảãạăắằẳẵặâấầẩẫậéèẻẽẹêếềểễệíìỉĩịóòỏõọôốồổỗộơớờởỡợ"
            r"úùủũụưứừửữựýỳỷỹỵđĐ]",
            " ",
            text,
        )
        return re.sub(r"\s+", " ", text).strip().lower()

    def is_meaningful_phrase(self, phrase: str) -> bool:
        """Return True if phrase has ≥1 non-stopword."""
        words = phrase.lower().split()
        if not words or (len(words) == 1 and (len(words[0]) < 2 or words[0].isdigit())):
            return False
        return any(w not in self.stopwords for w in words)

    @staticmethod
    def chunk_text(text: str, size: int):
        """Yield safe chunks of text."""
        for i in range(0, len(text), size):
            yield text[i : i + size]

    # -------------------------------------------------------------------------
    # Keyword extraction
    # -------------------------------------------------------------------------
    def extract(self, text: str) -> List[str]:
        """
        Extract Vietnamese keywords/phrases from text.
        Returns a clean list of unique, title-cased phrases.
        """
        text = self.normalize_text(text)
        if not text:
            return []

        if not self._model:
            return self._fallback_extract(text)

        if word_tokenize:
            try:
                text = word_tokenize(text, format="text")
            except Exception as e:
                logging.warning(f"Tokenization failed: {e}")

        results = []
        for chunk in self.chunk_text(text, self.chunk_size):
            try:
                keywords = self._model.extract_keywords(
                    chunk,
                    keyphrase_ngram_range=(2, 3),
                    use_mmr=True,
                    diversity=self.diversity,
                    nr_candidates=self.nr_candidates,
                    top_n=self.top_n * 2,
                )
                for phrase, _ in keywords:
                    phrase = phrase.replace("_", " ").strip()
                    if self.is_meaningful_phrase(phrase):
                        results.append(phrase.title())
            except Exception as e:
                logging.error(f"Keyword extraction failed: {e}")

        # Deduplicate while preserving order
        seen = set()
        final_keywords = []
        for kw in results:
            if kw not in seen:
                seen.add(kw)
                final_keywords.append(kw)

        return final_keywords[: self.top_n]

    def _fallback_extract(self, text: str) -> List[str]:
        """Rank Vietnamese 1–3 token phrases without an embedding model."""
        if not word_tokenize:
            return []
        scores = {}
        occurrences = {}
        sentence_occurrences = {}
        first_seen = {}
        position = 0
        for sentence_index, sentence in enumerate(re.split(r"[.!?;:\n]+", text)):
            tokens = [
                token.strip() for token in word_tokenize(sentence) if token.strip()
            ]
            for size in (1, 2, 3):
                for index in range(len(tokens) - size + 1):
                    phrase = (
                        " ".join(tokens[index : index + size]).replace("_", " ").strip()
                    )
                    words = phrase.lower().split()
                    if (
                        not self.is_meaningful_phrase(phrase)
                        or words[0].isdigit()
                        or all(word in self.stopwords for word in words)
                    ):
                        continue
                    key = phrase.casefold()
                    # Underthesea already joins compounds such as "Hội nghị".
                    # Prefer those complete lexical units, then adjacent
                    # two-token phrases; avoid oversized headline fragments.
                    scores[key] = scores.get(key, 0) + {1: 30, 2: 20, 3: 10}[size]
                    occurrences[key] = occurrences.get(key, 0) + 1
                    sentence_occurrences.setdefault(key, set()).add(sentence_index)
                    first_seen.setdefault(key, position)
                    position += 1
        ordered = sorted(
            scores, key=lambda key: (-scores[key], first_seen[key], -len(key.split()))
        )
        selected = []
        for key in ordered:
            words = key.split()
            if len(words) == 1:
                if len(sentence_occurrences[key]) < 2:
                    continue
                overridden = any(
                    key in phrase.split() and occurrences[phrase] >= occurrences[key]
                    for phrase in scores
                    if len(phrase.split()) > 1
                )
                if overridden:
                    continue
            selected.append(key)
            if len(selected) == self.top_n:
                break
        return [self._display_phrase(key) for key in selected]

    @staticmethod
    def _display_phrase(phrase: str) -> str:
        return " ".join(
            (
                word.upper()
                if re.fullmatch(r"[ivxlcdm]+", word, re.I)
                else word.capitalize()
            )
            for word in phrase.split()
        )
