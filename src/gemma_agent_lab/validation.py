"""Strict, small schemas for complete local evaluation batches."""

from __future__ import annotations

from dataclasses import dataclass
import math
import re
from typing import Any


class ValidationError(ValueError):
    """The supplied research document cannot be interpreted safely."""


@dataclass(frozen=True)
class ExperimentSpec:
    experiment_id: str
    description: str
    seed: int
    training_repositories: frozenset[str]
    # Group -> expected (repository, task ID) pairs. Repository IDs are canonical.
    evaluation_groups: dict[str, frozenset[tuple[str, str]]]


@dataclass(frozen=True)
class RunRecord:
    experiment_id: str
    group: str
    repository: str
    task_id: str
    seed: int
    resolved: bool
    latency_seconds: float
    tokens: int


_REPOSITORY = re.compile(r"[a-z0-9][a-z0-9_.-]*/[a-z0-9][a-z0-9_.-]*", re.IGNORECASE)
_LABEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*")


def _object(value: Any, where: str, required: set[str], optional: set[str] | None = None) -> dict:
    if not isinstance(value, dict):
        raise ValidationError(f"{where}: expected an object")
    missing = required - value.keys()
    unknown = value.keys() - required - (optional or set())
    if missing:
        raise ValidationError(f"{where}: missing fields: {', '.join(sorted(missing))}")
    if unknown:
        raise ValidationError(f"{where}: unknown fields: {', '.join(sorted(unknown))}")
    return value


def _text(value: Any, where: str, *, label: bool = False) -> str:
    if not isinstance(value, str) or not value.strip() or value != value.strip():
        raise ValidationError(f"{where}: expected a nonempty string without surrounding whitespace")
    if label and not _LABEL.fullmatch(value):
        raise ValidationError(f"{where}: use letters, digits, periods, underscores, or hyphens")
    return value


def _integer(value: Any, where: str) -> int:
    if type(value) is not int or value < 0:
        raise ValidationError(f"{where}: expected a nonnegative integer")
    return value


def canonical_repository(value: Any, where: str) -> str:
    """Require an unambiguous namespace/repository ID, never a URL or checkout path."""
    value = _text(value, where)
    if not _REPOSITORY.fullmatch(value) or value.lower().endswith(".git"):
        raise ValidationError(f"{where}: expected namespace/repository (without URL or .git suffix)")
    return value.lower()


def _version(value: Any) -> None:
    if type(value) is not int or value != 1:
        raise ValidationError("schema_version: expected integer 1")


def validate_experiment_specs(document: Any) -> dict[str, ExperimentSpec]:
    """Validate task inventories and prohibit train/evaluation or cross-group repo overlap."""
    document = _object(document, "experiments document", {"schema_version", "experiments"})
    _version(document["schema_version"])
    experiments = document["experiments"]
    if not isinstance(experiments, list) or not experiments:
        raise ValidationError("experiments: expected a nonempty array")
    result: dict[str, ExperimentSpec] = {}
    for index, raw in enumerate(experiments):
        where = f"experiments[{index}]"
        raw = _object(raw, where, {
            "experiment_id", "description", "seed", "training_repositories", "evaluation_groups",
        }, {"notes"})
        experiment_id = _text(raw["experiment_id"], f"{where}.experiment_id", label=True)
        if experiment_id in result:
            raise ValidationError(f"duplicate experiment_id: {experiment_id}")
        description = _text(raw["description"], f"{where}.description")
        seed = _integer(raw["seed"], f"{where}.seed")
        if "notes" in raw:
            _text(raw["notes"], f"{where}.notes")
        training = raw["training_repositories"]
        if not isinstance(training, list):
            raise ValidationError(f"{where}.training_repositories: expected an array")
        training_ids = [canonical_repository(repo, f"{where}.training_repositories") for repo in training]
        if len(training_ids) != len(set(training_ids)):
            raise ValidationError(f"{where}: duplicate training repository")
        owners = {repo: "training" for repo in training_ids}
        groups = raw["evaluation_groups"]
        if not isinstance(groups, dict) or not groups:
            raise ValidationError(f"{where}.evaluation_groups: expected a nonempty object")
        expected_groups: dict[str, frozenset[tuple[str, str]]] = {}
        for group, inventory in groups.items():
            _text(group, f"{where}.evaluation_groups key", label=True)
            if not isinstance(inventory, dict) or not inventory:
                raise ValidationError(f"{where}.{group}: expected a nonempty repository/task inventory")
            tasks: set[tuple[str, str]] = set()
            for raw_repo, task_ids in inventory.items():
                repo = canonical_repository(raw_repo, f"{where}.{group} repository")
                if repo in owners:
                    raise ValidationError(
                        f"{where}: repository leakage/overlap: {repo} appears in {owners[repo]} and {group}"
                    )
                owners[repo] = group
                if not isinstance(task_ids, list) or not task_ids:
                    raise ValidationError(f"{where}.{group}.{repo}: expected a nonempty task array")
                for task_id in task_ids:
                    task_id = _text(task_id, f"{where}.{group}.{repo} task ID")
                    key = (repo, task_id)
                    if key in tasks:
                        raise ValidationError(f"{where}.{group}: duplicate task: {repo}/{task_id}")
                    tasks.add(key)
            expected_groups[group] = frozenset(tasks)
        result[experiment_id] = ExperimentSpec(
            experiment_id, description, seed, frozenset(training_ids), expected_groups,
        )
    return result


def validate_run_records(document: Any, specs: dict[str, ExperimentSpec]) -> tuple[RunRecord, ...]:
    """Require exactly one measured record for every declared evaluation task.

    Failed tasks remain in the denominator: resolved=false is a complete record.
    An unfinished batch cannot produce an apparently complete summary.
    """
    document = _object(document, "records document", {"schema_version", "records"})
    _version(document["schema_version"])
    if not specs:
        raise ValidationError("at least one validated experiment spec is required")
    records = document["records"]
    if not isinstance(records, list) or not records:
        raise ValidationError("records: expected a nonempty array")
    result: list[RunRecord] = []
    seen: set[tuple[str, str, str, str]] = set()
    for index, raw in enumerate(records):
        where = f"records[{index}]"
        raw = _object(raw, where, {
            "experiment_id", "group", "repository", "task_id", "seed", "resolved",
            "latency_seconds", "tokens",
        })
        experiment_id = _text(raw["experiment_id"], f"{where}.experiment_id", label=True)
        if experiment_id not in specs:
            raise ValidationError(f"{where}: unknown experiment: {experiment_id}")
        spec = specs[experiment_id]
        group = _text(raw["group"], f"{where}.group", label=True)
        if group not in spec.evaluation_groups:
            raise ValidationError(f"{where}: unknown evaluation group: {group}")
        repo = canonical_repository(raw["repository"], f"{where}.repository")
        task_id = _text(raw["task_id"], f"{where}.task_id")
        if (repo, task_id) not in spec.evaluation_groups[group]:
            raise ValidationError(f"{where}: undeclared repository/task in group {group}: {repo}/{task_id}")
        key = (experiment_id, group, repo, task_id)
        if key in seen:
            raise ValidationError(f"{where}: duplicate run record for {repo}/{task_id}")
        seen.add(key)
        seed = _integer(raw["seed"], f"{where}.seed")
        if seed != spec.seed:
            raise ValidationError(f"{where}: seed differs from experiment spec")
        if type(raw["resolved"]) is not bool:
            raise ValidationError(f"{where}.resolved: expected a boolean")
        latency = raw["latency_seconds"]
        if type(latency) not in (int, float) or latency < 0:
            raise ValidationError(f"{where}.latency_seconds: expected a finite nonnegative number")
        try:
            latency = float(latency)
        except OverflowError as exc:
            raise ValidationError(f"{where}.latency_seconds: number is too large") from exc
        if not math.isfinite(latency):
            raise ValidationError(f"{where}.latency_seconds: expected a finite nonnegative number")
        tokens = _integer(raw["tokens"], f"{where}.tokens")
        if tokens > 2**53 - 1:
            raise ValidationError(f"{where}.tokens: exceeds JSON's interoperable exact-integer range")
        result.append(RunRecord(experiment_id, group, repo, task_id, seed, raw["resolved"], latency, tokens))
    expected = {
        (spec.experiment_id, group, repo, task)
        for spec in specs.values()
        for group, tasks in spec.evaluation_groups.items()
        for repo, task in tasks
    }
    missing = expected - seen
    if missing:
        first = sorted(missing)[0]
        raise ValidationError(
            f"missing {len(missing)} run record(s); first: experiment={first[0]}, "
            f"group={first[1]}, repository={first[2]}, task={first[3]}"
        )
    return tuple(result)
