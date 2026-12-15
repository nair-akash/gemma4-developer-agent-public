"""Local-only command line interface. JSON is written to stdout; errors to stderr."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

from .provenance import manifest_files
from .summary import summarize
from .validation import ValidationError, validate_experiment_specs, validate_run_records


def _unique_object(pairs: list[tuple[str, object]]) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValidationError(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def _reject_constant(value: str) -> None:
    raise ValidationError(f"invalid JSON numeric constant: {value}")


def read_json(path: str | Path) -> object:
    with Path(path).open("r", encoding="utf-8-sig") as source:
        return json.load(source, object_pairs_hook=_unique_object, parse_constant=_reject_constant)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Baseline local code-agent research bookkeeping (not a competition harness).")
    subparsers = parser.add_subparsers(dest="command", required=True)
    validate = subparsers.add_parser("validate", help="validate specs and optionally a complete run batch")
    validate.add_argument("--experiments", required=True)
    validate.add_argument("--records")
    summary = subparsers.add_parser("summary", help="summarize a complete, repository-disjoint run batch")
    summary.add_argument("--experiments", required=True)
    summary.add_argument("--records", required=True)
    manifest = subparsers.add_parser("manifest", help="hash explicit relative files; output metadata only")
    manifest.add_argument("--root", default=".")
    manifest.add_argument("files", nargs="+")
    args = parser.parse_args(argv)
    try:
        if args.command == "manifest":
            result = manifest_files(args.root, args.files)
        elif args.command == "summary":
            result = summarize(read_json(args.experiments), read_json(args.records))
        else:
            specs = validate_experiment_specs(read_json(args.experiments))
            result = {"valid": True, "experiment_count": len(specs)}
            if args.records:
                records = validate_run_records(read_json(args.records), specs)
                result["record_count"] = len(records)
        print(json.dumps(result, indent=2, sort_keys=True, allow_nan=False))
        return 0
    except (ValidationError, OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
