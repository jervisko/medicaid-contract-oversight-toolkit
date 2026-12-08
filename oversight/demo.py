"""Run the fictional sample scenario end-to-end through all four steps."""
import csv
import json
from datetime import date
from pathlib import Path

from . import dashboard
from .checks import Policy
from .extract import RuleBasedExtractor
from .library import RuleLibrary
from .models import EvidenceFile, Invoice, InvoiceLine, Submission
from .service import OversightService, PermissionDenied, User
from .store import Store

SAMPLE_DIR = Path(__file__).parent.parent / "sample_data"


def _term_for(store: Store, contract_id: str, library_id: str):
    return next(t for t in store.list("term", contract_id) if t.library_id == library_id)


def load_scenario(store: Store, svc: OversightService, sc: dict, base: Path, log=print) -> None:
    """Load a scenario (contracts, term reviews and a timeline of events) through the service layer,
    so every step is role-checked and recorded in the audit trail."""
    analyst, approver = (User(**sc["users"][k]) for k in ("analyst", "approver"))
    library = RuleLibrary.load()
    extractor = RuleBasedExtractor(library)

    log(f"Rule library v{library.version}: {len(library.templates)} obligation templates")

    # Step 1 — extract, then human review
    for rel in sc["contracts"]:
        result = extractor.extract((base / rel).read_text(), source_file=rel)
        svc.propose(analyst, result)
        log(f"\n[1] Extracted {len(result.terms)} proposed terms from {rel} ({result.contract.vendor})")
        for t in result.terms:
            flag = f"  ⚠ {'; '.join(t.extraction_notes)}" if t.extraction_notes else ""
            log(f"    {t.term_id}  {t.title}  [{t.frequency}, {t.library_id}]{flag}")
    for r in sc["term_reviews"]:
        t = _term_for(store, r["contract"], r["library_id"])
        svc.review_term(approver, t.term_id, r["approve"], owner=r.get("owner"),
                        reason=r.get("reason", ""), **r.get("edits", {}))
    log(f"\n[2] Approved terms -> {len(store.list('deliverable'))} scheduled deliverables in the register")

    # Steps 2-3 — timeline of submissions, invoices, checks and decisions
    log("\n[3] Pre-payment checks")
    for ev in sc["timeline"]:
        kind = ev["type"]
        if kind == "submission":
            t = _term_for(store, ev["contract"], ev["library_id"])
            svc.record_submission(analyst, Submission(
                submission_id=ev["id"], deliverable_id=f"{t.term_id}:{ev['period_start']}",
                submitted_on=date.fromisoformat(ev["submitted_on"]),
                files=[EvidenceFile(et, fn) for et, fn in ev["files"]], certified=ev.get("certified", False)))
        elif kind == "review":
            svc.review_submission(approver, ev["id"], ev["accept"], ev.get("notes", ""))
        elif kind == "invoice":
            svc.record_invoice(analyst, Invoice(
                invoice_id=ev["id"], contract_id=ev["contract"], invoice_number=ev["number"],
                period_start=date.fromisoformat(ev["period"][0]), period_end=date.fromisoformat(ev["period"][1]),
                received_on=date.fromisoformat(ev["received_on"]), total=ev["total"],
                lines=[InvoiceLine(*ln) for ln in ev["lines"]]))
        elif kind == "check":
            run = svc.check_invoice(analyst, ev["invoice"])
            log(f"    {run.run_id:<24} {run.outcome}")
            for f in run.findings:
                log(f"        {f.severity:<7} {f.check_id:<20} {f.message}")
        elif kind == "decide":
            d = svc.decide_payment(approver, ev["invoice"], ev["decision"], ev.get("reason", ""))
            log(f"        -> decision: {d.decision}{' (OVERRIDE)' if d.override else ''} by {d.decided_by}")


def run_demo(out_dir: str | Path, scenario_path: str | Path = SAMPLE_DIR / "scenario.json",
             policy: Policy | None = None, log=print) -> dict:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    db = out / "oversight.db"
    db.unlink(missing_ok=True)
    scenario_path = Path(scenario_path)
    sc = json.loads(scenario_path.read_text())
    base = scenario_path.parent

    store = Store(str(db))
    svc = OversightService(store, policy)
    analyst, approver = (User(**sc["users"][k]) for k in ("analyst", "approver"))
    load_scenario(store, svc, sc, base, log)

    # Role-based access: an analyst cannot release payment
    try:
        svc.decide_payment(analyst, "EB-INV-1003", "approve", "trying to approve my own work")
    except PermissionDenied as e:
        log(f"\n[RBAC] Blocked and logged: {e}")

    # Step 4 — audit trail + dashboard + exports
    as_of = date.fromisoformat(sc["as_of"])
    ok, bad = store.verify_audit()
    log(f"\n[4] Audit trail: {len(store.audit_entries())} entries, hash chain {'verified' if ok else f'BROKEN at {bad}'}")
    (out / "dashboard.html").write_text(dashboard.render(store, as_of))
    with open(out / "findings.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["run_id", "invoice_id", "contract_id", "outcome", "severity", "check_id", "message", "ref"])
        for r in store.list("check_run"):
            for f in r.findings or []:
                w.writerow([r.run_id, r.invoice_id, r.contract_id, r.outcome, f.severity, f.check_id, f.message, f.ref])
    with open(out / "audit_log.csv", "w", newline="") as fh:
        entries = store.audit_entries()
        w = csv.DictWriter(fh, fieldnames=list(entries[0].keys()))
        w.writeheader()
        for e in entries:
            w.writerow({**e, "details": json.dumps(e["details"])})
    log(f"    Wrote {out / 'dashboard.html'}, findings.csv, audit_log.csv, oversight.db")
    return {"store": store, "audit_ok": ok}
