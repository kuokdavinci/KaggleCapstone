"""MCP-exposed tool functions."""

from __future__ import annotations

from typing import Any

from core.analysis import analyze_mismatches_file, explain_case_file, generate_action_plan_from_data
from core.mapping import suggest_field_mapping, validate_mapping
from core.reconciliation import inspect_csv, run_reconciliation_files


def inspect_transaction_file(file_path: str) -> dict[str, Any]:
    return inspect_csv(file_path)


def suggest_mapping(internal_schema: dict[str, Any], partner_schema: dict[str, Any]) -> dict[str, Any]:
    return suggest_field_mapping(internal_schema, partner_schema)


def run_reconciliation(internal_file_path: str, partner_file_path: str, mapping: dict[str, Any], status_mapping: dict[str, str] | None = None) -> dict[str, Any]:
    errors = validate_mapping(mapping)
    if errors:
        raise ValueError("; ".join(errors))
    return run_reconciliation_files(internal_file_path, partner_file_path, mapping, status_mapping=status_mapping)


def analyze_mismatches(result_file_path: str) -> dict[str, Any]:
    return analyze_mismatches_file(result_file_path)


def explain_case(result_file_path: str, transaction_id: str) -> dict[str, Any]:
    return explain_case_file(result_file_path, transaction_id)


def generate_action_plan(metrics: dict[str, Any], mismatch_analysis: dict[str, Any]) -> dict[str, Any]:
    return generate_action_plan_from_data(metrics, mismatch_analysis)
