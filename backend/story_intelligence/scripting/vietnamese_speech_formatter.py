"""Turn display-oriented Vietnamese text into predictable TTS narration."""

import re


class VietnameseSpeechFormatter:
    """Apply conservative, meaning-preserving changes before speech synthesis."""

    ABBREVIATIONS = {
        "UBND": "Ủy ban nhân dân",
        "HĐND": "Hội đồng nhân dân",
        "TP.HCM": "Thành phố Hồ Chí Minh",
        "TP HCM": "Thành phố Hồ Chí Minh",
        "CSGT": "cảnh sát giao thông",
        "PCCC": "phòng cháy chữa cháy",
    }

    @classmethod
    def format(cls, text: str) -> str:
        output = str(text or "")
        for abbreviation, spoken in cls.ABBREVIATIONS.items():
            output = re.sub(rf"(?<!\w){re.escape(abbreviation)}(?!\w)", spoken, output, flags=re.IGNORECASE)
        output = re.sub(r"(?<=\d)\s*%", " phần trăm", output)
        output = re.sub(r"(?<=\d)\s*km/h\b", " ki-lô-mét một giờ", output, flags=re.IGNORECASE)
        output = re.sub(r"(?<=\d)\s*km\b", " ki-lô-mét", output, flags=re.IGNORECASE)
        output = re.sub(r"\s*[:;]\s*", ", ", output)
        output = re.sub(r"\s+([,.!?])", r"\1", output)
        output = re.sub(r"([,.!?])(?=\S)", r"\1 ", output)
        output = re.sub(r"\s+", " ", output).strip()
        return output[:1].upper() + output[1:] if output else ""
