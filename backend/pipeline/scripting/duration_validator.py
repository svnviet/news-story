"""Vietnamese narration duration estimation and word-budget validation."""

import re


class ScriptDurationValidator:
    # Words-per-second is a Vietnamese-speech-rate constant, not a per-template
    # policy -- stays fixed here. target/min/max seconds are the actual
    # length constraint and are owned by the main template's `duration:`
    # block (short-news.yaml), not hardcoded -- see ScriptPlanner.build().
    # These class defaults only apply when no template config is supplied
    # (e.g. direct/standalone use, tests).
    WORDS_PER_SECOND = 2.2
    DEFAULT_TARGET_SECONDS = 60
    DEFAULT_MIN_SECONDS = 35
    DEFAULT_MAX_SECONDS = 120

    def __init__(
        self,
        target_seconds=None,
        min_seconds=None,
        max_seconds=None,
        words_per_second=None,
    ):
        self.target_seconds = (
            self.DEFAULT_TARGET_SECONDS if target_seconds is None else target_seconds
        )
        self.min_seconds = (
            self.DEFAULT_MIN_SECONDS if min_seconds is None else min_seconds
        )
        self.max_seconds = (
            self.DEFAULT_MAX_SECONDS if max_seconds is None else max_seconds
        )
        # Instance override for vimo-ai's actual current TTS speed (see
        # ScriptPlanner._effective_words_per_second) -- shadows the class
        # constant above without touching it, so a fetch failure just falls
        # back to the fixed estimate transparently.
        if words_per_second is not None:
            self.WORDS_PER_SECOND = words_per_second

    @classmethod
    def count_words(cls, script: str) -> int:
        return len(re.findall(r"\b\w+\b", script, flags=re.UNICODE))

    def validate(self, script: str) -> dict:
        word_count = self.count_words(script)
        estimated = round(word_count / self.WORDS_PER_SECOND, 1) if word_count else 0.0
        passed = self.min_seconds <= estimated <= self.max_seconds
        return {
            "target_duration_seconds": self.target_seconds,
            "estimated_duration_seconds": estimated,
            "word_count": word_count,
            "duration_passed": passed,
            "duration_range_seconds": [self.min_seconds, self.max_seconds],
        }
