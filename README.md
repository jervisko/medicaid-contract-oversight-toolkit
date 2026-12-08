# Medicaid Contract Oversight Toolkit

**Prototype of the State Medicaid Contract Oversight & Data Validation Framework**

**Live demo:** https://jervisko.github.io/medicaid-contract-oversight-toolkit/

A working prototype that checks what a vendor delivered and billed against what its contract requires, before a state agency releases payment. Staff make every final decision. The software flags problems and keeps a tamper-evident record.

> **Demonstration only.** All agencies, vendors, contracts and amounts in this repository are fictional. This is an independent prototype, not affiliated with or endorsed by any government agency.

## The problem

State Medicaid agencies pay contracted health plans and administrative vendors under contracts that require specific reports, data files and deadlines. Federal rules (42 CFR Part 438) require states to monitor these contracts. In practice, obligations are often tracked across email, spreadsheets and shared folders, so late or missing deliverables and billing mismatches can go unnoticed until an audit, after payment has gone out.

## How it works

The toolkit links three records most agencies keep in separate places: the **contract** (what was promised), **vendor submissions** (what was delivered) and **invoices** (what was billed).

| Step | What happens | Safeguard |
|---|---|---|
| 1. Read the contract | Pulls out required reports, due dates, proof needed and payment conditions, and matches them to the rule library | Nothing takes effect until a staff approver approves it |
| 2. Track every deadline | Builds a dated schedule of deliverables with named owners | Role-based access: analysts record, approvers decide |
| 3. Check before payment | Checks each invoice for missing, late or incomplete reports, wrong prices, arithmetic errors, duplicates, dates outside the contract and budget overruns | Each agency sets which checks block payment and which only warn |
| 4. Keep the record | Logs every action and summarizes it on a leadership dashboard | Log entries are chained, so later edits are detectable; overriding a flag requires a written reason |

## What works today (Phase 1 prototype)

- Contract reading for consistently formatted contracts
- Approval workflow and deliverable schedule
- Automated pre-payment checks, configurable per agency
- Tamper-evident activity log with verification
- Leadership dashboard and spreadsheet exports
- Rule library of reusable Medicaid contract obligation templates

**Not yet:** reading free-form real-world contracts (AI-assisted step planned), importing an agency's existing spreadsheets, a web screen for reviewers, and use with real agency data or a live pilot.

## Repository contents

- `index.html`: project page with the interactive "Try the checks" panel and demo results
- `dashboard.html`: leadership dashboard generated from the demo run
- *(add your Python source folder, sample data and tests here)*

## Running the prototype

Built with Python and SQLite. No licence costs, and it runs on an ordinary laptop.

```bash
# Replace with your project's actual commands
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python run_demo.py               # runs the sample scenario and rebuilds the pages
python -m pytest                 # runs the automated tests
```

## Rule library note

Federal citations point to 42 CFR Part 438 (Medicaid managed care). Administrative vendor templates reflect common state contract practice. Citations are drafting aids, not legal advice, and reporting frequencies and due dates are usually set by each state's contract.

## Roadmap

| Phase | When | What |
|---|---|---|
| 1. Build | Dec 2026 – Feb 2027 | Working demo and first rule library, shared openly (in progress) |
| 2. Expert review | Mar – May 2027 | Refine the data model and rules with healthcare, compliance and data professionals |
| 3. Controlled pilot | Jun – Dec 2027 | Test one workflow with a partner agency, plan or vendor |
| 4. Extend | 2028 onward | CHIP, other state health programs and federally funded grants |

## Author

Jervis Ohikhuare, PMP, CSM · [LinkedIn](https://www.linkedin.com/in/jervis-ohikhuare) · jervis.ohikhuare@gmail.com

## License

MIT License. See `LICENSE`.
