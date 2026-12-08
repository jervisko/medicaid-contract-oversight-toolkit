# Changelog

All notable changes to the Medicaid Contract Oversight Toolkit. All data in the repository is fictional, except one publicly posted state contract used to test the AI reader.

## Unreleased

### Added
- **AI-assisted contract reading** (`oversight/ai_extract.py`, `python -m oversight extract FILE --ai`):
  Claude reads free-form contract language and proposes requirements in a fixed JSON format.
  Safeguards: every proposal stays "proposed" until a person approves it; each one must quote its
  source sentence, and quotes not found in the contract are flagged; citations and evidence lists
  come only from the verified rule library, never from the model; doubts the model raises are passed
  on to the reviewer. Long contracts are split into parts; PDF contracts are read with pypdf.
  Optional install: `pip install -e ".[ai]"`.

- **"Try it yourself" web app** (`oversight/web/`): visitors switch between Analyst, Approver and
  Viewer roles and complete six guided tasks on a private copy of the sample data (approve a
  requirement, accept a vendor report, check and decide invoice 1004, send in a wrong-price invoice,
  attempt a payment approval without permission, verify the activity log). Every action goes through
  the same service layer, rules and audit trail as the command-line toolkit. Hosting files:
  `Dockerfile`, `render.yaml`; guide: `docs/DEPLOY.md`.

- **Real-contract test of the AI reader**: run on Louisiana's executed 2011–2014 Medicaid enrollment
  broker contract with MAXIMUS (18 scanned pages, publicly posted by the state) and checked by hand.
  49 of 49 proposed requirements were real obligations, 48 of 49 quotes matched word for word, and
  14 of 14 stated deadlines were read correctly; about 8 service-level standards were missed. Results
  are in `sample_data/real_contracts/` and on the web app's new "Real contract" page, which also runs
  three simulated invoices through the pre-payment checks against that contract.

### Fixed
- Quote check no longer gives false alarms on scanned PDFs (stray spaces and soft hyphens).
- Legal citations such as "438.242(c)" no longer display as "438.242©" (font ligature).

### Known limitations
- AI-assisted reading: tested on one real contract so far; it does not yet capture service-level standards.
- Web app: hosted on a free Render instance at https://medicaid-oversight-demo.onrender.com, which sleeps when idle (first load can take up to a minute); visitor data is fictional and kept for 24 hours.

## v0.2.0 (2026-12-08)

Phase 1 working prototype.

### Added
- **Pre-payment checks:** 13 automated checks that compare what a vendor delivered and billed against
  what its contract requires (missing, late, incomplete or uncertified reports; wrong prices; arithmetic
  errors; duplicate invoices; dates outside the contract; contract maximum exceeded). Each agency sets
  which checks block payment and which only warn (`config/agency_policy.yaml`).
- **Human decisions:** contract requirements take effect only after an approver approves them. Payment
  decisions are always made by a person, and approving a flagged invoice requires a written reason.
- **Tamper-evident activity log:** every action is recorded with who did it and their role. Entries are
  hash-chained and can be verified with `python -m oversight verify-audit`.
- **Interactive leadership dashboard:** vendor filter, headline figures, delivery calendar, vendor
  scorecard, problems caught by type, expandable invoice histories, searchable activity log.
- **Project page** with an interactive "try the checks" panel, built from a real demo run
  (`python showcase/build.py`).
- **Rule library v0.2:** 17 obligation templates, 13 tied to federal Medicaid managed care rules
  (42 CFR Part 438). Adds overpayment reporting within 30 days (438.608(a)(2)) and excess payment
  reporting within 60 days (438.608(c)(3)).

### Verified
- Every federal citation in the rule library was checked line by line against the official eCFR text of
  42 CFR Part 438, current as of 2026-12-04. Several were made more precise to the paragraph level.
  Each federal entry records its verification, and a test enforces it.

### Known limitations
- Contract reading works on consistently formatted contracts only; reading free-form real-world
  contracts is in development.
- Submissions and invoices are loaded from the demo scenario; spreadsheet import is planned.
- No reviewer web screen yet; actions run from the command line.
- Not yet used with real agency data or in a pilot.

## v0.1.0 (2026-12-06, not tagged)

Initial prototype: data model, rule library draft, rule-based contract extraction, deliverable schedule,
pre-payment checks, audit trail, first dashboard, fictional sample contracts and scenario, automated tests.
