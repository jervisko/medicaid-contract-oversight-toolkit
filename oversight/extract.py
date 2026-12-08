"""Step 1 — Extract contract terms.

Every extractor returns *proposed* terms only. Nothing is tracked or used in payment checks
until a person with the approver role reviews and approves it (see service.OversightService).

`RuleBasedExtractor` is a transparent baseline that works offline on consistently drafted
contracts. An AI-assisted extractor (for free-form contract language) can implement the same
`Extractor` protocol and drop in without changing anything downstream.
"""
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Protocol

from .library import RuleLibrary
from .models import Contract, ObligationTerm

OBLIGATION_VERBS = re.compile(r"\bshall\s+(submit|deliver|provide|notify)\b", re.I)
TITLE_SUBMIT = re.compile(
    r"shall\s+(?:submit|deliver|provide)\s+(?:to the agency\s+)?(?:a |an |the |its |complete )?"
    r"(?P<t>.+?)(?=\s+(?:to the agency|within|no later than|by|demonstrating)\b|[.,;]|$)", re.I)
TITLE_NOTIFY = re.compile(
    r"shall\s+notify\s+the\s+\w+\s+(?:in writing\s+)?of\s+(?:any\s+)?(?P<t>.+?)(?=\s+(?:within|no later than)\b|[.,;]|$)",
    re.I)
DATE_PAT = r"(January|February|March|April|May|June|July|August|September|October|November|December)\s+\d{1,2},\s+\d{4}"
FIXED_DUE = re.compile(rf"(?:no later than|on or before|by)\s+({DATE_PAT})", re.I)
WITHIN_DAYS = re.compile(r"within\s+(\d+)\s+(?:calendar\s+|business\s+)?days", re.I)
RATE_LINE = re.compile(r"^Rate:\s*([A-Z0-9-]+)\s*(?:\([^)]*\))?\s*=\s*\$([\d,]+(?:\.\d+)?)", re.M)


def read_contract(path: str) -> str:
    """Read a contract from a .txt or .pdf file (PDF needs the optional pypdf package)."""
    if str(path).lower().endswith(".pdf"):
        try:
            from pypdf import PdfReader
        except ImportError as e:
            raise RuntimeError('Reading PDF contracts needs pypdf: pip install -e ".[ai]"') from e
        pages = [pg.extract_text() or "" for pg in PdfReader(path).pages]
        text = "\n\n".join(pages)
        if not text.strip():
            raise RuntimeError(f"{path} has no text layer (scanned image?); run OCR first.")
        return text
    with open(path, encoding="utf-8", errors="replace") as fh:
        return fh.read()


def parse_date(text: str) -> date:
    return datetime.strptime(text.strip(), "%B %d, %Y").date()


def parse_money(text: str) -> float:
    return float(text.replace("$", "").replace(",", "").strip())


def _header(text: str, label: str) -> str | None:
    m = re.search(rf"^{re.escape(label)}:\s*(.+)$", text, re.M)
    return m.group(1).strip() if m else None


@dataclass
class ExtractionResult:
    contract: Contract
    terms: list[ObligationTerm] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


class Extractor(Protocol):
    def extract(self, text: str, source_file: str | None = None) -> ExtractionResult: ...


class RuleBasedExtractor:
    def __init__(self, library: RuleLibrary):
        self.library = library

    def extract(self, text: str, source_file: str | None = None) -> ExtractionResult:
        warnings: list[str] = []
        contract = self._contract_header(text, source_file, warnings)
        terms = []
        paragraphs = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
        for para in paragraphs:
            if OBLIGATION_VERBS.search(para):
                terms.append(self._term(contract, para, len(terms) + 1))
        if not terms:
            warnings.append("No obligations found; review the contract manually.")
        return ExtractionResult(contract=contract, terms=terms, warnings=warnings)

    # ------------------------------------------------------------------------------
    def _contract_header(self, text: str, source_file: str | None, warnings: list[str]) -> Contract:
        term = _header(text, "Term")
        start = end = None
        if term and " through " in term:
            a, b = term.split(" through ", 1)
            start, end = parse_date(a), parse_date(b)
        else:
            warnings.append("Contract term (start/end dates) not found.")
        max_value = _header(text, "Maximum Contract Value")
        rates = {code: parse_money(amt) for code, amt in RATE_LINE.findall(text)}
        if not rates:
            warnings.append("No unit rates found; invoice rate checks will flag every line.")
        return Contract(
            contract_id=_header(text, "Contract No.") or "UNKNOWN",
            agency=_header(text, "Agency") or "",
            vendor=_header(text, "Contractor") or "",
            contract_type=(_header(text, "Contract Type") or "administrative").lower(),
            start_date=start or date.min,
            end_date=end or date.max,
            max_value=parse_money(max_value) if max_value else None,
            rates=rates,
            source_file=source_file,
        )

    def _term(self, contract: Contract, para: str, n: int) -> ObligationTerm:
        notes: list[str] = []
        low = para.lower()
        tmpl = self.library.match(para, contract.contract_type)
        if tmpl is None:
            notes.append("No rule library match; evidence and citation need manual entry.")

        m = (TITLE_NOTIFY if OBLIGATION_VERBS.search(para).group(1).lower() == "notify" else TITLE_SUBMIT).search(para)
        title = m.group("t").strip() if m else (tmpl.title if tmpl else para[:60])
        title = title[0].upper() + title[1:]

        fixed = FIXED_DUE.search(para)
        if fixed:
            frequency, fixed_due = "one_time", parse_date(fixed.group(1))
        else:
            fixed_due = None
            if re.search(r"\beach month\b|\bmonthly\b", low):
                frequency = "monthly"
            elif re.search(r"\beach (?:calendar )?quarter\b|\bquarterly\b", low):
                frequency = "quarterly"
            elif re.search(r"\bannual(?:ly)?\b|\beach (?:contract |calendar )?year\b", low):
                frequency = "annual"
            elif "notify" in low or "of the change" in low:
                frequency = "event_driven"
            else:
                frequency = tmpl.default_frequency if tmpl else "one_time"
                notes.append(f"Frequency not stated; assumed '{frequency}'.")

        within = WITHIN_DAYS.search(para)
        if within:
            offset = int(within.group(1))
        else:
            offset = tmpl.default_due_offset_days if tmpl else 30
            if frequency not in ("one_time", "event_driven"):
                notes.append(f"Due timing not stated; assumed {offset} days after period end.")

        payment_linked = "condition of payment" in low or (tmpl.payment_linked if tmpl else False)
        if tmpl and tmpl.payment_linked and "condition of payment" not in low:
            notes.append("Library marks this payment-linked, but the contract text does not; confirm.")

        return ObligationTerm(
            term_id=f"{contract.contract_id}-T{n:02d}",
            contract_id=contract.contract_id,
            title=title,
            frequency=frequency,
            due_offset_days=offset,
            fixed_due_date=fixed_due,
            evidence=list(tmpl.evidence) if tmpl else ["deliverable document"],
            library_id=tmpl.id if tmpl else None,
            citation=tmpl.citation if tmpl else None,
            payment_linked=payment_linked,
            certification_required=("certif" in low) or (tmpl.certification_required if tmpl else False),
            source_text=para,
            extraction_notes=notes,
        )
