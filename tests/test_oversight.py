from datetime import date
from pathlib import Path

import pytest

from oversight.checks import CheckContext, Policy, outcome_for, run_checks
from oversight.demo import SAMPLE_DIR, run_demo
from oversight.extract import RuleBasedExtractor
from oversight.library import RuleLibrary
from oversight.models import (Contract, Deliverable, EvidenceFile, Invoice, InvoiceLine, ObligationTerm,
                              PaymentDecision, Submission)
from oversight.schedule import build_schedule, periods
from oversight.service import OversightService, PermissionDenied, User
from oversight.store import Store

LIB = RuleLibrary.load()
EB_TEXT = (SAMPLE_DIR / "contracts" / "enrollment_broker_contract.txt").read_text()
MC_TEXT = (SAMPLE_DIR / "contracts" / "managed_care_contract.txt").read_text()


# --- rule library & extraction ------------------------------------------------------
def test_library_ids_unique_and_valid():
    ids = [t.id for t in LIB.templates]
    assert len(ids) == len(set(ids))
    for t in LIB.templates:
        assert t.default_frequency in ("monthly", "quarterly", "annual", "one_time", "event_driven")
        assert t.citation or t.source, f"{t.id} needs a citation or a source"
        if t.citation and "CFR" in t.citation:
            assert t.verified, f"{t.id} cites federal regulation but has no verification record"


def test_extract_contract_header_and_rates():
    r = RuleBasedExtractor(LIB).extract(EB_TEXT)
    c = r.contract
    assert c.contract_id == "DEMO-EB-2026-001"
    assert (c.start_date, c.end_date) == (date(2026, 1, 1), date(2026, 12, 31))
    assert c.max_value == 600000.0
    assert c.rates == {"ADMIN-FEE": 25000.0, "ENR-PROC": 2.5}


def test_extract_terms():
    terms = {t.library_id: t for t in RuleBasedExtractor(LIB).extract(MC_TEXT).terms}
    enc = terms["MC-ENC-01"]
    assert (enc.frequency, enc.due_offset_days) == ("monthly", 30)
    assert enc.payment_linked and enc.certification_required
    assert terms["MC-NET-01"].fixed_due_date == date(2026, 1, 15)
    assert all(t.status == "proposed" for t in terms.values())  # nothing goes live unreviewed


def test_extract_flags_unmatched_obligation():
    text = "Contract No.: X\nTerm: January 1, 2026 through June 30, 2026\n\nThe Contractor shall deliver a widget inventory."
    (t,) = RuleBasedExtractor(LIB).extract(text).terms
    assert t.library_id is None and t.extraction_notes


# --- scheduling ---------------------------------------------------------------------
def test_periods_quarterly_clipped_to_term():
    ps = periods("quarterly", date(2026, 2, 15), date(2026, 8, 31))
    assert ps[0] == (date(2026, 2, 15), date(2026, 3, 31))
    assert ps[-1] == (date(2026, 7, 1), date(2026, 8, 31))


def test_unapproved_terms_are_not_scheduled():
    c = Contract("C", "A", "V", "administrative", date(2026, 1, 1), date(2026, 12, 31))
    t = ObligationTerm("C-T01", "C", "Report", "monthly", due_offset_days=15)
    assert build_schedule(c, t) == []
    t.status = "approved"
    ds = build_schedule(c, t)
    assert len(ds) == 12 and ds[0].due_date == date(2026, 2, 15)


# --- pre-payment checks -------------------------------------------------------------
def _ctx(sub=None, invoices=(), decisions=()):
    c = Contract("C", "A", "V", "administrative", date(2026, 1, 1), date(2026, 12, 31), 100000.0, {"FEE": 10.0})
    t = ObligationTerm("C-T01", "C", "Monthly report", "monthly", 15, evidence=["report", "data file"],
                       payment_linked=True, status="approved")
    d = Deliverable("C-T01:2026-01-01", "C-T01", "C", date(2026, 1, 1), date(2026, 1, 31), date(2026, 2, 15))
    return CheckContext(c, {t.term_id: t}, [d], [sub] if sub else [], list(invoices), list(decisions))


def _inv(id_="I1", number="1", total=1000.0, rate=10.0, qty=100, received=date(2026, 2, 20)):
    return Invoice(id_, "C", number, date(2026, 1, 1), date(2026, 1, 31), received, total,
                   [InvoiceLine("FEE", qty, rate, qty * rate)])


def _ids(findings):
    return {f.check_id for f in findings}


def test_clean_invoice_clears():
    sub = Submission("S1", "C-T01:2026-01-01", date(2026, 2, 10),
                     [EvidenceFile("report", "r.pdf"), EvidenceFile("data file", "d.csv")], accepted=True)
    inv = _inv()
    f = run_checks(inv, _ctx(sub, [inv]), Policy.load())
    assert f == [] and outcome_for(f) == "CLEAR"


def test_missing_deliverable_holds_payment():
    inv = _inv()
    f = run_checks(inv, _ctx(None, [inv]), Policy.load())
    assert "DEL-MISSING" in _ids(f) and outcome_for(f) == "HOLD"


def test_late_and_incomplete_submission():
    sub = Submission("S1", "C-T01:2026-01-01", date(2026, 2, 18), [EvidenceFile("report", "r.pdf")], accepted=True)
    inv = _inv()
    assert {"DEL-LATE", "DEL-EVIDENCE"} <= _ids(run_checks(inv, _ctx(sub, [inv]), Policy.load()))


def test_invoice_rate_math_and_duplicate():
    a = _inv("I1", "1", received=date(2026, 2, 1))
    b = Invoice("I2", "C", "1", date(2026, 1, 1), date(2026, 1, 31), date(2026, 2, 2), 999.0,
                [InvoiceLine("FEE", 100, 11.0, 1000.0)])
    ids = _ids(run_checks(b, _ctx(None, [a, b]), Policy.load()))
    assert {"INV-RATE", "INV-MATH", "INV-DUPLICATE"} <= ids


def test_ceiling_uses_latest_approved_decisions():
    prior = _inv("I0", "0", total=99500.0, qty=9950, received=date(2026, 2, 1))
    inv = _inv("I1", "1")
    approve = PaymentDecision("I0#decision1", "I0", "C", "approve", "u", "", "r")
    assert "INV-CEILING" in _ids(run_checks(inv, _ctx(None, [prior, inv], [approve]), Policy.load()))
    reversed_ = PaymentDecision("I0#decision2", "I0", "C", "hold", "u", "", "r")
    assert "INV-CEILING" not in _ids(run_checks(inv, _ctx(None, [prior, inv], [approve, reversed_]), Policy.load()))


def test_policy_can_disable_or_downgrade_checks():
    p = Policy.load()
    p.checks["DEL-MISSING"] = "off"
    inv = _inv()
    assert "DEL-MISSING" not in _ids(run_checks(inv, _ctx(None, [inv]), p))


# --- service: RBAC, human decisions, audit ------------------------------------------
@pytest.fixture
def svc():
    store = Store()
    s = OversightService(store)
    s.propose(User("a", "analyst"), RuleBasedExtractor(LIB).extract(EB_TEXT))
    return s


def test_analyst_cannot_approve_terms_and_denial_is_logged(svc):
    with pytest.raises(PermissionDenied):
        svc.review_term(User("a", "analyst"), "DEMO-EB-2026-001-T01", True)
    assert svc.store.audit_entries()[-1]["action"] == "permission_denied"


def test_override_of_hold_requires_justification(svc):
    approver, analyst = User("b", "approver"), User("a", "analyst")
    svc.review_term(approver, "DEMO-EB-2026-001-T01", True)
    svc.record_invoice(analyst, Invoice("I1", "DEMO-EB-2026-001", "1", date(2026, 1, 1), date(2026, 1, 31),
                                        date(2026, 2, 20), 25000.0, [InvoiceLine("ADMIN-FEE", 1, 25000.0, 25000.0)]))
    assert svc.check_invoice(analyst, "I1").outcome == "HOLD"  # January report never submitted
    with pytest.raises(ValueError):
        svc.decide_payment(approver, "I1", "approve", "ok")
    d = svc.decide_payment(approver, "I1", "approve", "Report received by email 2/14; upload pending IT fix.")
    assert d.override and svc.store.audit_entries()[-1]["action"] == "payment_approve_override"


def test_audit_chain_detects_tampering(tmp_path):
    db = tmp_path / "t.db"
    s = Store(str(db))
    for i in range(3):
        s.audit("u", "admin", "act", "x", str(i), {"n": i})
    assert s.verify_audit() == (True, None)
    s.conn.execute("DROP TRIGGER audit_no_update")  # simulate someone with direct DB access
    s.conn.execute("UPDATE audit_log SET details='{\"n\": 99}' WHERE seq=2")
    assert s.verify_audit() == (False, 2)


def test_demo_runs_end_to_end(tmp_path):
    res = run_demo(tmp_path, log=lambda *a: None)
    assert res["audit_ok"]
    assert (tmp_path / "dashboard.html").stat().st_size > 5000
    decisions = {d.decision_id: d.decision for d in res["store"].list("decision")}
    assert decisions["EB-INV-1002-R#decision1"] == "reject"
    assert decisions["EB-INV-1002#decision2"] == "approve"
