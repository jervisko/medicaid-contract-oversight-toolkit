# State Medicaid Contract Oversight & Data Validation Framework

An open, reusable toolkit that connects **what a vendor promised** in a contract, **what they delivered**,
and **what they billed**, so problems are flagged *before* payment rather than found later in an audit.

Scope: oversight of administrative vendor and managed care contracts only. It does not cover beneficiary
eligibility or medical claims adjudication.

> **Status: Phase 1 (Build).** Working demo running on **fictional** sample data. Rule library v0.2:
> every federal citation was checked against the official eCFR text of 42 CFR Part 438, current as of
> 2026-12-04. Citations are drafting aids, not legal advice; re-check them before relying on them.

## Quick start

```bash
pip install -e ".[dev]"
```

```bash
python -m oversight demo --out demo_output
```

Open `demo_output/dashboard.html` in a browser. Other commands:

```bash
python -m oversight library
```

```bash
python -m oversight extract sample_data/contracts/managed_care_contract.txt
```

```bash
python -m oversight verify-audit demo_output/oversight.db
```

```bash
python -m pytest
```

## How it works: the 4 steps

| Step | Module | Safeguard |
|---|---|---|
| 1. **Extract contract terms**: proposes deliverables, due dates, evidence and payment conditions from contract text and matches them to the rule library | `oversight/extract.py` | Terms stay `proposed` until an approver reviews, edits and approves them |
| 2. **Track every deadline**: approved terms become a dated register of deliverables, each with an owner | `oversight/schedule.py` | Role-based access (`viewer`, `analyst`, `approver`, `admin`) in `service.py` |
| 3. **Check before payment**: 13 checks on deliverables (missing, late, incomplete, uncertified, unaccepted) and invoices (math, rates, period, duplicates, contract ceiling) | `oversight/checks.py` | Severity of every check is set per agency in `config/agency_policy.yaml` |
| 4. **Maintain an audit trail**: every proposal, approval, submission, check, decision and denied action is logged, and a dashboard summarizes it | `oversight/store.py`, `oversight/dashboard.py` | The log is append-only and hash-chained, so tampering is detectable. Payment decisions are always made by a person, and approving over a HOLD requires a written justification |

Check outcomes: **CLEAR** (no findings), **REVIEW** (warnings; approval needs a note), **HOLD** (errors; approving anyway is logged as an override).

## Repository layout

```
oversight/
  models.py            data model: Contract, ObligationTerm, Deliverable, Submission, Invoice, CheckRun, PaymentDecision
  rules/library.yaml   Medicaid obligation rule library (42 CFR 438 + common administrative vendor reporting)
  library.py           load and match rule templates
  extract.py           Step 1: rule-based extractor behind an `Extractor` interface
  web/                 hosted demo: Flask app, per-visitor sandboxes, plain-language pages
  ai_extract.py        Step 1 (AI): Claude reads free-form contracts; quotes checked, citations from library only
  schedule.py          Step 2: build the deliverable register and work out each deliverable's status
  checks.py            Step 3: pre-payment checks driven by agency policy
  service.py           role checks, human approvals, audit logging
  store.py             SQLite record store + hash-chained audit log
  dashboard.py         Step 4: static HTML leadership dashboard
  demo.py, __main__.py scenario runner and CLI
config/agency_policy.yaml   per-agency check configuration
sample_data/                fictional contracts and a Jan–May 2026 scenario
tests/                      pytest suite
```

## What the demo scenario shows

Two fictional contracts: an enrollment broker (administrative) and a managed care plan.
- A clean invoice that clears and is approved.
- A capitation release **held** because encounter data lacked its 42 CFR 438.606 certification, then released after a certified resubmission.
- An invoice **held** for an incomplete monthly report, and its **duplicate** caught and rejected.
- A billed rate above the contract rate, **held**.
- A non-payment-linked overdue item (network adequacy) flagged as a warning without blocking payment.
- An analyst's attempt to approve a payment, **blocked and logged**.

## Phase 1 roadmap (Dec 2026 – Feb 2027)

- [x] Data model, rule library v0.1, extraction → approval → register → checks → audit → dashboard
- [x] Configurable agency policy; role-based access; tamper-evident audit log; tests
- [x] AI-assisted extractor for free-form contract language (`ai_extract.py`; plugs into the `Extractor` interface; output stays `proposed`)
- [ ] Run the AI extractor on real public managed care contracts and measure what it finds against a human read
- [x] Verify every federal citation against the official eCFR text (rule library v0.2)
- [ ] Expand the rule library from public managed care reporting requirements and add a source link per entry
- [ ] Import submissions and invoices from CSV/Excel (how most teams work today)
- [x] Web app for reviewers (approve terms, accept submissions, run checks, decide payments, verify the log), with a private sandbox per visitor (`oversight/web/`, `docs/DEPLOY.md`)
- [ ] Publish the demo and templates openly (choose a license)

Later phases: expert review of the data model and rules (Phase 2), a controlled pilot on one workflow (Phase 3),
and extension to CHIP and federally funded grants (Phase 4).

## Project page

```bash
python showcase/build.py
```

Builds `showcase/site/index.html` (the public project page, with an interactive checker) and
`showcase/site/dashboard.html` from a fresh run of the demo, so every number on the page comes from the software.
