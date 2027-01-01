import hashlib
import re

from domain.evidence import EvidenceUnit

EVIDENCE_BUILDER_VERSION = "sentence-extractor-v4"

_PARAGRAPH_BOUNDARY = re.compile(r"\n+")
_SENTENCE_BOUNDARY = re.compile(r"(?<=[.!?])\s+")
_WORD = re.compile(r"\S+")
_CHUNK_STRIDE, _CHUNK_WINDOW, _MIN_WORDS, _MAX_UNITS = 80, 100, 4, 80


class EvidenceUnitBuilder:
    """Segments article text into offset-addressable EvidenceUnit records.

    This is deliberately independent from EntityExtractor's regex rules --
    Phase 1 only added infrastructure, it did not change existing extraction
    behavior at the time.
    Callers must pass sections in the same order/content ArticleExtractionService
    hashes into `input.input_hash` (title, summary, body-lead) so offsets stay
    valid against that same stable text.
    """

    def build(
        self,
        *,
        source_item_id,
        sections: list[tuple[str, str]],
        article_extraction_id=None,
        cluster_id: str | None = None,
        extractor_version: str = EVIDENCE_BUILDER_VERSION,
        max_units: int | None = _MAX_UNITS,
    ) -> list[EvidenceUnit]:
        present = [(name, text) for name, text in sections if text]
        article_text = "\n".join(text for _, text in present)
        article_content_hash = self._content_hash(article_text)
        units: list[EvidenceUnit] = []
        cursor = 0
        for index, (section, text) in enumerate(present):
            if index > 0:
                cursor += 1  # the "\n" joiner "\n".join(...) inserts between sections
            section_start = cursor
            paragraph_index = 0
            for p_start, p_end in self._paragraph_spans(text):
                sentence_index = 0
                for sentence_index, (rel_start, rel_end) in enumerate(
                    self._sentence_spans(text[p_start:p_end])
                ):
                    sentence_text = text[p_start + rel_start : p_start + rel_end]
                    for chunk_index, (chunk_text, chunk_start, chunk_end) in enumerate(
                        self._chunk_if_long(sentence_text)
                    ):
                        if not self._is_meaningful(chunk_text):
                            continue
                        start = section_start + p_start + rel_start + chunk_start
                        end = section_start + p_start + rel_start + chunk_end
                        units.append(
                            EvidenceUnit(
                                evidence_id=self._evidence_id(
                                    source_item_id,
                                    extractor_version,
                                    start,
                                    end,
                                    chunk_text,
                                ),
                                source_item_id=source_item_id,
                                article_extraction_id=article_extraction_id,
                                cluster_id=cluster_id,
                                section=section,
                                paragraph_index=paragraph_index,
                                sentence_index=sentence_index,
                                chunk_index=chunk_index,
                                text=chunk_text,
                                start_offset=start,
                                end_offset=end,
                                content_hash=self._content_hash(chunk_text),
                                article_content_hash=article_content_hash,
                                extractor_version=extractor_version,
                            )
                        )
                paragraph_index += 1
            cursor = section_start + len(text)
        units = units[:max_units]  # None keeps every sentence
        self._chain(units)
        return units

    @staticmethod
    def _paragraph_spans(text: str) -> list[tuple[int, int]]:
        spans, cursor = [], 0
        for match in _PARAGRAPH_BOUNDARY.finditer(text):
            if match.start() > cursor:
                spans.append((cursor, match.start()))
            cursor = match.end()
        if cursor < len(text):
            spans.append((cursor, len(text)))
        return spans

    @staticmethod
    def _sentence_spans(text: str) -> list[tuple[int, int]]:
        spans, cursor = [], 0
        for match in _SENTENCE_BOUNDARY.finditer(text):
            if match.start() > cursor:
                spans.append((cursor, match.start()))
            cursor = match.end()
        if cursor < len(text):
            spans.append((cursor, len(text)))
        return spans

    @classmethod
    def _chunk_if_long(cls, sentence: str) -> list[tuple[str, int, int]]:
        # Trim surrounding whitespace but keep offsets aligned to the trimmed text,
        # so `text[start:end] == unit.text` always holds for the caller's original string.
        stripped = sentence.strip()
        if not stripped:
            return []
        lead = len(sentence) - len(sentence.lstrip())
        if len(stripped.split()) <= 120:
            return [(stripped, lead, lead + len(stripped))]
        words = list(_WORD.finditer(sentence))
        chunks = []
        for start_index in range(0, len(words), _CHUNK_STRIDE):
            window = words[start_index : start_index + _CHUNK_WINDOW]
            if not window:
                break
            chunk_start, chunk_end = window[0].start(), window[-1].end()
            chunks.append((sentence[chunk_start:chunk_end], chunk_start, chunk_end))
            if start_index + _CHUNK_WINDOW >= len(words):
                break
        return chunks

    @staticmethod
    def _is_meaningful(text: str) -> bool:
        if len(text.split()) < _MIN_WORDS:
            return False
        lowered = text.casefold().strip()
        hard_markers = ("click", "bấm vào", "tải app", "quảng cáo", "liên hệ quảng cáo")
        if any(marker in lowered for marker in hard_markers):
            return False
        navigation_markers = ("xem thêm", "đọc thêm", "đăng ký")
        return not (len(text.split()) <= 20 and lowered.startswith(navigation_markers))

    @staticmethod
    def _evidence_id(
        source_item_id, extractor_version: str, start: int, end: int, text: str
    ) -> str:
        digest = hashlib.sha256(
            f"{source_item_id}|{extractor_version}|{start}|{end}|{text}".encode()
        ).hexdigest()
        return f"ev_{digest[:24]}"

    @staticmethod
    def _content_hash(text: str) -> str:
        return f"sha256:{hashlib.sha256(text.encode()).hexdigest()}"

    @staticmethod
    def _chain(units: list[EvidenceUnit]) -> None:
        for index, unit in enumerate(units):
            unit.previous_evidence_id = (
                units[index - 1].evidence_id if index > 0 else None
            )
            unit.next_evidence_id = (
                units[index + 1].evidence_id if index + 1 < len(units) else None
            )
