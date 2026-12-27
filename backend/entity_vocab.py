"""Entity dictionary upkeep and the weekly quality check.

    cd backend        # settings load .env; do not source it in the shell
    python entity_vocab.py seed
    python entity_vocab.py mine --days 7
    python entity_vocab.py mine-stored --min-count 5    # names already stored in the database
    python entity_vocab.py review-export review.json
    python entity_vocab.py review-apply review.json --reviewer llm
    python entity_vocab.py report --days 7 --sample 40 --out sample.json
    python entity_vocab.py score sample.json --reviewer llm
    python entity_vocab.py errors errors.json
    python entity_vocab.py corpus-sample corpus.json --count 100
    python entity_vocab.py corpus-label corpus.json --reviewer llm
    python entity_vocab.py evaluate
    python entity_vocab.py backfill --days 7            # dry run; --apply writes
"""

import argparse
import json
import logging

from pipeline.entity import vocabulary
from pipeline.entity.vocabulary import Vocabulary
from pipeline.features import ArticleExtractionService
from repositories.entity_corpus_repository import EntityCorpusRepository
from repositories.entity_dictionary_repository import EntityDictionaryRepository
from services.entity_corpus_service import EntityCorpusService
from services.entity_quality_service import EntityQualityService
from settings.db import get_db


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("seed")
    mine = commands.add_parser("mine")
    mine.add_argument("--days", type=int, default=7)
    mine.add_argument("--min-count", type=int, default=8)
    stored = commands.add_parser("mine-stored")
    stored.add_argument("--min-count", type=int, default=5)
    export = commands.add_parser("review-export")
    export.add_argument("file")
    export.add_argument("--limit", type=int, default=200)
    apply_review = commands.add_parser("review-apply")
    apply_review.add_argument("file")
    apply_review.add_argument("--reviewer", default="human")
    report = commands.add_parser("report")
    report.add_argument("--days", type=int, default=7)
    report.add_argument("--sample", type=int, default=40)
    report.add_argument("--out", default="sample.json")
    score = commands.add_parser("score")
    score.add_argument("file")
    score.add_argument("--reviewer", default="human")
    errors = commands.add_parser("errors")
    errors.add_argument("file")
    errors.add_argument("--limit", type=int, default=200)
    corpus_sample = commands.add_parser("corpus-sample")
    corpus_sample.add_argument("file")
    corpus_sample.add_argument("--count", type=int, default=100)
    corpus_label = commands.add_parser("corpus-label")
    corpus_label.add_argument("file")
    corpus_label.add_argument("--reviewer", default="human")
    evaluate = commands.add_parser("evaluate")
    evaluate.add_argument("--split", choices=("test", "train", "all"), default="test")
    backfill = commands.add_parser("backfill")
    backfill.add_argument("--days", type=int, default=7)
    backfill.add_argument("--apply", action="store_true")
    args = parser.parse_args(argv)

    logging.getLogger().setLevel(logging.WARNING)
    db = get_db("core")
    dictionary = EntityDictionaryRepository(db)
    service = EntityQualityService(dictionary, db.story_clusters, db.source_items,
                                   db.cluster_memberships, db.fact_sheets)

    def read(path):
        with open(path, encoding="utf-8") as handle:
            return json.load(handle)

    def write(path, data):
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False, indent=1, default=str)

    if args.command == "seed":
        result = {"new": service.seed()}
    elif args.command == "mine":
        result = service.mine(args.days, args.min_count)
    elif args.command == "mine-stored":
        result = service.mine_stored(db.article_extractions, args.min_count)
    elif args.command == "review-export":
        rows = service.export_review(args.limit)
        write(args.file, rows)
        result = {"exported": len(rows), "file": args.file}
    elif args.command == "review-apply":
        result = service.apply_review(read(args.file), args.reviewer)
    elif args.command == "report":
        result, sample = service.report(args.days, args.sample)
        write(args.out, sample)
        result["sample_file"] = args.out
    elif args.command in ("corpus-sample", "corpus-label", "evaluate"):
        extractor = ArticleExtractionService(db)
        vocabulary.configure(dictionary.reviewed)
        corpus = EntityCorpusService(EntityCorpusRepository(db), db.article_extractions, extractor._entities)
        if args.command == "corpus-sample":
            added = corpus.sample(args.count)
            rows = corpus.export(args.count)
            write(args.file, rows)
            result = {"added": added, "to_label": len(rows), "file": args.file}
        elif args.command == "corpus-label":
            result = corpus.apply_labels(read(args.file), args.reviewer)
        else:
            result = corpus.evaluate(None if args.split == "all" else args.split)
        result["corpus"] = corpus.corpus.counts()
    elif args.command == "errors":
        rows = dictionary.wrong_cases(args.limit)
        write(args.file, rows)
        result = {"exported": len(rows), "file": args.file}
    elif args.command == "score":
        result = service.score(read(args.file), args.reviewer)
    else:
        result = service.backfill(args.days, Vocabulary(dictionary.reviewed()), args.apply)
    print(json.dumps(result, ensure_ascii=False, indent=1, default=str))


if __name__ == "__main__":
    main()
