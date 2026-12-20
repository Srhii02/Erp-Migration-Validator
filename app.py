"""Streamlit dashboard for the Automated Data Quality & ERP Migration Validator."""
from __future__ import annotations

import io
from typing import Optional

import pandas as pd
import streamlit as st

from generate_sample_data import ensure_sample_data
from validator import (
    CUSTOMER_COLUMNS,
    INVOICE_COLUMNS,
    ValidationInputError,
    ValidationResult,
    export_clean_customers_csv,
    export_clean_invoices_csv,
    export_exception_report_xlsx,
    run_validation,
)

st.set_page_config(page_title="ERP Migration Validator", page_icon="\u2705", layout="wide")

MODE_DEMO = "Load Built-in Demo Dataset"
MODE_UPLOAD = "Upload Your Own CSVs"


def format_inr(value: float) -> str:
    """Formats a number with Indian digit grouping, e.g. \u20b91,23,456.00."""
    sign = "-" if value < 0 else ""
    whole, frac = f"{abs(value):.2f}".split(".")
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        whole = ",".join(groups + [tail])
    return f"{sign}\u20b9{whole}.{frac}"


def read_uploaded_csv(uploaded, label: str) -> tuple[Optional[pd.DataFrame], Optional[str]]:
    """Reads an uploaded CSV as text; returns (dataframe, error_message)."""
    raw = uploaded.getvalue()
    if not raw or not raw.strip():
        return None, f"{label} is empty. Please upload a CSV that contains a header row and data."
    for encoding in ("utf-8-sig", "latin-1"):
        try:
            df = pd.read_csv(io.BytesIO(raw), dtype=str, keep_default_na=False, encoding=encoding)
            return df, None
        except UnicodeDecodeError:
            continue
        except pd.errors.EmptyDataError:
            return None, f"{label} has no readable content."
        except pd.errors.ParserError as exc:
            return None, f"{label} could not be parsed as CSV: {exc}"
        except Exception as exc:  # noqa: BLE001 - show a friendly message instead of a traceback
            return None, f"{label} could not be read: {exc}"
    return None, f"{label} uses an unsupported text encoding."


def execute_validation(customers_df: pd.DataFrame, invoices_df: pd.DataFrame, label: str) -> None:
    try:
        with st.spinner("Validating data..."):
            result = run_validation(customers_df, invoices_df)
    except ValidationInputError as exc:
        for message in exc.messages:
            st.error(message)
        return
    except Exception as exc:  # noqa: BLE001
        st.error(f"Validation could not be completed: {exc}")
        return
    st.session_state["result"] = result
    st.session_state["source_label"] = label


def sidebar() -> None:
    st.sidebar.title("\u2705 ERP Migration Validator")
    st.sidebar.caption("Runs 100% locally. No data leaves your machine.")
    mode = st.sidebar.radio("Data source", [MODE_DEMO, MODE_UPLOAD])

    if mode == MODE_DEMO:
        st.sidebar.write("Generates messy Indian business sample data (if missing) and validates it.")
        if st.sidebar.button("Generate & Validate Demo Data", type="primary"):
            try:
                c_path, i_path = ensure_sample_data()
                customers_df = pd.read_csv(c_path, dtype=str, keep_default_na=False, encoding="utf-8-sig")
                invoices_df = pd.read_csv(i_path, dtype=str, keep_default_na=False, encoding="utf-8-sig")
            except Exception as exc:  # noqa: BLE001
                st.error(f"Could not load the demo dataset: {exc}")
                return
            execute_validation(customers_df, invoices_df, "Built-in demo dataset")
    else:
        st.sidebar.write("Required columns:")
        st.sidebar.code("customers.csv: " + ", ".join(CUSTOMER_COLUMNS))
        st.sidebar.code("invoices.csv: " + ", ".join(INVOICE_COLUMNS))
        customers_file = st.sidebar.file_uploader("customers.csv", type=["csv"], key="up_customers")
        invoices_file = st.sidebar.file_uploader("invoices.csv", type=["csv"], key="up_invoices")
        if st.sidebar.button("Validate Uploaded Files", type="primary"):
            if customers_file is None or invoices_file is None:
                st.error("Please upload both customers.csv and invoices.csv before validating.")
                return
            customers_df, c_err = read_uploaded_csv(customers_file, "customers.csv")
            invoices_df, i_err = read_uploaded_csv(invoices_file, "invoices.csv")
            errors = [e for e in (c_err, i_err) if e]
            if errors:
                for message in errors:
                    st.error(message)
                return
            execute_validation(customers_df, invoices_df, "Uploaded files")


def render_overview(result: ValidationResult) -> None:
    left, right = st.columns(2)
    with left:
        st.subheader("Errors by Category")
        summary = result.error_summary
        if summary.empty:
            st.info("No errors found.")
        else:
            st.bar_chart(summary.set_index("Label")["Errors"], horizontal=True)
    with right:
        st.subheader("Blocked Rupee Value (\u20b9) by Error Type")
        risk = result.risk_table
        if risk.empty or float(risk["Value at Risk (\u20b9)"].sum()) == 0.0:
            st.info("No financial value is blocked.")
        else:
            st.bar_chart(risk.set_index("Error Type")["Value at Risk (\u20b9)"], horizontal=True)

    low, high = st.columns(2)
    with low:
        st.subheader("SQL Integrity Checks")
        checks = pd.DataFrame(
            [{"Check": name, "Findings": count} for name, count in result.sql_checks.items()]
        )
        st.dataframe(checks, width="stretch", hide_index=True)
    with high:
        st.subheader("Value at Risk Breakdown")
        if result.risk_table.empty:
            st.success("All invoices passed validation.")
        else:
            st.dataframe(result.risk_table, width="stretch", hide_index=True)
            st.caption("Each blocked invoice is counted once under its highest-priority error; "
                       "negative amounts are counted at their absolute value.")


def render_fuzzy(result: ValidationResult) -> None:
    st.subheader("Suspected Duplicate Customers")
    st.caption("rapidfuzz token_sort_ratio >= 85 on customer_name (legal suffixes such as Ltd/Pvt ignored). "
               "Duplicates are flagged for review and do not block migration by themselves.")
    if result.fuzzy_pairs.empty:
        st.success("No suspected duplicates found.")
    else:
        st.dataframe(result.fuzzy_pairs, width="stretch", hide_index=True)


def render_rejected(result: ValidationResult) -> None:
    dataset = st.radio("Dataset", ["Customers", "Invoices"], horizontal=True)
    frame = result.rejected_customers if dataset == "Customers" else result.rejected_invoices
    if frame.empty:
        st.success(f"No rejected {dataset.lower()} rows.")
        return
    categories = sorted({c for cell in frame["error_categories"] for c in cell.split("; ")})
    chosen = st.multiselect("Filter by error category", categories, default=[])
    if chosen:
        mask = frame["error_categories"].map(lambda cell: any(c in cell.split("; ") for c in chosen))
        frame = frame.loc[mask]
    st.caption(f"{len(frame):,} rejected row(s). 'source_row' is the line number in the original CSV.")
    st.dataframe(frame, width="stretch", hide_index=True)


def render_cleaned(result: ValidationResult) -> None:
    st.subheader("Cleaned Customers (valid rows only)")
    st.caption(f"{len(result.valid_customers):,} row(s) ready for ERP import")
    st.dataframe(result.valid_customers.head(200), width="stretch", hide_index=True)
    st.subheader("Cleaned Invoices (valid rows only)")
    st.caption(f"{len(result.valid_invoices):,} row(s) ready for ERP import")
    st.dataframe(result.valid_invoices.head(200), width="stretch", hide_index=True)


def render_dashboard(result: ValidationResult, label: str) -> None:
    m = result.metrics
    st.caption(f"Source: {label}")
    k1, k2, k3, k4 = st.columns(4)
    k1.metric("Data Readiness Score", f"{m['readiness_pct']:.1f}%")
    k2.metric("Total Records Scanned", f"{m['total_records']:,}")
    k3.metric("Total Blocked Rows", f"{m['blocked_rows']:,}")
    k4.metric("Financial Value at Risk", format_inr(m["value_at_risk"]))
    st.progress(min(max(m["readiness_pct"] / 100, 0.0), 1.0))

    d1, d2, d3 = st.columns(3)
    d1.download_button("\u2b07 Clean Customers CSV", export_clean_customers_csv(result),
                       file_name="clean_erp_ready_customers.csv", mime="text/csv")
    d2.download_button("\u2b07 Clean Invoices CSV", export_clean_invoices_csv(result),
                       file_name="clean_erp_ready_invoices.csv", mime="text/csv")
    d3.download_button(
        "\u2b07 Exception Report (Excel)", export_exception_report_xlsx(result),
        file_name="migration_exception_report.xlsx",
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )

    tab1, tab2, tab3, tab4 = st.tabs(["Overview & Charts", "Fuzzy Duplicates", "Rejected Records", "Cleaned Preview"])
    with tab1:
        render_overview(result)
    with tab2:
        render_fuzzy(result)
    with tab3:
        render_rejected(result)
    with tab4:
        render_cleaned(result)


def main() -> None:
    st.title("Automated Data Quality & ERP Migration Validator")
    st.write("Validate, clean and quantify the financial risk of customer and invoice data before ERP migration.")
    sidebar()
    result = st.session_state.get("result")
    if result is None:
        st.info("Choose a data source in the sidebar and run the validation to see the dashboard.")
        return
    render_dashboard(result, st.session_state.get("source_label", ""))


main()
