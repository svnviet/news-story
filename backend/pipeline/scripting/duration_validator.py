"""Vietnamese narration duration estimation and word-budget validation."""

import re


class ScriptDurationValidator:
    TARGET_SECONDS = 60
    MIN_SECONDS = 50
    MAX_SECONDS = 70
    WORDS_PER_SECOND = 2.2

    @classmethod
    def count_words(cls, script: str) -> int:
        return len(re.findall(r"\b\w+\b", script, flags=re.UNICODE))

    def validate(self, script: str) -> dict:
        word_count = self.count_words(script)
        estimated = round(word_count / self.WORDS_PER_SECOND, 1) if word_count else 0.0
        passed = self.MIN_SECONDS <= estimated <= self.MAX_SECONDS
        return {
            "target_duration_seconds": self.TARGET_SECONDS,
            "estimated_duration_seconds": estimated,
            "word_count": word_count,
            "duration_passed": passed,
            "duration_range_seconds": [self.MIN_SECONDS, self.MAX_SECONDS],
        }
