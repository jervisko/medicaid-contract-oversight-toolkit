"""Core data model: promised (contract terms) -> delivered (submissions) -> billed (invoices).

The first field of every record dataclass is its unique id; the store relies on that.
"""
from dataclasses import dataclass, field
from datetime import date

# event_driven obligations (e.g. "notify within 10 days of any change") are tracked but not scheduled.
FREQUENCIES = ("monthly", "quarterly", "annual", "one_time", "event_driven")


@dataclass
class Contract:
    contract_id: str
    agency: str
    vendor: str
    contract_type: str  # "managed_care" | "administrative"
    start_date: date
    end_date: date
    max_value: float | None = None
    rates: dict[str, float] = field(default_factory=dict)  # service code -> contracted unit rate
    source_file: str | None = None


@dataclass
class ObligationTerm:
    """One obligation pulled from a contract. Nothing goes live until a person approves it."""
    term_id: str
    contract_id: str
    title: str
    frequency: str  # one of FREQUENCIES
    due_offset_days: int = 30  # days after the end of each reporting period
    fixed_due_date: date | None = None  # for one_time obligations
    evidence: list[str] = field(default_factory=list)  # evidence types required as proof of work
    library_id: str | None = None
    citation: str | None = None
    payment_linked: bool = False  # must be accepted before related payments are released
    certification_required: bool = False
    owner: str | None = None
    source_text: str = ""
    status: str = "proposed"  # proposed | approved | rejected
    reviewed_by: str | None = None
    extraction_notes: list[str] = field(default_factory=list)  # things the reviewer should double-check


@dataclass
class Deliverable:
    """One scheduled occurrence of an approved obligation (e.g. the March monthly report)."""
    deliverable_id: str
    term_id: str
    contract_id: str
    period_start: date
    period_end: date
    due_date: date


@dataclass
class EvidenceFile:
    evidence_type: str
    filename: str


@dataclass
class Submission:
    submission_id: str
    deliverable_id: str
    submitted_on: date
    files: list[EvidenceFile] = field(default_factory=list)
    certified: bool = False  # e.g. 42 CFR 438.606 data certification attached
    accepted: bool | None = None  # None = awaiting review
    reviewed_by: str | None = None
    notes: str = ""


@dataclass
class InvoiceLine:
    service_code: str
    quantity: float
    unit_rate: float
    amount: float


@dataclass
class Invoice:
    """An invoice or other payment request (e.g. a monthly capitation release)."""
    invoice_id: str
    contract_id: str
    invoice_number: str
    period_start: date
    period_end: date
    received_on: date
    total: float
    lines: list[InvoiceLine] = field(default_factory=list)


@dataclass
class Finding:
    check_id: str
    severity: str  # "error" | "warning"
    message: str
    ref: str | None = None


@dataclass
class CheckRun:
    run_id: str
    invoice_id: str
    contract_id: str
    as_of: date
    outcome: str  # CLEAR | REVIEW | HOLD
    findings: list[Finding] = field(default_factory=list)


@dataclass
class PaymentDecision:
    decision_id: str
    invoice_id: str
    contract_id: str
    decision: str  # approve | hold | reject
    decided_by: str
    reason: str
    check_run_id: str
    override: bool = False  # approved despite a HOLD outcome
