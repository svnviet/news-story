"""CI-ready pytest selector for the documented test profiles."""

import argparse
import subprocess
import sys

STAGES = {
    "source_snapshot",
    "evidence",
    "entity_extraction",
    "entity_linking",
    "action_extraction",
    "fact_grounding",
    "fact_relationships",
}


def marker_expression(profile: str, stage: str | None) -> str:
    if profile in {"pr-fast", "stage-development"}:
        if stage not in STAGES:
            raise ValueError(f"{profile} requires --stage from {sorted(STAGES)}")
        levels = "layer or integration or regression"
        return f"({levels}) and {stage} and not slow"
    if profile == "stage-closure":
        if stage not in STAGES:
            raise ValueError(f"stage-closure requires --stage from {sorted(STAGES)}")
        return f"({stage} or pipeline) and not diagnostic"
    if profile == "nightly":
        return "determinism or diagnostic or slow"
    if profile == "release":
        return "not diagnostic"
    raise ValueError(f"unknown profile {profile}")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "profile",
        choices=("pr-fast", "stage-development", "stage-closure", "nightly", "release"),
    )
    parser.add_argument("--stage", choices=sorted(STAGES))
    parser.add_argument("--collect-only", action="store_true")
    args = parser.parse_args(argv)
    expression = marker_expression(args.profile, args.stage)
    command = [sys.executable, "-m", "pytest", "-q", "-m", expression]
    if args.collect_only:
        command.insert(-2, "--collect-only")
    return subprocess.run(command, check=False).returncode


if __name__ == "__main__":
    raise SystemExit(main())
