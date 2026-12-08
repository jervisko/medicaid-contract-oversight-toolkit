# Medicaid Contract Oversight Toolkit

**Prototype of the State Medicaid Contract Oversight & Data Validation Framework**

**Live demo:** https://jervisko.github.io/medicaid-contract-oversight-toolkit/

**Try the full app:** https://medicaid-oversight-demo.onrender.com (each visitor gets a private copy of the fictional sample data; the free server can take up to a minute to wake up)

A working prototype that checks what a vendor delivered and billed against what its contract requires, before a state agency releases payment. Staff make every final decision. The software flags problems and keeps a tamper-evident record.

> **Demonstration only.** All agencies, vendors, contracts and amounts in this repository are fictional, except one publicly posted Louisiana Medicaid contract used to test the AI contract reader (`sample_data/real_contracts/`). This is an independent prototype, not affiliated with or endorsed by any government agency.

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
- AI-assisted reading of free-form contracts (.txt or .pdf) with Claude: every proposed requirement quotes its source sentence, citations come only from the verified rule library, and a person approves everything (tested on a real, publicly posted Louisiana Medicaid contract: 49 of 49 proposed requirements were real obligations, 48 of 49 quotes matched word for word, and 14 of 14 stated deadlines were read correctly; it missed about 8 service-level standards)
- Approval workflow and deliverable schedule
- A "try it yourself" web app: anyone can click through the whole workflow on their own private copy of the sample data (see `docs/DEPLOY.md` to put it online)
- Automated pre-payment checks, configurable per agency
- Tamper-evident activity log with verification
- Leadership dashboard and spreadsheet exports
- Rule library of reusable Medicaid contract obligation templates

**Not yet:** tracking service-level standards (such as call answer times), testing the AI-assisted reader on more real contracts, importing an agency's existing spreadsheets, and use with real agency data or a live pilot.

## Repository contents

- `index.html`: project page with the interactive "Try the checks" panel and demo results
- `dashboard.html`: leadership dashboard generated from the demo run
- `oversight/`: the Python toolkit (contract reading, including AI-assisted reading in `ai_extract.py`, scheduling, pre-payment checks, audit trail, dashboard)
- `oversight/rules/library.yaml`: the Medicaid obligation rule library
- `config/agency_policy.yaml`: per-agency settings for which checks block payment and which only warn
- `sample_data/`: fictional sample contracts and the demo scenario; `real_contracts/` holds the AI reader's results on a real public contract, checked by hand
- `tests/`: automated tests
- `showcase/`: builds `index.html` and `dashboard.html` from a fresh demo run
- `docs/DEVELOPMENT.md`: developer notes and module overview
- `docs/DEPLOY.md`: how to put the web app online; `Dockerfile` and `render.yaml` are the hosting files

## Running the prototype

Built with Python and SQLite. No licence costs, and it runs on an ordinary laptop with Python 3.10 or newer.

```bash
git clone https://github.com/jervisko/medicaid-contract-oversight-toolkit.git
cd medicaid-contract-oversight-toolkit
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -e ".[dev]"          # installs the toolkit and its test tools
```

```bash
python -m oversight demo         # runs the sample scenario; writes demo_output/dashboard.html
python -m pytest                 # runs the automated tests
python -m oversight verify-audit demo_output/oversight.db   # confirms the activity log is unaltered
python -m oversight library      # lists the rule library with its citations
python showcase/build.py         # rebuilds index.html and dashboard.html into showcase/site/
```

Optional web app, to try the workflow in a browser:

```bash
pip install -e ".[web]"
flask --app oversight.web run    # then open http://127.0.0.1:5000
```

Optional AI-assisted contract reading (needs an Anthropic API key in `ANTHROPIC_API_KEY`):

```bash
pip install -e ".[ai]"
python -m oversight extract path/to/contract.pdf --ai --out results.json   # proposes requirements for a person to review
```

Long contracts are read about 40 pages at a time, with a running cost estimate. Each finished part is saved in `.ai_cache/`, so a stopped run resumes without paying again. Add `--parts 2` to read only the first two parts as a cheaper test.

## Rule library note

Federal citations point to 42 CFR Part 438 (Medicaid managed care). Each one was checked line by line against the official eCFR text, current as of December 4, 2026. Administrative vendor templates reflect common state contract practice. Citations are drafting aids, not legal advice, and reporting frequencies and due dates are usually set by each state's contract unless the regulation fixes a deadline.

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
