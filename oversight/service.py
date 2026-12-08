"""Application service: every action goes through here so that role checks and the
audit trail (Step 4) are applied consistently. Final decisions are always made by a person.
"""
from dataclasses import dataclass, replace
from datetime import date

from .checks import CheckContext, Policy, outcome_for, run_checks
from .extract import ExtractionResult
from .models import CheckRun, Invoice, PaymentDecision, Submission
from .schedule import build_schedule
from .store import Store

ROLE_PERMISSIONS: dict[str, set[str]] = {
    "viewer": {"view"},
    "analyst": {"view", "propose_terms", "record_submission", "record_invoice", "run_checks"},
    "approver": {"view", "approve_terms", "review_submission", "run_checks", "decide_payment"},
}
ROLE_PERMISSIONS["admin"] = set().union(*ROLE_PERMISSIONS.values())


class PermissionDenied(Exception):
    pass


@dataclass(frozen=True)
class User:
    user_id: str
    role: str


class OversightService:
    def __init__(self, store: Store, policy: Policy | None = None):
        self.store = store
        self.policy = policy or Policy.load()

    def _require(self, user: User, perm: str) -> None:
        if perm not in ROLE_PERMISSIONS.get(user.role, set()):
            self.store.audit(user.user_id, user.role, "permission_denied", "permission", perm)
            raise PermissionDenied(f"{user.user_id} ({user.role}) may not {perm}")

    def _log(self, user: User, action: str, entity: str, entity_id: str, **details):
        self.store.audit(user.user_id, user.role, action, entity, entity_id, details)

    # --- Step 1: extraction + human approval --------------------------------------
    def propose(self, user: User, result: ExtractionResult) -> None:
        self._require(user, "propose_terms")
        self.store.put(result.contract)
        self._log(user, "contract_registered", "contract", result.contract.contract_id,
                  vendor=result.contract.vendor, source_file=result.contract.source_file,
                  warnings=result.warnings)
        for t in result.terms:
            self.store.put(t)
            self._log(user, "term_proposed", "term", t.term_id, title=t.title, library_id=t.library_id,
                      notes=t.extraction_notes)

    def review_term(self, user: User, term_id: str, approve: bool, owner: str | None = None,
                    reason: str = "", **edits) -> None:
        """Approve (optionally with edits, e.g. a corrected due date) or reject a proposed term."""
        self._require(user, "approve_terms")
        term = self.store.get("term", term_id)
        if term is None:
            raise KeyError(term_id)
        before = {k: getattr(term, k) for k in edits}
        term = replace(term, **edits, owner=owner or term.owner, reviewed_by=user.user_id,
                       status="approved" if approve else "rejected")
        self.store.put(term)
        self._log(user, "term_approved" if approve else "term_rejected", "term", term_id,
                  owner=term.owner, reason=reason, edits={k: [before[k], edits[k]] for k in edits})
        if approve:
            contract = self.store.get("contract", term.contract_id)
            for d in build_schedule(contract, term):
                self.store.put(d)

    # --- Step 2: track deliverables ------------------------------------------------
    def record_submission(self, user: User, sub: Submission) -> None:
        self._require(user, "record_submission")
        if self.store.get("deliverable", sub.deliverable_id) is None:
            raise KeyError(f"unknown deliverable {sub.deliverable_id}")
        self.store.put(replace(sub, accepted=None, reviewed_by=None))
        self._log(user, "submission_recorded", "submission", sub.submission_id,
                  deliverable_id=sub.deliverable_id, submitted_on=sub.submitted_on,
                  files=[f.filename for f in sub.files], certified=sub.certified)

    def review_submission(self, user: User, submission_id: str, accept: bool, notes: str = "") -> None:
        self._require(user, "review_submission")
        sub = self.store.get("submission", submission_id)
        self.store.put(replace(sub, accepted=accept, reviewed_by=user.user_id, notes=notes))
        self._log(user, "submission_accepted" if accept else "submission_rejected", "submission",
                  submission_id, notes=notes)

    # --- Step 3: check before payment ---------------------------------------------
    def record_invoice(self, user: User, inv: Invoice) -> None:
        self._require(user, "record_invoice")
        self.store.put(inv)
        self._log(user, "invoice_received", "invoice", inv.invoice_id, number=inv.invoice_number,
                  total=inv.total, period=[inv.period_start, inv.period_end])

    def check_invoice(self, user: User, invoice_id: str) -> CheckRun:
        self._require(user, "run_checks")
        inv = self.store.get("invoice", invoice_id)
        cid = inv.contract_id
        ctx = CheckContext(
            contract=self.store.get("contract", cid),
            terms={t.term_id: t for t in self.store.list("term", cid) if t.status == "approved"},
            deliverables=self.store.list("deliverable", cid),
            submissions=[s for s in self.store.list("submission")
                         if s.deliverable_id.startswith(cid + "-")],
            invoices=self.store.list("invoice", cid),
            decisions=self.store.list("decision", cid),
        )
        findings = run_checks(inv, ctx, self.policy)
        n = len([r for r in self.store.list("check_run", cid) if r.invoice_id == invoice_id]) + 1
        run = CheckRun(run_id=f"{invoice_id}#check{n}", invoice_id=invoice_id, contract_id=cid,
                       as_of=inv.received_on, outcome=outcome_for(findings), findings=findings)
        self.store.put(run)
        self._log(user, "checks_run", "invoice", invoice_id, run_id=run.run_id, outcome=run.outcome,
                  findings=[f"{f.severity}:{f.check_id}" for f in findings])
        return run

    def decide_payment(self, user: User, invoice_id: str, decision: str, reason: str = "") -> PaymentDecision:
        self._require(user, "decide_payment")
        if decision not in ("approve", "hold", "reject"):
            raise ValueError(decision)
        runs = [r for r in self.store.list("check_run") if r.invoice_id == invoice_id]
        if not runs:
            raise ValueError("run pre-payment checks before deciding")
        run = max(runs, key=lambda r: int(r.run_id.rsplit("#check", 1)[1]))
        override = decision == "approve" and run.outcome == "HOLD"
        if override and len(reason.strip()) < 20:
            raise ValueError("approving over a HOLD requires a written justification (20+ characters)")
        if decision == "approve" and run.outcome == "REVIEW" and not reason.strip():
            raise ValueError("approving a REVIEW outcome requires a note on what was reviewed")
        n = len([d for d in self.store.list("decision") if d.invoice_id == invoice_id]) + 1
        dec = PaymentDecision(decision_id=f"{invoice_id}#decision{n}", invoice_id=invoice_id,
                              contract_id=run.contract_id, decision=decision, decided_by=user.user_id,
                              reason=reason, check_run_id=run.run_id, override=override)
        self.store.put(dec)
        self._log(user, "payment_" + decision + ("_override" if override else ""), "invoice", invoice_id,
                  check_run=run.run_id, outcome=run.outcome, reason=reason)
        return dec
