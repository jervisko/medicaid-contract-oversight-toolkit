"""Step 3 — Check before payment.

Compares what was promised (approved terms), delivered (submissions) and billed (invoice)
and returns findings. The outcome is a recommendation; a person makes the payment decision.
"""
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

import yaml

from .models import Contract, Deliverable, Finding, Invoice, ObligationTerm, PaymentDecision, Submission
from .schedule import latest_submission

DEFAULT_POLICY = Path(__file__).parent.parent / "config" / "agency_policy.yaml"


@dataclass
class Policy:
    checks: dict[str, str] = field(default_factory=dict)
    late_grace_days: int = 0
    amount_tolerance: float = 0.01
    downgrade_unlinked: bool = True

    @classmethod
    def load(cls, path: str | Path = DEFAULT_POLICY) -> "Policy":
        return cls(**yaml.safe_load(Path(path).read_text()))

    def severity(self, check_id: str) -> str:
        return self.checks.get(check_id, "error")


@dataclass
class CheckContext:
    contract: Contract
    terms: dict[str, ObligationTerm]  # approved terms by id
    deliverables: list[Deliverable]
    submissions: list[Submission]
    invoices: list[Invoice]  # all invoices on the contract (including this one)
    decisions: list[PaymentDecision]


def latest_decisions(decisions: list[PaymentDecision]) -> dict[str, str]:
    """invoice_id -> most recent decision ("approve" | "hold" | "reject")."""
    out: dict[str, str] = {}
    for d in sorted(decisions, key=lambda d: (d.invoice_id, int(d.decision_id.rsplit("#decision", 1)[1]))):
        out[d.invoice_id] = d.decision
    return out


def outcome_for(findings: list[Finding]) -> str:
    if any(f.severity == "error" for f in findings):
        return "HOLD"
    return "REVIEW" if findings else "CLEAR"


def _overlaps(a0: date, a1: date, b0: date, b1: date) -> bool:
    return a0 <= b1 and b0 <= a1


def run_checks(invoice: Invoice, ctx: CheckContext, policy: Policy) -> list[Finding]:
    findings: list[Finding] = []

    def add(check_id: str, message: str, ref: str | None = None, linked: bool = True):
        sev = policy.severity(check_id)
        if sev == "off":
            return
        if sev == "error" and not linked and policy.downgrade_unlinked:
            sev = "warning"
        findings.append(Finding(check_id, sev, message, ref))

    _check_deliverables(invoice, ctx, policy, add)
    _check_invoice(invoice, ctx, policy, add)
    return findings


def _check_deliverables(invoice: Invoice, ctx: CheckContext, policy: Policy, add) -> None:
    as_of = invoice.received_on
    for d in sorted(ctx.deliverables, key=lambda x: (x.due_date, x.deliverable_id)):
        term = ctx.terms.get(d.term_id)
        if term is None or d.due_date > as_of:
            continue  # not yet due when the invoice arrived
        sub = latest_submission(d.deliverable_id, ctx.submissions)
        accepted = sub is not None and sub.accepted is True
        # In scope: anything still outstanding, plus accepted work for the period being billed.
        if accepted and not _overlaps(d.period_start, d.period_end, invoice.period_start, invoice.period_end):
            continue
        label = f"{term.title} ({d.period_start:%b %d}–{d.period_end:%b %d, %Y}, due {d.due_date:%b %d})"
        linked = term.payment_linked

        if sub is None:
            if linked:
                add("DEL-MISSING", f"Not submitted: {label}", d.deliverable_id)
            else:
                add("DEL-UNLINKED-OVERDUE", f"Overdue (not payment-linked): {label}", d.deliverable_id, linked=False)
            continue

        late_by = (sub.submitted_on - d.due_date).days
        if late_by > policy.late_grace_days:
            add("DEL-LATE", f"Submitted {late_by} day(s) late: {label}", d.deliverable_id, linked)
        provided = {f.evidence_type for f in sub.files}
        missing = [e for e in term.evidence if e not in provided and e != "certification"]
        if missing:
            add("DEL-EVIDENCE", f"Missing evidence {missing}: {label}", d.deliverable_id, linked)
        if term.certification_required and not sub.certified:
            add("DEL-CERT", f"Required certification not provided: {label}", d.deliverable_id, linked)
        if sub.accepted is False:
            add("DEL-REJECTED", f"Latest submission rejected by reviewer: {label}", d.deliverable_id, linked)
        elif sub.accepted is None and linked:
            add("DEL-UNACCEPTED", f"Submitted but not yet accepted: {label}", d.deliverable_id)


def _check_invoice(invoice: Invoice, ctx: CheckContext, policy: Policy, add) -> None:
    c, tol = ctx.contract, policy.amount_tolerance

    if invoice.period_start < c.start_date or invoice.period_end > c.end_date:
        add("INV-PERIOD", f"Service period {invoice.period_start}–{invoice.period_end} is outside "
                          f"contract term {c.start_date}–{c.end_date}")

    line_sum = 0.0
    for i, ln in enumerate(invoice.lines, 1):
        line_sum += ln.amount
        if abs(ln.quantity * ln.unit_rate - ln.amount) > tol:
            add("INV-MATH", f"Line {i} ({ln.service_code}): {ln.quantity:g} x ${ln.unit_rate:,.2f} "
                            f"!= ${ln.amount:,.2f}")
        if ln.service_code not in c.rates:
            add("INV-UNKNOWN-SERVICE", f"Line {i}: service code {ln.service_code} is not in the contract")
        elif abs(ln.unit_rate - c.rates[ln.service_code]) > tol:
            add("INV-RATE", f"Line {i} ({ln.service_code}): billed ${ln.unit_rate:,.2f}, "
                            f"contract rate ${c.rates[ln.service_code]:,.2f}")
    if abs(line_sum - invoice.total) > tol:
        add("INV-MATH", f"Line items sum to ${line_sum:,.2f} but invoice total is ${invoice.total:,.2f}")

    latest = latest_decisions(ctx.decisions)
    rejected = {i for i, d in latest.items() if d == "reject"}
    earlier = [o for o in ctx.invoices
               if o.invoice_id != invoice.invoice_id and o.invoice_id not in rejected
               and (o.received_on, o.invoice_id) < (invoice.received_on, invoice.invoice_id)]
    for o in earlier:
        if o.invoice_number == invoice.invoice_number:
            add("INV-DUPLICATE", f"Invoice number {invoice.invoice_number} already received as {o.invoice_id}")
        elif (o.period_start, o.period_end) == (invoice.period_start, invoice.period_end) \
                and abs(o.total - invoice.total) <= tol:
            add("INV-DUPLICATE", f"Same service period and amount as {o.invoice_id}")

    if c.max_value is not None:
        approved_ids = {i for i, d in latest.items() if d == "approve"} - {invoice.invoice_id}
        paid = sum(o.total for o in ctx.invoices if o.invoice_id in approved_ids)
        if paid + invoice.total > c.max_value + tol:
            add("INV-CEILING", f"Approved ${paid:,.2f} + this ${invoice.total:,.2f} exceeds contract "
                               f"maximum ${c.max_value:,.2f}")
