"""Generates realistic, deliberately messy Indian business sample data.

Creates sample_data/customers_messy.csv (100 rows) and
sample_data/invoices_messy.csv (250 rows) if they do not already exist.
Run directly:  python generate_sample_data.py
"""
from __future__ import annotations

import random
import re
import string
from datetime import date, timedelta
from pathlib import Path
from typing import Optional

import pandas as pd

BASE_DIR = Path(__file__).resolve().parent
SAMPLE_DIR = BASE_DIR / "sample_data"
CUSTOMERS_FILE = SAMPLE_DIR / "customers_messy.csv"
INVOICES_FILE = SAMPLE_DIR / "invoices_messy.csv"

CUSTOMER_ROWS = 100
INVOICE_ROWS = 250
SEED = 2024

COMPANIES = [
    "Reliance Retail", "Tata Consultancy Services", "Infosys", "Wipro", "HCL Technologies",
    "Tech Mahindra", "Larsen & Toubro", "Mahindra & Mahindra", "Bajaj Auto", "Hero MotoCorp",
    "Maruti Suzuki", "Asian Paints", "Hindustan Unilever", "ITC", "Nestle India",
    "Britannia Industries", "Dabur India", "Godrej Consumer Products", "Titan Company",
    "Havells India", "Bharti Airtel", "Sun Pharma", "Dr Reddys Laboratories", "Cipla", "Lupin",
    "Zydus Lifesciences", "Adani Ports", "UltraTech Cement", "Ambuja Cements", "JSW Steel",
    "Tata Steel", "Hindalco Industries", "Vedanta", "Coal India", "NTPC",
    "Power Grid Corporation", "Indian Oil", "Bharat Petroleum", "Hindustan Petroleum",
    "GAIL India", "Apollo Hospitals", "Fortis Healthcare", "Max Healthcare", "Zomato",
    "Swiggy", "Flipkart", "Paytm", "PolicyBazaar", "Nykaa", "Mamaearth", "Amul Dairy",
    "Patanjali Ayurved", "Cafe Coffee Day", "Jubilant FoodWorks", "Pidilite Industries",
    "Berger Paints", "Voltas", "Blue Star", "Crompton Greaves", "Bosch India", "Ashok Leyland",
    "TVS Motor", "Eicher Motors", "Page Industries", "Raymond", "Arvind Fashions",
    "Trent Limited", "Avenue Supermarts", "Shoppers Stop", "Biocon", "Mphasis",
]

CITIES = [
    "Mumbai", "Delhi", "Bengaluru", "Chennai", "Hyderabad", "Pune", "Kolkata", "Ahmedabad",
    "Jaipur", "Surat", "Lucknow", "Visakhapatnam", "Kochi", "Indore", "Nagpur",
]

STATE_CODES = ["27", "29", "07", "33", "24", "36", "09", "19", "06", "32", "37", "23"]

INVALID_GSTINS = [
    "27ABCDE1234", "INVALIDGSTIN123", "29ABCDE12345Z5Q", "07-ABCDE-1234-F-1Z5",
    "123456789012345", "ABCDEFGHIJKLMNO", "33ABCDE1234F1Y5", "N/A123", "36ABCD1234F1Z5",
]

INVALID_EMAILS = [
    "accounts@", "info.company.com", "sales@@abc.in", "purchase at abc dot com",
    "name@domain", "@nodomain.in", "finance team",
]

DATE_FORMATS = ["%Y-%m-%d", "%d/%m/%Y", "%d-%b-%Y", "%Y/%m/%d", "%d.%m.%Y"]
INVALID_DATES = ["31/02/2023", "2023-13-45", "not available", "00/00/0000", "TBD", "32-Jan-2022"]
STATUSES = ["Paid", "Pending", "Overdue", "Cancelled", "paid ", "PENDING", " Overdue"]


def _make_gstin(rng: random.Random) -> str:
    """Builds a syntactically valid 15-character GSTIN."""
    return (
        rng.choice(STATE_CODES)
        + "".join(rng.choices(string.ascii_uppercase, k=5))
        + "".join(rng.choices(string.digits, k=4))
        + rng.choice(string.ascii_uppercase)
        + rng.choice("123456789" + string.ascii_uppercase)
        + "Z"
        + rng.choice(string.digits + string.ascii_uppercase)
    )


def _typo(name: str, rng: random.Random) -> str:
    """Swaps two adjacent letters to simulate a typing error."""
    chars = list(name)
    candidates = [i for i in range(1, len(chars) - 2) if chars[i].isalpha() and chars[i + 1].isalpha()]
    if not candidates:
        return name
    i = rng.choice(candidates)
    chars[i], chars[i + 1] = chars[i + 1], chars[i]
    return "".join(chars)


def _variant(name: str, rng: random.Random) -> str:
    options = [
        name + " Ltd.", name + " Limited", name + " Pvt Ltd",
        name.upper(), name.lower(), _typo(name, rng),
    ]
    return rng.choice(options)


def _random_date(rng: random.Random) -> date:
    start = date(2018, 1, 1)
    return start + timedelta(days=rng.randint(0, 365 * 7))


def _fmt_date(d: date, rng: random.Random) -> str:
    return d.strftime(rng.choice(DATE_FORMATS))


def _email_for(name: str, rng: random.Random) -> str:
    slug = re.sub(r"[^a-z0-9]", "", name.lower().split()[0]) or "company"
    return f"{rng.choice(['accounts', 'finance', 'purchase', 'info'])}@{slug}.co.in"


def generate_customers(rng: random.Random) -> pd.DataFrame:
    others = [c for c in COMPANIES if c != "Reliance Retail"]
    base_names = ["Reliance Retail"] + rng.sample(others, 69)
    gstin_by_name = {name: _make_gstin(rng) for name in base_names}

    entries = [(name, gstin_by_name[name]) for name in base_names]
    entries.append(("Reliance Retail Ltd.", gstin_by_name["Reliance Retail"]))
    entries.append(("Relaince Retail", gstin_by_name["Reliance Retail"]))
    while len(entries) < CUSTOMER_ROWS:
        base = rng.choice(base_names[1:])
        gstin = gstin_by_name[base] if rng.random() < 0.6 else _make_gstin(rng)
        entries.append((_variant(base, rng), gstin))
    rng.shuffle(entries)

    rows = []
    for i, (name, gstin) in enumerate(entries, start=1):
        city = rng.choice(CITIES)
        roll = rng.random()
        if roll < 0.25:
            city = city.upper()
        elif roll < 0.45:
            city = city.lower()
        elif roll < 0.60:
            city = f"  {city} "
        rows.append({
            "customer_id": f"CUST{i:04d}",
            "customer_name": name,
            "gstin": gstin,
            "email": _email_for(name, rng),
            "city": city,
            "created_date": _fmt_date(_random_date(rng), rng),
        })

    idx = list(range(len(rows)))
    for i in rng.sample(idx, 8):
        rows[i]["gstin"] = ""
    for i in rng.sample(idx, 9):
        rows[i]["gstin"] = rng.choice(INVALID_GSTINS)
    for i in rng.sample(idx, 2):
        rows[i]["gstin"] = rows[i]["gstin"].lower()  # lowercase valid GSTIN: fixable by cleaning
    for i in rng.sample(idx, 8):
        rows[i]["email"] = rng.choice(INVALID_EMAILS)
    for i in rng.sample(idx, 4):
        rows[i]["email"] = ""
    for i in rng.sample(idx, 12):
        name = rows[i]["customer_name"]
        rows[i]["customer_name"] = rng.choice([f"  {name}  ", name.replace(" ", "   ", 1), f"{name} "])
    for i in rng.sample(idx, 6):
        rows[i]["created_date"] = rng.choice(INVALID_DATES)
    for i in rng.sample(idx, 2):
        rows[i]["created_date"] = ""

    return pd.DataFrame(rows, columns=["customer_id", "customer_name", "gstin", "email", "city", "created_date"])


def _fmt_amount(amount: float, rng: random.Random) -> str:
    roll = rng.random()
    if roll < 0.55:
        return f"{amount:.2f}"
    if roll < 0.75:
        return f"Rs. {amount:,.0f}"
    if roll < 0.85:
        return f"\u20b9{amount:,.2f}"
    if roll < 0.93:
        return f"INR {amount:,.2f}"
    return f"Rs.{amount:,.2f}"


def generate_invoices(rng: random.Random, customer_ids: list[str]) -> pd.DataFrame:
    n = INVOICE_ROWS
    rows = []
    for i in range(n):
        amount = round(rng.uniform(500, 500000), 2)
        rows.append({
            "invoice_id": f"INV-2024-{i + 1:04d}",
            "customer_id": rng.choice(customer_ids),
            "invoice_date": _fmt_date(_random_date(rng), rng),
            "amount": _fmt_amount(amount, rng),
            "status": rng.choice(STATUSES),
        })

    for i in rng.sample(range(n), 15):  # orphaned customer ids
        rows[i]["customer_id"] = f"CUST{rng.randint(9001, 9099)}"

    special = rng.sample(range(n), 18)
    for i in special[:5]:
        rows[i]["amount"] = f"-{rng.randint(500, 5000)}"
    for i in special[5:8]:
        rows[i]["amount"] = "0"
    for i in special[8:15]:
        rows[i]["amount"] = rng.choice(["", "NULL", None])
    for i in special[15:18]:
        rows[i]["amount"] = rng.choice(["abc", "TBD", "twelve thousand"])

    for i in rng.sample(range(n), 8):
        rows[i]["invoice_date"] = rng.choice(INVALID_DATES)
    for i in rng.sample(range(n), 5):
        rows[i]["customer_id"] = f" {str(rows[i]['customer_id']).lower()} "  # whitespace/case, fixable
    for i in rng.sample(range(1, n), 3):  # duplicate invoice ids
        rows[i]["invoice_id"] = rows[rng.randint(0, i - 1)]["invoice_id"]

    return pd.DataFrame(rows, columns=["invoice_id", "customer_id", "invoice_date", "amount", "status"])


def ensure_sample_data(force: bool = False, sample_dir: Optional[Path] = None) -> tuple[Path, Path]:
    """Creates the sample CSVs if missing (or if force=True). Returns (customers_path, invoices_path)."""
    target = Path(sample_dir) if sample_dir else SAMPLE_DIR
    customers_path = target / "customers_messy.csv"
    invoices_path = target / "invoices_messy.csv"
    target.mkdir(parents=True, exist_ok=True)

    customers_df: Optional[pd.DataFrame] = None
    if force or not customers_path.exists():
        rng = random.Random(SEED)
        customers_df = generate_customers(rng)
        customers_df.to_csv(customers_path, index=False, encoding="utf-8-sig")
    if force or not invoices_path.exists():
        rng = random.Random(SEED + 1)
        if customers_df is None:
            customers_df = pd.read_csv(customers_path, dtype=str, keep_default_na=False, encoding="utf-8-sig")
        ids = [c for c in customers_df["customer_id"].tolist() if c]
        generate_invoices(rng, ids).to_csv(invoices_path, index=False, encoding="utf-8-sig")
    return customers_path, invoices_path


if __name__ == "__main__":
    c_path, i_path = ensure_sample_data()
    print(f"Customers: {c_path}")
    print(f"Invoices:  {i_path}")
