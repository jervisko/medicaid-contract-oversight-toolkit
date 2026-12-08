"""Step 1, AI-assisted: read free-form contract language with Claude.

`LLMExtractor` implements the same `Extractor` protocol as `RuleBasedExtractor`, so everything
downstream (human approval, scheduling, pre-payment checks, audit trail) is unchanged.

Safeguards, because a model can be wrong:
  * Every term comes back as status "proposed". Nothing is tracked or used in a payment check
    until a person with the approver role reviews and approves it.
  * The model must quote the contract sentence each obligation comes from. The quote is checked
    against the contract text; if it cannot be found, the term is flagged for the reviewer.
  * Citations and evidence lists are never taken from the model. They come only from the
    verified rule library, matched by the library id the model suggests (checked to exist).
  * Every term carries a note saying it was proposed by AI, plus any doubts the model raised.

Requires the optional packages:  pip install -e ".[ai]"   (anthropic; pypdf for PDF contracts)
Credentials: the Anthropic SDK's usual sources, e.g. the ANTHROPIC_API_KEY environment variable.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from datetime import date

from .extract import ExtractionResult
from .library import RuleLibrary
from .models import FREQUENCIES, Contract, ObligationTerm

DEFAULT_MODEL = "claude-opus-5-5"
# Long contracts are read in parts of about 40 pages (~4 characters per token), so that the list of
# obligations for each part fits comfortably in one answer. A part whose answer is still cut off is
# split in half and read again, down to MIN_CHARS_PER_CALL.
MAX_CHARS_PER_CALL = 150_000
MIN_CHARS_PER_CALL = 15_000
# Approximate prices for the default model, US$ per million tokens (input, output), used only to
# show a running cost estimate while a contract is read.
PRICE_PER_MTOK = {"claude-opus-5-5": (4.0, 20.0)}
AI_NOTE = "Proposed by AI from the contract text; check against the quoted source before approving."


class AIExtractionError(RuntimeError):
    """The model could not produce a usable answer (refused, cut off, or malformed)."""


class AnswerCutOff(AIExtractionError):
    """The answer hit the length limit; the part should be read in smaller pieces."""


SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["contract", "obligations"],
    "properties": {
        "contract": {
            "type": "object",
            "additionalProperties": False,
            "required": ["contract_id", "agency", "vendor", "contract_type", "start_date", "end_date",
                         "max_value", "rates"],
            "properties": {
                "contract_id": {"type": "string", "description": "Contract number; empty if not stated"},
                "agency": {"type": "string"},
                "vendor": {"type": "string", "description": "The contractor / health plan"},
                "contract_type": {"type": "string", "enum": ["managed_care", "administrative"]},
                "start_date": {"type": "string", "description": "YYYY-MM-DD, or empty if not stated"},
                "end_date": {"type": "string", "description": "YYYY-MM-DD, or empty if not stated"},
                "max_value": {"type": "string", "description": "Maximum contract value as digits, e.g. "
                                                               "600000.00; empty if not stated"},
                "rates": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "additionalProperties": False,
                        "required": ["code", "description", "amount"],
                        "properties": {
                            "code": {"type": "string", "description": "Billing code; invent a short "
                                                                      "UPPER-CASE code if none is given"},
                            "description": {"type": "string"},
                            "amount": {"type": "number"},
                        },
                    },
                },
            },
        },
        "obligations": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["title", "frequency", "due_offset_days", "fixed_due_date", "payment_linked",
                             "certification_required", "library_id", "source_quote", "reviewer_notes"],
                "properties": {
                    "title": {"type": "string", "description": "Short plain-English name of the deliverable"},
                    "frequency": {"type": "string", "enum": list(FREQUENCIES)},
                    "due_offset_days": {"type": "integer", "description": "Days after the end of each "
                                        "reporting period (or after the triggering event) it is due"},
                    "fixed_due_date": {"type": "string", "description": "YYYY-MM-DD for one_time "
                                       "obligations with a calendar due date, else empty"},
                    "payment_linked": {"type": "boolean", "description": "True only if the contract makes "
                                       "this a condition of payment or ties payment/withholds to it"},
                    "certification_required": {"type": "boolean"},
                    "library_id": {"type": "string", "description": "Best matching rule library id from "
                                   "the list given, or empty if none fits"},
                    "source_quote": {"type": "string", "description": "The exact sentence(s) from the "
                                     "contract creating this obligation, copied word for word"},
                    "reviewer_notes": {"type": "array", "items": {"type": "string"},
                                       "description": "Anything ambiguous or assumed that a human "
                                                      "reviewer should double-check"},
                },
            },
        },
    },
}

SYSTEM = """You help state Medicaid agency staff turn a contract into a checklist of deliverables.
Read the contract and list every obligation the contractor has to submit, deliver, report, certify or
notify the agency about. Leave out obligations of the agency itself and general conduct clauses with no
deliverable.

Rules:
- Copy source_quote word for word from the contract. Never paraphrase it.
- Only state what the contract says. When the contract does not state a frequency or a deadline, make a
  reasonable assumption and say so in reviewer_notes.
- Mark payment_linked only when the text ties payment to the deliverable.
- Pick library_id only from the rule library list below, and only if it clearly fits.
- Everything you return is a proposal that a person will review before it is used."""


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s.replace("’", "'").replace("“", '"').replace("”", '"')).strip().lower()


def _compact(s: str) -> str:
    """Text for the quote check: scanned PDFs break words with stray spaces and
    soft hyphens ("pro\u00ad activ e"), so compare without any spacing."""
    return re.sub(r"[\s\u00ad]+", "", _norm(s))


def _date(s: str) -> date | None:
    try:
        return date.fromisoformat(s.strip()) if s and s.strip() else None
    except ValueError:
        return None


def _money(s: str) -> float | None:
    try:
        return float(re.sub(r"[^\d.]", "", s)) if s and re.search(r"\d", s) else None
    except ValueError:
        return None


def chunk_text(text: str, limit: int | None = None) -> list[str]:
    """Split on blank lines into pieces no longer than `limit` characters (paragraphs are kept whole
    unless a single paragraph is itself too long)."""
    limit = limit or MAX_CHARS_PER_CALL
    if len(text) <= limit:
        return [text]
    chunks, cur = [], ""
    for para in re.split(r"(\n\s*\n)", text):
        if len(cur) + len(para) > limit and cur:
            chunks.append(cur)
            cur = ""
        while len(para) > limit:
            chunks.append(para[:limit])
            para = para[limit:]
        cur += para
    if cur.strip():
        chunks.append(cur)
    return chunks


class LLMExtractor:
    """Propose contract terms with Claude. Same interface as RuleBasedExtractor."""

    def __init__(self, library: RuleLibrary, client=None, model: str = DEFAULT_MODEL,
                 effort: str = "high", use_fallbacks: bool = True, progress=None,
                 cache_dir: str | Path | None = None, max_parts: int | None = None):
        self.library = library
        self.model = model
        self.effort = effort
        self.use_fallbacks = use_fallbacks
        self.progress = progress or (lambda msg: None)
        self.cache_dir = Path(cache_dir) if cache_dir else None  # saved answers, so a stopped run can resume
        self.max_parts = max_parts  # read only the first N parts (a cheaper partial test)
        self.spent = 0.0  # estimated US$ for this run (answers loaded from the cache cost nothing)
        if client is None:
            try:
                import anthropic
            except ImportError as e:  # pragma: no cover - depends on the environment
                raise AIExtractionError('AI extraction needs the anthropic package: pip install -e ".[ai]"') from e
            client = anthropic.Anthropic()
        self.client = client

    # ------------------------------------------------------------------------------
    def _library_list(self) -> str:
        return "\n".join(f"- {t.id}: {t.title} (applies to: {', '.join(t.applies_to)})"
                         for t in self.library.templates)

    def _cache_path(self, text: str) -> Path | None:
        if not self.cache_dir:
            return None
        key = hashlib.sha256(json.dumps([self.model, self.effort, SYSTEM, self._library_list(), SCHEMA, text],
                                        sort_keys=True).encode()).hexdigest()[:32]
        return self.cache_dir / f"{key}.json"

    def _ask(self, text: str, part: int, parts: int) -> dict:
        cached = self._cache_path(text)
        if cached and cached.exists():
            self.progress(f"  Part {part}: using the answer saved from an earlier run (no cost).")
            return json.loads(cached.read_text(encoding="utf-8"))
        answer = self._ask_model(text, part, parts)
        if cached:
            cached.parent.mkdir(parents=True, exist_ok=True)
            cached.write_text(json.dumps(answer), encoding="utf-8")
        return answer

    def _ask_model(self, text: str, part: int, parts: int) -> dict:
        where = f" This is part {part} of {parts} of the contract." if parts > 1 else ""
        request = dict(
            model=self.model,
            max_tokens=128000,
            system=SYSTEM + "\n\nRule library:\n" + self._library_list(),
            messages=[{"role": "user", "content": f"<contract>\n{text}\n</contract>\n\n"
                                                  f"List the contractor's obligations.{where}"}],
            thinking={"type": "adaptive"},
            output_config={"effort": self.effort, "format": {"type": "json_schema", "schema": SCHEMA}},
        )
        if self.use_fallbacks:  # if the model declines, the API retries on its chosen fallback model
            stream = self.client.beta.messages.stream(
                betas=["server-side-fallback-2026-07-01"], fallbacks="default", **request)
        else:
            stream = self.client.messages.stream(**request)
        with stream as s:
            msg = s.get_final_message()
        usage = getattr(msg, "usage", None)
        if usage is not None and self.model in PRICE_PER_MTOK:
            pin, pout = PRICE_PER_MTOK[self.model]
            cost = (getattr(usage, "input_tokens", 0) or 0) * pin / 1e6 + (getattr(usage, "output_tokens", 0) or 0) * pout / 1e6
            self.spent += cost
            self.progress(f"  Part {part}: done, about ${cost:.2f} (run total about ${self.spent:.2f}).")
        if msg.stop_reason == "refusal":
            raise AIExtractionError("The model declined to read this contract.")
        if msg.stop_reason == "max_tokens":
            raise AnswerCutOff("The answer was cut off at the length limit.")
        raw = "".join(b.text for b in msg.content if getattr(b, "type", None) == "text")
        try:
            return json.loads(raw)
        except json.JSONDecodeError as e:
            raise AIExtractionError(f"The model's answer was not valid JSON: {e}") from e

    def _ask_splitting(self, text: str, part: int, parts: int) -> list[dict]:
        """Ask about one part; if the answer is cut off, read the part again in two halves."""
        try:
            return [self._ask(text, part, parts)]
        except AnswerCutOff:
            if len(text) < 2 * MIN_CHARS_PER_CALL:
                raise AIExtractionError("The answer for one part of the contract was cut off even "
                                        "after splitting it into small pieces.")
            self.progress(f"  Part {part} had too many obligations for one answer; reading it in halves...")
            halves = chunk_text(text, len(text) // 2 + 1)
            return [a for h in halves for a in self._ask_splitting(h, part, parts)]

    # ------------------------------------------------------------------------------
    def extract(self, text: str, source_file: str | None = None) -> ExtractionResult:
        chunks = chunk_text(text)
        warnings: list[str] = []
        if self.max_parts and self.max_parts < len(chunks):
            warnings.append(f"Partial read: only the first {self.max_parts} of {len(chunks)} parts of the "
                            "contract were read; obligations in the rest are not listed.")
            self.progress(f"The contract has {len(chunks)} parts; reading only the first {self.max_parts}.")
            chunks = chunks[:self.max_parts]
        answers: list[dict] = []
        for i, c in enumerate(chunks):
            self.progress(f"Reading part {i + 1} of {len(chunks)} ({len(c):,} characters)...")
            answers.extend(self._ask_splitting(c, i + 1, len(chunks)))
        contract = self._contract(answers, source_file, warnings)
        norm_text = _compact(text)
        terms, seen = [], set()
        for ans in answers:
            for ob in ans.get("obligations", []):
                key = _norm(ob.get("source_quote", ""))[:200]
                if key and key in seen:
                    continue  # same clause seen in an overlapping part
                seen.add(key)
                terms.append(self._term(contract, ob, len(terms) + 1, norm_text))
        if not terms:
            warnings.append("No obligations found; review the contract manually.")
        unverified = sum(1 for t in terms if any(n.startswith("Quote not found") for n in t.extraction_notes))
        if unverified:
            warnings.append(f"{unverified} term(s) quote text that could not be found in the contract.")
        return ExtractionResult(contract=contract, terms=terms, warnings=warnings)

    def _contract(self, answers: list[dict], source_file: str | None, warnings: list[str]) -> Contract:
        # Header details normally appear at the start; fill gaps from later parts.
        c: dict = {}
        rates: dict[str, float] = {}
        for ans in answers:
            for k, v in ans.get("contract", {}).items():
                if k == "rates":
                    for r in v:
                        rates.setdefault(r["code"].strip().upper(), float(r["amount"]))
                elif v not in ("", None) and not c.get(k):
                    c[k] = v
        start, end = _date(c.get("start_date", "")), _date(c.get("end_date", ""))
        if not (start and end):
            warnings.append("Contract term (start/end dates) not found.")
        if not rates:
            warnings.append("No unit rates found; invoice rate checks will flag every line.")
        return Contract(
            contract_id=c.get("contract_id") or "UNKNOWN",
            agency=c.get("agency", ""),
            vendor=c.get("vendor", ""),
            contract_type=c.get("contract_type", "administrative"),
            start_date=start or date.min,
            end_date=end or date.max,
            max_value=_money(c.get("max_value", "")),
            rates=rates,
            source_file=source_file,
        )

    def _term(self, contract: Contract, ob: dict, n: int, norm_text: str) -> ObligationTerm:
        notes = [AI_NOTE]
        quote = ob.get("source_quote", "").strip()
        if not quote or _compact(quote) not in norm_text:
            notes.append("Quote not found word for word in the contract; locate the source clause before approving.")
        tmpl = self.library.get(ob.get("library_id") or "") if ob.get("library_id") else None
        if ob.get("library_id") and tmpl is None:
            notes.append(f"Model suggested unknown library id '{ob['library_id']}'; ignored.")
        if tmpl and contract.contract_type not in tmpl.applies_to:
            notes.append(f"Library entry {tmpl.id} is not normally used for {contract.contract_type} contracts.")
        if tmpl is None:
            notes.append("No rule library match; evidence and citation need manual entry.")
        frequency = ob.get("frequency") if ob.get("frequency") in FREQUENCIES else "one_time"
        notes.extend(f"AI: {x}" for x in ob.get("reviewer_notes", []) if x.strip())
        return ObligationTerm(
            term_id=f"{contract.contract_id}-T{n:02d}",
            contract_id=contract.contract_id,
            title=(ob.get("title") or (tmpl.title if tmpl else "Untitled obligation")).strip(),
            frequency=frequency,
            due_offset_days=int(ob.get("due_offset_days") or 0),
            fixed_due_date=_date(ob.get("fixed_due_date", "")),
            evidence=list(tmpl.evidence) if tmpl else ["deliverable document"],
            library_id=tmpl.id if tmpl else None,
            citation=tmpl.citation if tmpl else None,
            payment_linked=bool(ob.get("payment_linked")),
            certification_required=bool(ob.get("certification_required"))
            or (tmpl.certification_required if tmpl else False),
            source_text=quote,
            extraction_notes=notes,
        )
