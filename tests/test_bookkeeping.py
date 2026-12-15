"""Meaningful guard and arithmetic tests; only stdlib and synthetic fixtures."""

from __future__ import annotations

from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
import hashlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest

# Tests work without installation or package downloads.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from gemma_agent_lab import ValidationError, manifest_files, summarize
from gemma_agent_lab.cli import main, read_json
from gemma_agent_lab.validation import validate_experiment_specs, validate_run_records


def fixture() -> tuple[dict, dict]:
    experiments = {
        "schema_version": 1,
        "experiments": [{
            "experiment_id": "baseline",
            "description": "Synthetic test fixture",
            "seed": 42,
            "training_repositories": ["test/training"],
            "evaluation_groups": {
                "development": {"test/dev": ["task-a", "task-b"]},
                "holdout": {"test/held": ["task-c"]},
            },
        }],
    }
    records = {"schema_version": 1, "records": [
        {"experiment_id": "baseline", "group": "development", "repository": "test/dev",
         "task_id": "task-a", "seed": 42, "resolved": True, "latency_seconds": 2, "tokens": 10},
        {"experiment_id": "baseline", "group": "development", "repository": "test/dev",
         "task_id": "task-b", "seed": 42, "resolved": False, "latency_seconds": 8, "tokens": 30},
        {"experiment_id": "baseline", "group": "holdout", "repository": "test/held",
         "task_id": "task-c", "seed": 42, "resolved": False, "latency_seconds": 9, "tokens": 100},
    ]}
    return experiments, records


def temporary_directory():
    # Keep test artifacts inside the writable project on restricted Windows hosts.
    return tempfile.TemporaryDirectory(prefix="bookkeeping-test-", dir=Path(__file__).parent)


class ValidationTests(unittest.TestCase):
    def test_complete_batch_validates_and_canonicalizes_repository_case(self):
        experiments, records = fixture()
        records["records"][0]["repository"] = "TEST/Dev"
        validated = validate_run_records(records, validate_experiment_specs(experiments))
        self.assertEqual(len(validated), 3)
        self.assertEqual(validated[0].repository, "test/dev")

    def test_training_leakage_and_cross_group_overlap_rejected(self):
        for location in ("training", "holdout"):
            with self.subTest(location=location):
                experiments, _ = fixture()
                spec = experiments["experiments"][0]
                if location == "training":
                    spec["training_repositories"] = ["TEST/Dev"]
                else:
                    spec["evaluation_groups"]["holdout"] = {"TEST/Dev": ["different-task"]}
                with self.assertRaisesRegex(ValidationError, "leakage/overlap"):
                    validate_experiment_specs(experiments)

    def test_case_alias_inside_group_rejected(self):
        experiments, _ = fixture()
        experiments["experiments"][0]["evaluation_groups"]["development"]["TEST/Dev"] = ["new-task"]
        with self.assertRaisesRegex(ValidationError, "leakage/overlap"):
            validate_experiment_specs(experiments)

    def test_duplicate_inventory_task_and_experiment_rejected(self):
        experiments, _ = fixture()
        experiments["experiments"][0]["evaluation_groups"]["development"]["test/dev"].append("task-a")
        with self.assertRaisesRegex(ValidationError, "duplicate task"):
            validate_experiment_specs(experiments)
        experiments, _ = fixture()
        experiments["experiments"].append(deepcopy(experiments["experiments"][0]))
        with self.assertRaisesRegex(ValidationError, "duplicate experiment_id"):
            validate_experiment_specs(experiments)

    def test_missing_and_duplicate_records_rejected(self):
        experiments, records = fixture()
        records["records"].pop()
        with self.assertRaisesRegex(ValidationError, "missing 1 run record"):
            summarize(experiments, records)
        experiments, records = fixture()
        records["records"].append(deepcopy(records["records"][0]))
        with self.assertRaisesRegex(ValidationError, "duplicate run record"):
            summarize(experiments, records)

    def test_missing_field_rejected(self):
        experiments, records = fixture()
        del records["records"][0]["tokens"]
        with self.assertRaisesRegex(ValidationError, "missing fields: tokens"):
            summarize(experiments, records)

    def test_invalid_record_metrics_rejected(self):
        changes = [
            ("resolved", 1), ("resolved", "true"),
            ("latency_seconds", True), ("latency_seconds", -1),
            ("latency_seconds", float("nan")), ("latency_seconds", float("inf")),
            ("latency_seconds", 10**400), ("latency_seconds", "2"),
            ("tokens", -1), ("tokens", 2.5), ("tokens", True), ("tokens", 2**53),
            ("seed", True), ("seed", 999),
        ]
        for key, value in changes:
            with self.subTest(key=key, value=str(value)[:30]):
                experiments, records = fixture()
                records["records"][0][key] = value
                with self.assertRaises(ValidationError):
                    summarize(experiments, records)

    def test_wrong_group_unknown_task_or_experiment_rejected(self):
        for key, value in [("group", "holdout"), ("group", "unknown"),
                           ("task_id", "new-task"), ("experiment_id", "unknown")]:
            with self.subTest(key=key, value=value):
                experiments, records = fixture()
                records["records"][0][key] = value
                with self.assertRaises(ValidationError):
                    summarize(experiments, records)

    def test_ambiguous_repository_ids_rejected(self):
        for repository in ["https://example.com/test/dev", "test/dev.git", "../test/dev", "test\\dev", " test/dev "]:
            with self.subTest(repository=repository):
                experiments, records = fixture()
                records["records"][0]["repository"] = repository
                with self.assertRaises(ValidationError):
                    summarize(experiments, records)

    def test_empty_records_unknown_fields_and_boolean_version_rejected(self):
        experiments, records = fixture()
        records["records"] = []
        with self.assertRaises(ValidationError):
            summarize(experiments, records)
        experiments, records = fixture()
        records["records"][0]["status"] = "skipped"
        with self.assertRaisesRegex(ValidationError, "unknown fields"):
            summarize(experiments, records)
        experiments, records = fixture()
        experiments["schema_version"] = True
        with self.assertRaisesRegex(ValidationError, "schema_version"):
            summarize(experiments, records)


class SummaryTests(unittest.TestCase):
    def test_groups_are_separate_and_failures_remain_in_denominator(self):
        experiments, records = fixture()
        result = summarize(experiments, records)
        groups = {item["group"]: item for item in result["experiments"][0]["groups"]}
        self.assertEqual(groups["development"], {
            "group": "development", "repositories": ["test/dev"], "task_count": 2,
            "resolved_count": 1, "resolved_rate": 0.5, "mean_latency_seconds": 5,
            "mean_tokens": 20,
        })
        self.assertEqual(groups["holdout"]["resolved_rate"], 0)
        self.assertEqual(groups["holdout"]["mean_tokens"], 100)

    def test_order_does_not_change_summary(self):
        experiments, records = fixture()
        expected = summarize(experiments, records)
        records["records"].reverse()
        self.assertEqual(summarize(experiments, records), expected)


class ManifestTests(unittest.TestCase):
    def test_hashes_known_bytes_and_outputs_only_sorted_relative_metadata(self):
        with temporary_directory() as directory:
            root = Path(directory)
            (root / "z.txt").write_bytes(b"abc")
            (root / "a.txt").write_bytes(b"")
            manifest = manifest_files(root, ["z.txt", "a.txt"])
            self.assertEqual(manifest, {
                "schema_version": 1, "algorithm": "sha256", "files": [
                    {"path": "a.txt", "size_bytes": 0, "sha256": hashlib.sha256(b"").hexdigest()},
                    {"path": "z.txt", "size_bytes": 3, "sha256": hashlib.sha256(b"abc").hexdigest()},
                ],
            })
            self.assertNotIn(str(root), json.dumps(manifest))

    def test_content_change_changes_digest(self):
        with temporary_directory() as directory:
            root = Path(directory)
            (root / "data.txt").write_bytes(b"abc")
            first = manifest_files(root, ["data.txt"])
            (root / "data.txt").write_bytes(b"def")
            second = manifest_files(root, ["data.txt"])
            self.assertNotEqual(first["files"][0]["sha256"], second["files"][0]["sha256"])

    def test_escaping_hidden_and_sensitive_paths_rejected(self):
        with temporary_directory() as directory:
            root = Path(directory)
            for unsafe in ["../outside", root / "absolute.txt", ".env", ".git/config", "kaggle.json", "private.key"]:
                with self.subTest(path=unsafe):
                    with self.assertRaises(ValidationError):
                        manifest_files(root, [unsafe])
            if sys.platform == "win32":
                for unsafe in ["C:relative.txt", "\\rooted.txt"]:
                    with self.subTest(path=unsafe):
                        with self.assertRaises(ValidationError):
                            manifest_files(root, [unsafe])

    def test_empty_duplicate_and_directory_inputs_rejected(self):
        with temporary_directory() as directory:
            root = Path(directory)
            (root / "data.txt").write_bytes(b"content")
            (root / "folder").mkdir()
            for paths in [[], ["data.txt", "data.txt"], ["folder"]]:
                with self.subTest(paths=paths):
                    with self.assertRaises(ValidationError):
                        manifest_files(root, paths)


class CLITests(unittest.TestCase):
    def test_duplicate_json_keys_and_nonstandard_numbers_rejected(self):
        with temporary_directory() as directory:
            path = Path(directory) / "invalid.json"
            for raw in ['{"schema_version": 1, "schema_version": 2}', '{"value": NaN}', '{"value": Infinity}']:
                with self.subTest(raw=raw):
                    path.write_text(raw, encoding="utf-8")
                    with self.assertRaises(ValidationError):
                        read_json(path)

    def test_cli_summary_and_validation_error(self):
        with temporary_directory() as directory:
            root = Path(directory)
            experiments, records = fixture()
            specs_path, records_path = root / "specs.json", root / "records.json"
            specs_path.write_text(json.dumps(experiments), encoding="utf-8")
            records_path.write_text(json.dumps(records), encoding="utf-8")
            output = io.StringIO()
            with redirect_stdout(output):
                code = main(["summary", "--experiments", str(specs_path), "--records", str(records_path)])
            self.assertEqual(code, 0)
            self.assertEqual(json.loads(output.getvalue())["experiments"][0]["groups"][0]["resolved_rate"], 0.5)
            records["records"].pop()
            records_path.write_text(json.dumps(records), encoding="utf-8")
            errors = io.StringIO()
            with redirect_stderr(errors):
                code = main(["validate", "--experiments", str(specs_path), "--records", str(records_path)])
            self.assertEqual(code, 2)
            self.assertIn("missing 1 run record", errors.getvalue())


if __name__ == "__main__":
    unittest.main()
