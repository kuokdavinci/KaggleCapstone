"""Mismatch analysis and business action planning."""

from __future__ import annotations

from typing import Any

import pandas as pd

from core.reconciliation import safe_read_csv


CAUSE_TEMPLATES = {
    "amount_mismatch": "Matched transaction IDs have different recorded amounts between the files.",
    "status_mismatch": "Matched transaction IDs have different status values after normalization.",
    "missing_in_partner": "An internal transaction ID was not found in the partner file.",
    "missing_in_internal": "A partner transaction ID was not found in the internal file.",
    "duplicate_internal_transaction": "The same transaction ID appears multiple times in the internal file.",
    "duplicate_partner_transaction": "The same transaction ID appears multiple times in the partner file.",
}

RISK_ORDER = {
    "duplicate_internal_transaction": 1,
    "duplicate_partner_transaction": 1,
    "missing_in_partner": 2,
    "missing_in_internal": 2,
    "amount_mismatch": 3,
    "status_mismatch": 4,
}


def analyze_mismatches_file(result_file_path: str) -> dict[str, Any]:
    df = safe_read_csv(result_file_path)
    mismatch_df = df[df["reconciliation_status"] != "matched"].copy()
    issue_counts = mismatch_df["reconciliation_status"].value_counts().to_dict()
    examples: dict[str, list[dict[str, Any]]] = {}
    likely_causes: dict[str, str] = {}

    for status, group in mismatch_df.groupby("reconciliation_status"):
        examples[status] = (
            group[["transaction_id", "internal_amount", "partner_amount", "internal_status", "partner_status"]]
            .head(3)
            .fillna("")
            .to_dict(orient="records")
        )
        likely_causes[status] = CAUSE_TEMPLATES.get(status, "The data indicates a mismatch, but no template cause was defined.")

    return {
        "issue_counts": {str(key): int(value) for key, value in issue_counts.items()},
        "examples": examples,
        "likely_causes": likely_causes,
    }


def explain_case_file(result_file_path: str, transaction_id: str) -> dict[str, Any]:
    df = safe_read_csv(result_file_path)
    case_df = df[df["transaction_id"].astype(str) == str(transaction_id)].copy()
    if case_df.empty:
        raise ValueError(f"Transaction ID '{transaction_id}' was not found in the reconciliation result.")

    facts = case_df[[
        "transaction_id",
        "internal_amount",
        "partner_amount",
        "internal_status",
        "partner_status",
        "internal_timestamp",
        "partner_timestamp",
        "reconciliation_status",
        "details",
    ]].fillna("").to_dict(orient="records")

    statuses = sorted({str(value) for value in case_df["reconciliation_status"].tolist()})
    explanation = " ; ".join(case_df["details"].astype(str).tolist())

    return {
        "transaction_id": str(transaction_id),
        "reconciliation_status": statuses,
        "facts": facts,
        "explanation": explanation,
    }


def generate_action_plan_from_data(metrics: dict[str, Any], mismatch_analysis: dict[str, Any]) -> dict[str, Any]:
    issue_counts = mismatch_analysis.get("issue_counts", {})
    prioritized = sorted(
        issue_counts.items(),
        key=lambda item: (RISK_ORDER.get(item[0], 99), -item[1], item[0]),
    )
    recommended_actions: list[str] = []
    immediate_checks: list[str] = []
    follow_up_checks: list[str] = []

    for issue, count in prioritized:
        if count <= 0:
            continue
        if issue.startswith("duplicate_"):
            recommended_actions.append(f"Investigate {count} duplicate transactions for potential double-processing or file export issues.")
            immediate_checks.append(f"Review duplicate IDs for {issue} and confirm whether any should be removed or reversed.")
        elif issue.startswith("missing_"):
            recommended_actions.append(f"Investigate {count} missing transactions because one file contains records absent from the other.")
            immediate_checks.append(f"Trace file generation or partner export coverage for {issue}.")
        elif issue == "amount_mismatch":
            recommended_actions.append(f"Review {count} amount mismatches for fee handling, rounding, or partial settlement differences.")
            follow_up_checks.append("Compare fee rules and settlement logic between internal and partner exports.")
        elif issue == "status_mismatch":
            recommended_actions.append(f"Review {count} status mismatches to confirm whether status normalization or timing delays are involved.")
            follow_up_checks.append("Check whether status updates arrive later than file extraction time.")

    if not prioritized:
        recommended_actions.append("No mismatches were detected. Continue routine monitoring.")

    priority_summary = [f"{issue}: {count}" for issue, count in prioritized]

    return {
        "priority_summary": priority_summary,
        "recommended_actions": recommended_actions,
        "immediate_checks": immediate_checks,
        "follow_up_checks": follow_up_checks,
        "metrics_snapshot": metrics,
    }
