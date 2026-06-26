"""Deterministic schema mapping helpers for reconciliation."""

from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Any


CANONICAL_FIELDS = ("transaction_id", "amount", "status", "timestamp")

SYNONYMS = {
    "transaction_id": (
        "transaction_id",
        "txn_id",
        "tx_id",
        "reference",
        "reference_id",
        "ref_id",
        "order_id",
        "payment_id",
        "merchant_ref",
        "id",
    ),
    "amount": (
        "amount",
        "amt",
        "value",
        "gross_amount",
        "net_amount",
        "settlement_amount",
        "paid_amount",
        "price",
    ),
    "status": (
        "status",
        "state",
        "payment_status",
        "transaction_status",
        "result",
    ),
    "timestamp": (
        "timestamp",
        "created_at",
        "updated_at",
        "processed_at",
        "processed_date",
        "date",
        "time",
        "event_time",
    ),
}

STATUS_ALIASES = {
    "SUCCESS": {"SUCCESS", "COMPLETED", "PAID", "SETTLED"},
    "PENDING": {"PENDING", "PROCESSING", "IN_PROGRESS"},
    "FAILED": {"FAILED", "DECLINED", "ERROR", "CANCELLED", "REVERSED"},
}


@dataclass(frozen=True)
class ColumnScore:
    column: str
    score: float
    reasoning: str


def normalize_name(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", name.strip().lower()).strip("_")


def _sample_strings(schema: dict[str, Any], column: str) -> list[str]:
    sample_values = schema.get("sample_values", {}).get(column, [])
    return [str(value).strip() for value in sample_values if value is not None and str(value).strip()]


def _score_column(column: str, schema: dict[str, Any], canonical_field: str) -> ColumnScore:
    normalized = normalize_name(column)
    score = 0.0
    reasons: list[str] = []
    synonyms = SYNONYMS[canonical_field]

    if normalized == canonical_field:
        score += 0.7
        reasons.append("exact canonical name match")

    for synonym in synonyms:
        synonym_normalized = normalize_name(synonym)
        if normalized == synonym_normalized:
            score += 0.55
            reasons.append(f"exact synonym match: {synonym}")
            break
        if synonym_normalized in normalized:
            score += 0.35
            reasons.append(f"name contains synonym: {synonym}")
            break

    dtype = str(schema.get("dtypes", {}).get(column, "")).lower()
    samples = _sample_strings(schema, column)

    if canonical_field == "amount":
        if any(token in dtype for token in ("int", "float", "double", "decimal")):
            score += 0.2
            reasons.append("numeric dtype")
        if any(re.fullmatch(r"-?\d+(\.\d+)?", sample) for sample in samples[:3]):
            score += 0.1
            reasons.append("numeric sample values")
    elif canonical_field == "status":
        upper_samples = {sample.upper() for sample in samples[:5]}
        if upper_samples & set().union(*STATUS_ALIASES.values()):
            score += 0.2
            reasons.append("status-like sample values")
    elif canonical_field == "timestamp":
        if "date" in dtype or "time" in dtype:
            score += 0.15
            reasons.append("date/time dtype hint")
        if any(re.search(r"\d{4}-\d{2}-\d{2}", sample) for sample in samples[:3]):
            score += 0.15
            reasons.append("date-like sample values")
    elif canonical_field == "transaction_id":
        if any(re.search(r"[A-Za-z]{2,}\d+", sample) for sample in samples[:3]):
            score += 0.1
            reasons.append("transaction-like sample values")

    return ColumnScore(column=column, score=min(score, 0.99), reasoning=", ".join(reasons) or "low lexical similarity")


def _best_column(schema: dict[str, Any], canonical_field: str) -> ColumnScore | None:
    columns = schema.get("columns", [])
    if not columns:
        return None
    scores = [_score_column(column, schema, canonical_field) for column in columns]
    scores.sort(key=lambda item: item.score, reverse=True)
    best = scores[0]
    if best.score < 0.2:
        return None
    return best


def derive_status_mapping(internal_schema: dict[str, Any], partner_schema: dict[str, Any], internal_col: str | None, partner_col: str | None) -> dict[str, str]:
    if not internal_col or not partner_col:
        return {}

    internal_values = {value.upper(): value for value in _sample_strings(internal_schema, internal_col)}
    partner_values = {value.upper(): value for value in _sample_strings(partner_schema, partner_col)}
    mapping: dict[str, str] = {}

    for internal_status, aliases in STATUS_ALIASES.items():
        available_internal = aliases & set(internal_values)
        available_partner = aliases & set(partner_values)
        if available_internal and available_partner:
            mapping[internal_values[next(iter(available_internal))]] = partner_values[next(iter(available_partner))]

    return mapping


def suggest_field_mapping(internal_schema: dict[str, Any], partner_schema: dict[str, Any]) -> dict[str, Any]:
    field_mapping: dict[str, dict[str, Any]] = {}
    unresolved: list[str] = []

    for field in CANONICAL_FIELDS:
        internal_best = _best_column(internal_schema, field)
        partner_best = _best_column(partner_schema, field)

        if not internal_best or not partner_best:
            unresolved.append(field)

        confidence = min(
            internal_best.score if internal_best else 0.0,
            partner_best.score if partner_best else 0.0,
        )
        field_mapping[field] = {
            "internal": internal_best.column if internal_best else None,
            "partner": partner_best.column if partner_best else None,
            "confidence": round(confidence, 2),
            "reasoning": {
                "internal": internal_best.reasoning if internal_best else "no likely internal column found",
                "partner": partner_best.reasoning if partner_best else "no likely partner column found",
            },
        }

    status_mapping = derive_status_mapping(
        internal_schema,
        partner_schema,
        field_mapping["status"]["internal"],
        field_mapping["status"]["partner"],
    )

    return {
        "field_mapping": field_mapping,
        "status_mapping": status_mapping,
        "confidence_scores": {field: payload["confidence"] for field, payload in field_mapping.items()},
        "reasoning": "Deterministic lexical, dtype, and sample-value heuristics were applied first.",
        "unresolved_fields": unresolved,
    }


def validate_mapping(mapping: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    for field in CANONICAL_FIELDS:
        payload = mapping.get(field, {})
        if not payload.get("internal"):
            errors.append(f"Missing internal column for {field}")
        if not payload.get("partner"):
            errors.append(f"Missing partner column for {field}")
    return errors
