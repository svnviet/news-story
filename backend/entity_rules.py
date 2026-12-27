"""Context rules for ambiguous words.

    cd backend        # settings load .env; do not source it in the shell
    python entity_rules.py seed                 # first install only
    python entity_rules.py export cases.json --limit 200
    python entity_rules.py label cases.json --reviewer llm
    python entity_rules.py rule-add rules.json
    python entity_rules.py status
    python entity_rules.py disable nga/n2
"""

import argparse
import json
from pathlib import Path

from repositories.context_rule_repository import ContextRuleRepository
from services.context_rule_service import ContextRuleService
from settings.db import get_db


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("seed")
    export = commands.add_parser("export")
    export.add_argument("file")
    export.add_argument("--limit", type=int, default=200)
    label = commands.add_parser("label")
    label.add_argument("file")
    label.add_argument("--reviewer", default="human")
    commands.add_parser("rule-add").add_argument("file")
    commands.add_parser("status")
    commands.add_parser("disable").add_argument("rule")
    args = parser.parse_args(argv)

    repository = ContextRuleRepository(get_db("core"))
    service = ContextRuleService(repository)

    def read(path):
        return json.loads(Path(path).read_text(encoding="utf-8"))

    if args.command == "seed":
        settings = Path(__file__).with_name("settings")
        result = service.seed(read(settings / "context_rules_seed.json"),
                              read(settings / "context_rules_examples.json"))
    elif args.command == "export":
        rows = service.export_review(args.limit)
        Path(args.file).write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
        result = {"exported": len(rows), "file": args.file}
    elif args.command == "label":
        result = service.apply_labels(read(args.file), args.reviewer)
    elif args.command == "rule-add":
        result = service.add_rules(read(args.file))
    elif args.command == "disable":
        repository.update_rule(args.rule, {"status": "disabled"})
        result = service.refresh()
    else:
        rules = [r for w in repository.load()["words"].values() for r in w["rules"]]
        result = {**repository.counts(), "rules": [
            {k: r.get(k) for k in ("id", "sense", "status", "trust", "correct", "wrong")} for r in rules]}
    print(json.dumps(result, ensure_ascii=False, indent=1, default=str))


if __name__ == "__main__":
    main()
