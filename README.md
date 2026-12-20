Automated Data Quality & ERP Migration Validator



An end-to-end data quality profiling, cleaning, and financial risk quantification portal built for enterprise ERP migration workflows (such as SAP S/4HANA, Oracle, or Microsoft Dynamics implementations).
Instead of manually inspecting thousands of legacy CSV rows before cutover, this tool automates schema validation, relational integrity checks via SQL, fuzzy duplicate detection, and rupee (₹) risk calculation—generating ready-to-import ERP files alongside a multi-tab audit exception report.
🔗 Try the Live Web App: https://erp-migration-validator-ge7wuttbhmkcisvjbqjew9.streamlit.app/

Business Problem

Enterprise ERP migrations frequently stall or suffer post-launch reporting failures because legacy client data contains hidden anomalies:
• Orphaned Transactions: Invoices referencing customer_id records that no longer exist in the customer master table.
• Duplicate Master Records: Near-identical company names caused by human typos (e.g., "Infosys Limited" vs. "Infosys Limted").
• Compliance & Format Failures: Missing or malformed 15-character Indian GSTINs, invalid email addresses, impossible calendar dates (2026-02-30), negative invoice values, and currency symbols embedded in numeric columns ("Rs. 45,000").
• Lack of Business Prioritization: Traditional validation scripts output technical error logs without quantifying the actual financial value blocked by dirty records.

Key Features

1. In-Memory SQL Referential Integrity Engine (sqlite3):
	• Loads raw customer and invoice datasets into relational staging tables and executes SQL LEFT JOIN and aggregation checks to catch orphaned invoices and duplicate primary keys.
2. Automated Standardization & Cleaning:
	• Strips leading/trailing whitespace, standardizes city names to title case, converts mixed date formats into ISO YYYY-MM-DD, and sanitizes formatted currency strings into clean numeric values.
3. Fuzzy Duplicate Record Linkage (RapidFuzz):
	• Uses token_sort_ratio (>= 85% similarity threshold) to surface near-duplicate customer entities for human-in-the-loop review rather than blindly deleting valid branches.
4. Financial Value at Risk (₹) Calculator:
	• Aggregates the exact INR value trapped in blocked invoices (including invoices linked to invalid customer masters), broken down by error category.
5. Client-Ready Deliverables (One-Click Export):
	• clean_erp_ready_customers.csv & clean_erp_ready_invoices.csv: Verified, standardized records ready for immediate ERP import.
	• migration_exception_report.xlsx: Multi-tab Excel workbook (Summary, Customer_Errors, Invoice_Errors, Fuzzy_Duplicates) for finance and remediation teams.
6. Built-in Demo Data Generator:
	• Includes a one-click synthetic data generator (generate_sample_data.py) that creates realistic Indian B2B customer and invoice datasets injected with real-world anomalies.

System Architecture

Show Code
Download diagram SVG

Project Structure

Show Code
Download diagram SVG

Input Data Schema (For Custom CSV Testing)

To test with your own spreadsheets via the Upload Your Own CSVs mode, ensure your files contain these columns:
• customers.csv: customer_id, customer_name, gstin, email, city, created_date
• invoices.csv: invoice_id, customer_id, invoice_date, amount, status

Run Locally on Your Machine

1. Clone the repository:bash
git clone https://github.com/Srhii02/erp-migration-validator.git
cd erp-migration-validator
Use code with caution.
2. Install dependencies:bash
pip install -r requirements.txt
Use code with caution.
3. Launch the Streamlit app:bash
streamlit run app.py
Use code with caution.
The application will open automatically at http://localhost:8501.

Tech Stack

• Language: Python 3.10+
• Database / Querying: SQLite (In-Memory SQL), Pandas
• Entity Resolution / NLP: RapidFuzz
• Reporting & Export: OpenPyXL
• Frontend & Deployment: Streamlit, Streamlit Community Cloud
