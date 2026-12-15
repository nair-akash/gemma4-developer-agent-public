"""Task-weighted observed metrics; no claim about the competition's metric."""

from __future__ import annotations

from collections import defaultdict
from statistics import mean
from typing import Any

from .validation import validate_experiment_specs, validate_run_records


def summarize(experiment_document: Any, records_document: Any) -> dict:
    """Validate a complete batch before computing separate evaluation-group metrics."""
    specs = validate_experiment_specs(experiment_document)
    records = validate_run_records(records_document, specs)
    grouped = defaultdict(list)
    for record in records:
        grouped[(record.experiment_id, record.group)].append(record)
    experiments = []
    for experiment_id in sorted(specs):
        groups = []
        for group in sorted(specs[experiment_id].evaluation_groups):
            values = grouped[(experiment_id, group)]
            resolved = sum(record.resolved for record in values)
            groups.append({
                "group": group,
                "repositories": sorted({record.repository for record in values}),
                "task_count": len(values),
                "resolved_count": resolved,
                "resolved_rate": resolved / len(values),
                "mean_latency_seconds": mean(record.latency_seconds for record in values),
                "mean_tokens": mean(record.tokens for record in values),
            })
        experiments.append({"experiment_id": experiment_id, "groups": groups})
    return {
        "schema_version": 1,
        "tooling": "baseline research bookkeeping; not an official harness or score",
        "aggregation": "task-weighted; failures included; complete declared inventory required",
        "experiments": experiments,
    }
