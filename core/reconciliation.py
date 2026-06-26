"""Deterministic reconciliation logic over local CSV files."""

from __future__ import annotations

from datetime import datetime, UTC
from pathlib import Path
from typing import Any

import pandas as pd

MAX_UPLOAD_MB = 5
RESULT_COLUMNS = [
    "transaction_id",
    "internal_amount",
    "partner_amount",
    "internal_status",
    "partner_status",
    "internal_timestamp",
    "partner_timestamp",
    "reconciliation_status",
    "details",
]


def ensure_csv_path(file_path: str) -> Path:
    path = Path(file_path)
    if path.suffix.lower() != ".csv":
        raise ValueError("Only CSV files are allowed.")
    if not path.exists():
        raise FileNotFoundError(f"File not found: {file_path}")
    max_bytes = MAX_UPLOAD_MB * 1024 * 1024
    if path.stat().st_size > max_bytes:
        raise ValueError(f"File exceeds the {MAX_UPLOAD_MB} MB size limit.")
    return path


def safe_read_csv(file_path: str) -> pd.DataFrame:
    path = ensure_csv_path(file_path)
    try:
        return pd.read_csv(path)
    except Exception as exc:
        raise ValueError(f"Could not parse CSV file '{path.name}': {exc}") from exc


def _safe_str(value: Any) -> str | None:
    if pd.isna(value):
        return None
    return str(value).strip()


def _safe_float(value: Any) -> float | None:
    if pd.isna(value):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def inspect_csv(file_path: str) -> dict[str, Any]:
    df = safe_read_csv(file_path)
    sample_values = {}
    for column in df.columns:
        values = [value for value in df[column].dropna().head(3).tolist()]
        redacted: list[str] = []
        for value in values:
            text = str(value)
            if "@" in text:
                parts = text.split("@", 1)
                text = f"{parts[0][:2]}***@{parts[1]}"
            if len(text) > 40:
                text = text[:37] + "..."
            redacted.append(text)
        sample_values[column] = redacted

    warnings: list[str] = []
    if df.empty:
        warnings.append("The file is empty.")
    if df.isnull().all(axis=1).any():
        warnings.append("Some rows are entirely null.")

    return {
        "file_path": str(Path(file_path).resolve()),
        "row_count": int(len(df)),
        "column_count": int(len(df.columns)),
        "columns": [str(column) for column in df.columns.tolist()],
        "dtypes": {str(column): str(dtype) for column, dtype in df.dtypes.items()},
        "null_counts": {str(column): int(count) for column, count in df.isnull().sum().items()},
        "duplicate_row_count": int(df.duplicated().sum()),
        "sample_values": sample_values,
        "warnings": warnings,
    }


def run_reconciliation_files(
    internal_file_path: str,
    partner_file_path: str,
    mapping: dict[str, Any],
    status_mapping: dict[str, str] | None = None,
    output_dir: str = "outputs",
) -> dict[str, Any]:
    internal_df = safe_read_csv(internal_file_path)
    partner_df = safe_read_csv(partner_file_path)
    status_mapping = status_mapping or {}

    int_txn = mapping["transaction_id"]["internal"]
    part_txn = mapping["transaction_id"]["partner"]
    int_amt = mapping["amount"]["internal"]
    part_amt = mapping["amount"]["partner"]
    int_status = mapping["status"]["internal"]
    part_status = mapping["status"]["partner"]
    int_ts = mapping["timestamp"]["internal"]
    part_ts = mapping["timestamp"]["partner"]

    internal_df = internal_df.copy()
    partner_df = partner_df.copy()
    internal_df["_txn_key"] = internal_df[int_txn].map(_safe_str)
    partner_df["_txn_key"] = partner_df[part_txn].map(_safe_str)

    internal_duplicates = internal_df[internal_df.duplicated(subset=["_txn_key"], keep=False) & internal_df["_txn_key"].notna()].copy()
    partner_duplicates = partner_df[partner_df.duplicated(subset=["_txn_key"], keep=False) & partner_df["_txn_key"].notna()].copy()

    internal_unique = internal_df.drop_duplicates(subset=["_txn_key"], keep="first")
    partner_unique = partner_df.drop_duplicates(subset=["_txn_key"], keep="first")

    internal_lookup = internal_unique.set_index("_txn_key", drop=False).to_dict(orient="index")
    partner_lookup = partner_unique.set_index("_txn_key", drop=False).to_dict(orient="index")

    def normalize_partner_status(value: Any) -> str | None:
        raw = _safe_str(value)
        if raw is None:
            return None
        raw_upper = raw.upper()
        for internal_value, partner_value in status_mapping.items():
            if raw_upper == str(partner_value).strip().upper():
                return str(internal_value).strip().upper()
        return raw_upper

    records: list[dict[str, Any]] = []
    all_keys = sorted({key for key in internal_lookup if key} | {key for key in partner_lookup if key})

    for key in all_keys:
        internal_row = internal_lookup.get(key)
        partner_row = partner_lookup.get(key)
        if internal_row and partner_row:
            internal_amount = _safe_float(internal_row.get(int_amt))
            partner_amount = _safe_float(partner_row.get(part_amt))
            internal_status_value = _safe_str(internal_row.get(int_status))
            partner_status_raw = _safe_str(partner_row.get(part_status))
            normalized_partner_status = normalize_partner_status(partner_status_raw)
            normalized_internal_status = internal_status_value.upper() if internal_status_value else None

            amount_match = internal_amount == partner_amount
            status_match = normalized_internal_status == normalized_partner_status

            if amount_match and status_match:
                recon_status = "matched"
                details = "Transaction ID, amount, and normalized status align across both files."
            elif not amount_match and status_match:
                recon_status = "amount_mismatch"
                details = "Transaction matched by ID, but the amounts differ."
            elif amount_match and not status_match:
                recon_status = "status_mismatch"
                details = "Transaction matched by ID, but the statuses differ after normalization."
            else:
                recon_status = "amount_mismatch"
                details = "Transaction matched by ID, but both amount and status differ. Amount mismatch is prioritized in the result type."

            records.append(
                {
                    "transaction_id": key,
                    "internal_amount": internal_amount,
                    "partner_amount": partner_amount,
                    "internal_status": internal_status_value,
                    "partner_status": partner_status_raw,
                    "internal_timestamp": _safe_str(internal_row.get(int_ts)),
                    "partner_timestamp": _safe_str(partner_row.get(part_ts)),
                    "reconciliation_status": recon_status if recon_status != "amount_mismatch" or status_match else "amount_mismatch",
                    "details": details,
                }
            )
            if not amount_match and not status_match:
                records.append(
                    {
                        "transaction_id": key,
                        "internal_amount": internal_amount,
                        "partner_amount": partner_amount,
                        "internal_status": internal_status_value,
                        "partner_status": partner_status_raw,
                        "internal_timestamp": _safe_str(internal_row.get(int_ts)),
                        "partner_timestamp": _safe_str(partner_row.get(part_ts)),
                        "reconciliation_status": "status_mismatch",
                        "details": "This transaction also has a status mismatch in addition to the amount mismatch.",
                    }
                )
        elif internal_row:
            records.append(
                {
                    "transaction_id": key,
                    "internal_amount": _safe_float(internal_row.get(int_amt)),
                    "partner_amount": None,
                    "internal_status": _safe_str(internal_row.get(int_status)),
                    "partner_status": None,
                    "internal_timestamp": _safe_str(internal_row.get(int_ts)),
                    "partner_timestamp": None,
                    "reconciliation_status": "missing_in_partner",
                    "details": "Transaction exists in the internal file but not in the partner file.",
                }
            )
        elif partner_row:
            records.append(
                {
                    "transaction_id": key,
                    "internal_amount": None,
                    "partner_amount": _safe_float(partner_row.get(part_amt)),
                    "internal_status": None,
                    "partner_status": _safe_str(partner_row.get(part_status)),
                    "internal_timestamp": None,
                    "partner_timestamp": _safe_str(partner_row.get(part_ts)),
                    "reconciliation_status": "missing_in_internal",
                    "details": "Transaction exists in the partner file but not in the internal file.",
                }
            )

    for _, row in internal_duplicates.iterrows():
        records.append(
            {
                "transaction_id": _safe_str(row.get("_txn_key")),
                "internal_amount": _safe_float(row.get(int_amt)),
                "partner_amount": None,
                "internal_status": _safe_str(row.get(int_status)),
                "partner_status": None,
                "internal_timestamp": _safe_str(row.get(int_ts)),
                "partner_timestamp": None,
                "reconciliation_status": "duplicate_internal_transaction",
                "details": "Duplicate transaction ID found in the internal file.",
            }
        )

    for _, row in partner_duplicates.iterrows():
        records.append(
            {
                "transaction_id": _safe_str(row.get("_txn_key")),
                "internal_amount": None,
                "partner_amount": _safe_float(row.get(part_amt)),
                "internal_status": None,
                "partner_status": _safe_str(row.get(part_status)),
                "internal_timestamp": None,
                "partner_timestamp": _safe_str(row.get(part_ts)),
                "reconciliation_status": "duplicate_partner_transaction",
                "details": "Duplicate transaction ID found in the partner file.",
            }
        )

    result_df = pd.DataFrame(records, columns=RESULT_COLUMNS).sort_values(
        by=["transaction_id", "reconciliation_status"], na_position="last"
    )
    metrics = {
        "matched": int((result_df["reconciliation_status"] == "matched").sum()),
        "amount_mismatch": int((result_df["reconciliation_status"] == "amount_mismatch").sum()),
        "status_mismatch": int((result_df["reconciliation_status"] == "status_mismatch").sum()),
        "missing_in_partner": int((result_df["reconciliation_status"] == "missing_in_partner").sum()),
        "missing_in_internal": int((result_df["reconciliation_status"] == "missing_in_internal").sum()),
        "duplicate_internal_transaction": int((result_df["reconciliation_status"] == "duplicate_internal_transaction").sum()),
        "duplicate_partner_transaction": int((result_df["reconciliation_status"] == "duplicate_partner_transaction").sum()),
        "internal_rows": int(len(internal_df)),
        "partner_rows": int(len(partner_df)),
    }

    Path(output_dir).mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    result_path = Path(output_dir) / f"reconciliation_{timestamp}.csv"
    result_df.to_csv(result_path, index=False)

    return {
        "result_file_path": str(result_path.resolve()),
        "metrics": metrics,
        "preview_rows": result_df.head(10).to_dict(orient="records"),
        "warnings": [],
    }
