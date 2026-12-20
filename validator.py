"""Validation, cleaning, fuzzy-duplicate detection, risk counting and export helpers."""
from __future__ import annotations

import io
import math
import re
import sqlite3
from dataclasses import dataclass
from datetime import datetime
from typing import Optional

import numpy as np
import pandas as pd
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter
from rapidfuzz import fuzz, process

CUSTOMER_COLUMNS = ["customer_id", "customer_name", "gstin", "email", "city", "created_date"]
INVOICE_COLUMNS = ["invoice_id", "customer_id", "invoice_date", "amount", "status"]
CUSTOMER_MANDATORY = ["customer_id", "customer_name", "gstin", "email"]
INVOICE_MANDATORY = ["invoice_id", "customer_id"]

CUSTOMER_REJECT_COLUMNS = [
    "source_row", "customer_id", "customer_name", "gstin", "email", "city",
    "created_date_raw", "error_categories", "error_details",
]
INVOICE_REJECT_COLUMNS = [
    "source_row", "invoice_id", "customer_id", "invoice_date_raw", "amount_raw", "status",
    "primary_error", "value_at_risk_inr", "error_categories", "error_details",
]
FUZZY_COLUMNS = ["group_id", "customer_id_1", "customer_name_1", "customer_id_2", "customer_name_2", "similarity_pct"]
RISK_COLUMNS = ["Error Type", "Invoices Blocked", "Value at Risk (\u20b9)"]
SUMMARY_COLUMNS = ["Dataset", "Category", "Errors", "Label"]

GSTIN_REGEX = re.compile(r"^\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")
EMAIL_REGEX = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9\-]+(\.[A-Za-z0-9\-]+)*\.[A-Za-z]{2,}$")
MISSING_TOKENS = {"", "nan", "none", "null", "n/a", "na", "nat"}
DATE_FORMATS = [
    "%Y-%m-%d", "%Y/%m/%d", "%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y", "%d-%b-%Y",
    "%d %b %Y", "%b %d, %Y", "%d/%m/%y", "%Y-%m-%d %H:%M:%S",
]
AMOUNT_NOISE = re.compile(r"(?i)rs\.?|inr|\u20b9|,|\s")
LEGAL_SUFFIXES = {"ltd", "limited", "pvt", "private", "llp", "inc", "co", "corp"}
FUZZY_THRESHOLD = 85

RISK_PRIORITY = [
    "Orphaned Customer ID", "Invalid Customer", "Negative/Zero Amount",
    "Missing/Invalid Amount", "Invalid Date", "Missing Mandatory Field", "Duplicate Invoice ID",
]


class ValidationInputError(Exception):
    """Raised when uploaded data has an unusable schema; carries friendly messages."""

    def __init__(self, messages: list[str]):
        super().__init__("; ".join(messages))
        self.messages = messages


@dataclass
class ValidationResult:
    customers: pd.DataFrame
    invoices: pd.DataFrame
    fuzzy_pairs: pd.DataFrame
    error_summary: pd.DataFrame
    risk_table: pd.DataFrame
    sql_checks: dict
    metrics: dict

    @property
    def valid_customers(self) -> pd.DataFrame:
        return self.customers.loc[self.customers["is_valid"], CUSTOMER_COLUMNS].reset_index(drop=True)

    @property
    def valid_invoices(self) -> pd.DataFrame:
        out = self.invoices.loc[self.invoices["is_valid"], INVOICE_COLUMNS].copy()
        out["amount"] = out["amount"].round(2)
        return out.reset_index(drop=True)

    @property
    def rejected_customers(self) -> pd.DataFrame:
        return self.customers.loc[~self.customers["is_valid"], CUSTOMER_REJECT_COLUMNS].reset_index(drop=True)

    @property
    def rejected_invoices(self) -> pd.DataFrame:
        return self.invoices.loc[~self.invoices["is_valid"], INVOICE_REJECT_COLUMNS].reset_index(drop=True)


# --------------------------------------------------------------------------- helpers
def normalize_columns(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    out.columns = [str(c).lstrip("\ufeff").strip().lower().replace(" ", "_") for c in out.columns]
    return out


def validate_schema(df: Optional[pd.DataFrame], required: list[str], label: str) -> list[str]:
    """Returns a list of friendly problems (empty list means the schema is fine)."""
    if df is None or len(df.columns) == 0:
        return [f"{label} is empty or unreadable."]
    problems = []
    missing = [c for c in required if c not in df.columns]
    if missing:
        problems.append(
            f"{label} is missing required column(s): {', '.join(missing)}. "
            f"Expected columns: {', '.join(required)}."
        )
    if len(df) == 0:
        problems.append(f"{label} has a header row but no data rows.")
    return problems


def _to_text(series: pd.Series) -> pd.Series:
    """Converts to clean strings: NaN/NULL tokens -> '', whitespace collapsed and trimmed."""
    text = series.map(lambda v: "" if pd.isna(v) else str(v))
    text = text.str.replace(r"\s+", " ", regex=True).str.strip()
    return text.where(~text.str.lower().isin(MISSING_TOKENS), "")


def parse_date(value: str) -> Optional[str]:
    text = (value or "").strip()
    if not text:
        return None
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    return None


def parse_amount(value: str) -> Optional[float]:
    text = AMOUNT_NOISE.sub("", value or "")
    if not text:
        return None
    try:
        number = float(text)
    except ValueError:
        return None
    return number if math.isfinite(number) else None


def _tidy_case(text: str) -> str:
    return text.title() if text and (text.isupper() or text.islower()) else text


def _add(errors: dict, row: int, category: str, detail: str) -> None:
    errors.setdefault(int(row), []).append((category, detail))


def _finalize(df: pd.DataFrame, errors: dict) -> pd.DataFrame:
    df["error_categories"] = df["source_row"].map(
        lambda r: "; ".join(dict.fromkeys(c for c, _ in errors.get(int(r), [])))
    )
    df["error_details"] = df["source_row"].map(lambda r: "; ".join(d for _, d in errors.get(int(r), [])))
    df["is_valid"] = df["error_categories"] == ""
    return df


# --------------------------------------------------------------------------- cleaning + rule checks
def _prepare_customers(raw: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    raw = raw.reset_index(drop=True)
    df = pd.DataFrame({col: _to_text(raw[col]) for col in CUSTOMER_COLUMNS})
    df.insert(0, "source_row", np.arange(2, len(df) + 2))
    df["customer_id"] = df["customer_id"].str.upper()
    df["customer_name"] = df["customer_name"].map(_tidy_case)
    df["gstin"] = df["gstin"].str.upper().str.replace(" ", "", regex=False)
    df["email"] = df["email"].str.lower().str.replace(" ", "", regex=False)
    df["city"] = df["city"].str.title()
    df["created_date_raw"] = df["created_date"]
    parsed = df["created_date_raw"].map(parse_date)
    df["created_date"] = parsed.map(lambda v: v if isinstance(v, str) else "")

    errors: dict = {}
    for rec in df.to_dict("records"):
        row = rec["source_row"]
        missing = [f for f in CUSTOMER_MANDATORY if not rec[f]]
        if missing:
            _add(errors, row, "Missing Mandatory Field", "Missing: " + ", ".join(missing))
        if rec["gstin"] and not GSTIN_REGEX.match(rec["gstin"]):
            _add(errors, row, "Invalid GSTIN", f"'{rec['gstin']}' is not a valid 15-character GSTIN")
        if rec["email"] and not EMAIL_REGEX.match(rec["email"]):
            _add(errors, row, "Invalid Email", f"'{rec['email']}' is not a valid email address")
        if rec["created_date"] == "":
            if rec["created_date_raw"] == "":
                _add(errors, row, "Invalid Date", "created_date is blank")
            else:
                _add(errors, row, "Invalid Date", f"created_date '{rec['created_date_raw']}' cannot be parsed")
    return df, errors


def _prepare_invoices(raw: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    raw = raw.reset_index(drop=True)
    df = pd.DataFrame({col: _to_text(raw[col]) for col in INVOICE_COLUMNS})
    df.insert(0, "source_row", np.arange(2, len(df) + 2))
    df["invoice_id"] = df["invoice_id"].str.upper()
    df["customer_id"] = df["customer_id"].str.upper()
    df["status"] = df["status"].str.title()
    df["invoice_date_raw"] = df["invoice_date"]
    parsed = df["invoice_date_raw"].map(parse_date)
    df["invoice_date"] = parsed.map(lambda v: v if isinstance(v, str) else "")
    df["amount_raw"] = df["amount"]
    df["amount"] = pd.Series([parse_amount(v) for v in df["amount_raw"]], index=df.index, dtype="float64")

    errors: dict = {}
    for rec in df.to_dict("records"):
        row = rec["source_row"]
        missing = [f for f in INVOICE_MANDATORY if not rec[f]]
        if missing:
            _add(errors, row, "Missing Mandatory Field", "Missing: " + ", ".join(missing))
        if rec["invoice_date"] == "":
            if rec["invoice_date_raw"] == "":
                _add(errors, row, "Invalid Date", "invoice_date is blank")
            else:
                _add(errors, row, "Invalid Date", f"invoice_date '{rec['invoice_date_raw']}' cannot be parsed")
        amount = rec["amount"]
        if pd.isna(amount):
            if rec["amount_raw"] == "":
                _add(errors, row, "Missing/Invalid Amount", "Amount is null/blank")
            else:
                _add(errors, row, "Missing/Invalid Amount", f"Amount '{rec['amount_raw']}' is not numeric")
        elif amount <= 0:
            kind = "negative" if amount < 0 else "zero"
            _add(errors, row, "Negative/Zero Amount", f"Amount {amount:,.2f} is {kind}")
    return df, errors


# --------------------------------------------------------------------------- SQL integrity checks
def _run_sql_checks(cust: pd.DataFrame, cust_errors: dict, inv: pd.DataFrame, inv_errors: dict) -> dict:
    """Loads both tables into in-memory SQLite and runs integrity checks.
    Adds the findings to the error dictionaries and returns check counts."""
    conn = sqlite3.connect(":memory:")
    try:
        cust[["source_row"] + CUSTOMER_COLUMNS].to_sql("customers", conn, index=False, if_exists="replace")
        inv[["source_row"] + INVOICE_COLUMNS].to_sql("invoices", conn, index=False, if_exists="replace")

        dup_customers = pd.read_sql_query(
            """
            SELECT c.source_row AS source_row, c.customer_id AS customer_id
            FROM customers c
            WHERE c.customer_id <> ''
              AND c.source_row > (SELECT MIN(c2.source_row) FROM customers c2
                                  WHERE c2.customer_id = c.customer_id)
            """,
            conn,
        )
        for r in dup_customers.itertuples(index=False):
            _add(cust_errors, r.source_row, "Duplicate Customer ID", f"customer_id '{r.customer_id}' appears earlier in the file")

        dup_invoices = pd.read_sql_query(
            """
            SELECT i.source_row AS source_row, i.invoice_id AS invoice_id
            FROM invoices i
            WHERE i.invoice_id <> ''
              AND i.source_row > (SELECT MIN(i2.source_row) FROM invoices i2
                                  WHERE i2.invoice_id = i.invoice_id)
            """,
            conn,
        )
        for r in dup_invoices.itertuples(index=False):
            _add(inv_errors, r.source_row, "Duplicate Invoice ID", f"invoice_id '{r.invoice_id}' appears earlier in the file")

        orphans = pd.read_sql_query(
            """
            SELECT i.source_row AS source_row, i.customer_id AS customer_id
            FROM invoices i
            LEFT JOIN customers c ON i.customer_id = c.customer_id
            WHERE i.customer_id <> '' AND c.customer_id IS NULL
            """,
            conn,
        )
        for r in orphans.itertuples(index=False):
            _add(inv_errors, r.source_row, "Orphaned Customer ID", f"customer_id '{r.customer_id}' does not exist in customers")

        bad_rows = set(cust_errors.keys())
        valid_ids = set(cust.loc[~cust["source_row"].isin(bad_rows), "customer_id"])
        all_ids = set(cust.loc[cust["customer_id"] != "", "customer_id"])
        invalid_ids = sorted(all_ids - valid_ids)
        pd.DataFrame({"customer_id": invalid_ids}, dtype="object").to_sql(
            "invalid_customers", conn, index=False, if_exists="replace"
        )
        linked = pd.read_sql_query(
            """
            SELECT i.source_row AS source_row, i.customer_id AS customer_id
            FROM invoices i
            JOIN invalid_customers v ON i.customer_id = v.customer_id
            """,
            conn,
        )
        for r in linked.itertuples(index=False):
            _add(inv_errors, r.source_row, "Invalid Customer", f"customer '{r.customer_id}' failed customer validation")
    finally:
        conn.close()

    return {
        "Orphaned invoices (LEFT JOIN customers)": int(len(orphans)),
        "Duplicate customer IDs": int(len(dup_customers)),
        "Duplicate invoice IDs": int(len(dup_invoices)),
        "Invoices linked to invalid customers": int(len(linked)),
    }


# --------------------------------------------------------------------------- fuzzy duplicates
def _normalize_name(name: str) -> str:
    tokens = re.sub(r"[^a-z0-9 ]+", " ", name.lower()).split()
    return " ".join(t for t in tokens if t not in LEGAL_SUFFIXES)


def find_fuzzy_duplicates(customers: pd.DataFrame, threshold: int = FUZZY_THRESHOLD) -> pd.DataFrame:
    """Groups suspected duplicate customers using rapidfuzz token_sort_ratio >= threshold."""
    empty = pd.DataFrame(columns=FUZZY_COLUMNS)
    if customers is None or customers.empty:
        return empty
    named = customers.loc[customers["customer_name"] != "", ["customer_id", "customer_name"]]
    normalized = [_normalize_name(n) for n in named["customer_name"]]
    keep = [i for i, n in enumerate(normalized) if n]
    if len(keep) < 2:
        return empty
    names = [normalized[i] for i in keep]
    ids = named["customer_id"].iloc[keep].tolist()
    originals = named["customer_name"].iloc[keep].tolist()

    matrix = process.cdist(names, names, scorer=fuzz.token_sort_ratio, score_cutoff=threshold,
                           dtype=np.float32, workers=-1)
    upper = np.triu(matrix, k=1)
    rows, cols = np.nonzero(upper >= threshold)
    if len(rows) == 0:
        return empty

    parent = list(range(len(names)))

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for i, j in zip(rows, cols):
        ri, rj = find(int(i)), find(int(j))
        if ri != rj:
            parent[rj] = ri

    labels: dict[int, str] = {}
    records = []
    for i, j in zip(rows, cols):
        root = find(int(i))
        if root not in labels:
            labels[root] = f"G{len(labels) + 1:03d}"
        records.append({
            "group_id": labels[root],
            "customer_id_1": ids[int(i)], "customer_name_1": originals[int(i)],
            "customer_id_2": ids[int(j)], "customer_name_2": originals[int(j)],
            "similarity_pct": round(float(matrix[i, j]), 1),
        })
    out = pd.DataFrame(records, columns=FUZZY_COLUMNS)
    return out.sort_values(["group_id", "similarity_pct"], ascending=[True, False]).reset_index(drop=True)


# --------------------------------------------------------------------------- orchestration
def _primary_error(categories: str) -> str:
    cats = categories.split("; ") if categories else []
    for c in RISK_PRIORITY:
        if c in cats:
            return c
    return cats[0] if cats else ""


def _error_summary(customers: pd.DataFrame, invoices: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for dataset, df in (("Customers", customers), ("Invoices", invoices)):
        blocked = df.loc[~df["is_valid"], "error_categories"]
        if blocked.empty:
            continue
        counts = blocked.str.split("; ").explode().value_counts()
        for category, count in counts.items():
            rows.append({"Dataset": dataset, "Category": category, "Errors": int(count),
                         "Label": f"{dataset}: {category}"})
    if not rows:
        return pd.DataFrame(columns=SUMMARY_COLUMNS)
    return pd.DataFrame(rows, columns=SUMMARY_COLUMNS).sort_values("Errors", ascending=False).reset_index(drop=True)


def run_validation(customers_raw: pd.DataFrame, invoices_raw: pd.DataFrame) -> ValidationResult:
    cust_raw = normalize_columns(customers_raw)
    inv_raw = normalize_columns(invoices_raw)
    problems = (validate_schema(cust_raw, CUSTOMER_COLUMNS, "customers.csv")
                + validate_schema(inv_raw, INVOICE_COLUMNS, "invoices.csv"))
    if problems:
        raise ValidationInputError(problems)

    cust, cust_errors = _prepare_customers(cust_raw)
    inv, inv_errors = _prepare_invoices(inv_raw)
    sql_checks = _run_sql_checks(cust, cust_errors, inv, inv_errors)

    cust = _finalize(cust, cust_errors)
    inv = _finalize(inv, inv_errors)
    inv["primary_error"] = inv["error_categories"].map(_primary_error)
    inv["value_at_risk_inr"] = inv["amount"].abs().fillna(0.0).where(~inv["is_valid"], 0.0).round(2)

    blocked_inv = inv.loc[~inv["is_valid"]]
    if blocked_inv.empty:
        risk = pd.DataFrame(columns=RISK_COLUMNS)
    else:
        risk = (blocked_inv.groupby("primary_error", as_index=False)
                .agg(invoices_blocked=("invoice_id", "size"), value=("value_at_risk_inr", "sum")))
        risk.columns = RISK_COLUMNS
        risk["Value at Risk (\u20b9)"] = risk["Value at Risk (\u20b9)"].round(2)
        risk = risk.sort_values("Value at Risk (\u20b9)", ascending=False).reset_index(drop=True)

    fuzzy = find_fuzzy_duplicates(cust)
    total = len(cust) + len(inv)
    blocked = int((~cust["is_valid"]).sum() + (~inv["is_valid"]).sum())
    valid = total - blocked
    metrics = {
        "total_records": int(total),
        "customers_total": int(len(cust)),
        "invoices_total": int(len(inv)),
        "blocked_rows": blocked,
        "customers_blocked": int((~cust["is_valid"]).sum()),
        "invoices_blocked": int((~inv["is_valid"]).sum()),
        "valid_rows": int(valid),
        "readiness_pct": round(valid / total * 100, 1) if total else 0.0,
        "value_at_risk": round(float(inv["value_at_risk_inr"].sum()), 2),
        "suspected_duplicate_pairs": int(len(fuzzy)),
    }
    return ValidationResult(cust, inv, fuzzy, _error_summary(cust, inv), risk, sql_checks, metrics)


# --------------------------------------------------------------------------- exports
def export_clean_customers_csv(result: ValidationResult) -> bytes:
    return result.valid_customers.to_csv(index=False).encode("utf-8")


def export_clean_invoices_csv(result: ValidationResult) -> bytes:
    return result.valid_invoices.to_csv(index=False).encode("utf-8")


def _excel_safe(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy().astype(object)
    return out.where(out.notna(), "")


def _summary_frame(result: ValidationResult) -> pd.DataFrame:
    m = result.metrics
    rows = [
        ("Overview", "Data readiness score (%)", m["readiness_pct"]),
        ("Overview", "Total records scanned", m["total_records"]),
        ("Overview", "Customer rows scanned", m["customers_total"]),
        ("Overview", "Invoice rows scanned", m["invoices_total"]),
        ("Overview", "Total blocked rows", m["blocked_rows"]),
        ("Overview", "Blocked customer rows", m["customers_blocked"]),
        ("Overview", "Blocked invoice rows", m["invoices_blocked"]),
        ("Overview", "Suspected duplicate customer pairs (non-blocking)", m["suspected_duplicate_pairs"]),
        ("Overview", "Total financial value at risk (INR)", m["value_at_risk"]),
    ]
    for name, count in result.sql_checks.items():
        rows.append(("SQL Integrity Checks", name, count))
    for r in result.error_summary.itertuples(index=False):
        rows.append(("Errors by Category", r.Label, int(r.Errors)))
    for r in result.risk_table.itertuples(index=False):
        rows.append(("Value at Risk by Error Type (INR)", r[0], float(r[2])))
    return pd.DataFrame(rows, columns=["Section", "Metric", "Value"])


def _style_sheet(ws, df: pd.DataFrame) -> None:
    fill = PatternFill(fill_type="solid", start_color="1F3864", end_color="1F3864")
    for cell in ws[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = fill
    ws.freeze_panes = "A2"
    for idx, col in enumerate(df.columns, start=1):
        sample = df[col].astype(str).head(200).tolist()
        width = max([len(str(col))] + [len(s) for s in sample]) + 2
        ws.column_dimensions[get_column_letter(idx)].width = min(width, 60)


def export_exception_report_xlsx(result: ValidationResult) -> bytes:
    sheets = {
        "Summary": _summary_frame(result),
        "Customer_Errors": result.rejected_customers,
        "Invoice_Errors": result.rejected_invoices,
        "Fuzzy_Duplicates": result.fuzzy_pairs,
    }
    buffer = io.BytesIO()
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        for name, frame in sheets.items():
            safe = _excel_safe(frame)
            safe.to_excel(writer, sheet_name=name, index=False)
            _style_sheet(writer.sheets[name], safe)
    return buffer.getvalue()
