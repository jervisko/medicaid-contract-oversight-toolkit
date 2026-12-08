"""AI extractor tests. No network: a fake client returns canned model answers."""
import json
from datetime import date
from types import SimpleNamespace

import pytest

from oversight.ai_extract import AIExtractionError, LLMExtractor, chunk_text
from oversight.library import RuleLibrary

LIB = RuleLibrary.load()
CONTRACT = """AGREEMENT between the Department of Health (the Agency) and Sample Plan, Inc.
The term of this Agreement runs from July 1, 2027 to June 30, 2028.

Within forty-five (45) days after the close of each calendar quarter, the Plan shall furnish
the Agency a report of its medical loss ratio.

Each month, the Plan will transmit complete encounter data. Submission of encounter data is a
condition of payment."""


def answer(obligations, **contract):
    c = {"contract_id": "SP-2027", "agency": "Department of Health", "vendor": "Sample Plan, Inc.",
         "contract_type": "managed_care", "start_date": "2027-07-01", "end_date": "2028-06-30",
         "max_value": "", "rates": [{"code": "CAP-PMPM", "description": "capitation", "amount": 410.0}]}
    c.update(contract)
    return {"contract": c, "obligations": obligations}


def ob(**kw):
    base = {"title": "Medical loss ratio report", "frequency": "quarterly", "due_offset_days": 45,
            "fixed_due_date": "", "payment_linked": False, "certification_required": False,
            "library_id": "MC-MLR-01", "reviewer_notes": [],
            "source_quote": "Within forty-five (45) days after the close of each calendar quarter, the Plan "
                            "shall furnish the Agency a report of its medical loss ratio."}
    base.update(kw)
    return base


class FakeStream:
    def __init__(self, msg): self.msg = msg
    def __enter__(self): return self
    def __exit__(self, *a): return False
    def get_final_message(self): return self.msg


class FakeClient:
    def __init__(self, *payloads, stop_reason="end_turn"):
        self.payloads, self.stop_reason, self.calls = list(payloads), stop_reason, []
        self.messages = SimpleNamespace(stream=self._stream)
        self.beta = SimpleNamespace(messages=SimpleNamespace(stream=self._stream))

    def _stream(self, **kw):
        self.calls.append(kw)
        p = self.payloads.pop(0)
        text = p if isinstance(p, str) else json.dumps(p)
        return FakeStream(SimpleNamespace(stop_reason=self.stop_reason,
                                          content=[SimpleNamespace(type="text", text=text)]))


def test_ai_terms_are_proposed_and_take_citations_from_library_only():
    client = FakeClient(answer([ob()]))
    r = LLMExtractor(LIB, client=client).extract(CONTRACT)
    assert r.contract.contract_id == "SP-2027"
    assert (r.contract.start_date, r.contract.end_date) == (date(2027, 7, 1), date(2028, 6, 30))
    assert r.contract.rates == {"CAP-PMPM": 410.0}
    (t,) = r.terms
    assert t.status == "proposed"
    assert t.citation == LIB.get("MC-MLR-01").citation  # from the verified library, not the model
    assert t.evidence == LIB.get("MC-MLR-01").evidence
    assert any("Proposed by AI" in n for n in t.extraction_notes)
    assert not any(n.startswith("Quote not found") for n in t.extraction_notes)
    # the request asked for structured JSON, adaptive thinking and a refusal fallback
    call = client.calls[0]
    assert call["output_config"]["format"]["type"] == "json_schema"
    assert call["thinking"] == {"type": "adaptive"} and call["fallbacks"] == "default"


def test_ai_quote_not_in_contract_is_flagged():
    client = FakeClient(answer([ob(source_quote="The Plan shall file a network adequacy report annually.",
                                   library_id="MC-NET-01")]))
    r = LLMExtractor(LIB, client=client).extract(CONTRACT)
    assert any(n.startswith("Quote not found") for n in r.terms[0].extraction_notes)
    assert any("could not be found" in w for w in r.warnings)


def test_ai_quote_check_ignores_scan_spacing():
    # Scanned PDFs split words ("seNices", "pro\u00ad\nactiv e"); the model joins them.
    scanned = "The Contractor shall submit draft materials to increase pro\u00ad\nactiv e selection perce ntage."
    client = FakeClient(answer([ob(source_quote="submit draft materials to increase pro\u00adactive selection percentage")]))
    (t,) = LLMExtractor(LIB, client=client).extract(scanned).terms
    assert not any(n.startswith("Quote not found") for n in t.extraction_notes)


def test_ai_unknown_library_id_and_payment_link():
    quote = ("Each month, the Plan will transmit complete encounter data. Submission of encounter data is a\n"
             "condition of payment.")
    client = FakeClient(answer([ob(title="Encounter data", frequency="monthly", library_id="MADE-UP-9",
                                   payment_linked=True, source_quote=quote,
                                   reviewer_notes=["Due date not stated; assumed 30 days."])]))
    (t,) = LLMExtractor(LIB, client=client).extract(CONTRACT).terms
    assert t.library_id is None and t.citation is None
    assert t.payment_linked and t.frequency == "monthly"
    assert any("unknown library id" in n for n in t.extraction_notes)
    assert "AI: Due date not stated; assumed 30 days." in t.extraction_notes
    assert not any(n.startswith("Quote not found") for n in t.extraction_notes)  # whitespace-insensitive


def test_ai_refusal_and_bad_json_raise():
    with pytest.raises(AIExtractionError):
        LLMExtractor(LIB, client=FakeClient(answer([]), stop_reason="refusal")).extract(CONTRACT)
    with pytest.raises(AIExtractionError):
        LLMExtractor(LIB, client=FakeClient("not json")).extract(CONTRACT)


def test_long_contracts_are_split_and_duplicates_merged(monkeypatch):
    import oversight.ai_extract as ai
    monkeypatch.setattr(ai, "MAX_CHARS_PER_CALL", 200)
    parts = chunk_text(CONTRACT, 200)
    assert len(parts) > 1 and "".join(parts) == CONTRACT
    payloads = [answer([ob()]) if i == 0 else answer([ob()], contract_id="") for i in range(len(parts))]
    r = LLMExtractor(LIB, client=FakeClient(*payloads)).extract(CONTRACT)
    assert len(r.terms) == 1 and r.contract.contract_id == "SP-2027"


def test_cut_off_part_is_read_again_in_halves(monkeypatch):
    import oversight.ai_extract as ai
    monkeypatch.setattr(ai, "MIN_CHARS_PER_CALL", 50)
    # first answer is cut off; the two halves then answer normally
    client = FakeClient(answer([]), answer([ob()]), answer([]), answer([]), answer([]))
    client.stop_reasons = ["max_tokens"]
    orig = client._stream

    def stream(**kw):
        client.stop_reason = client.stop_reasons.pop(0) if client.stop_reasons else "end_turn"
        return orig(**kw)
    client.beta.messages.stream = stream
    progress = []
    r = LLMExtractor(LIB, client=client, progress=progress.append).extract(CONTRACT)
    assert len(client.calls) >= 3 and len(r.terms) == 1
    assert any("halves" in p for p in progress)


def test_cut_off_tiny_part_raises():
    with pytest.raises(AIExtractionError, match="cut off"):
        LLMExtractor(LIB, client=FakeClient(answer([]), stop_reason="max_tokens")).extract(CONTRACT)


def test_cli_out_writes_utf8_file(tmp_path):
    from oversight.__main__ import main
    out = tmp_path / "r.json"
    assert main(["extract", "sample_data/contracts/enrollment_broker_contract.txt", "--out", str(out)]) == 0
    assert json.loads(out.read_text(encoding="utf-8"))["contract"]["contract_id"] == "DEMO-EB-2026-001"


def test_saved_answers_are_reused_and_partial_read(tmp_path, monkeypatch):
    import oversight.ai_extract as ai
    monkeypatch.setattr(ai, "MAX_CHARS_PER_CALL", 200)
    n = len(chunk_text(CONTRACT, 200))
    first = FakeClient(*[answer([ob()]) for _ in range(n)])
    LLMExtractor(LIB, client=first, cache_dir=tmp_path).extract(CONTRACT)
    assert len(first.calls) == n
    again = FakeClient()  # no answers available: every part must come from the saved copies
    r = LLMExtractor(LIB, client=again, cache_dir=tmp_path).extract(CONTRACT)
    assert again.calls == [] and len(r.terms) == 1
    partial = LLMExtractor(LIB, client=FakeClient(answer([ob()])), max_parts=1).extract(CONTRACT)
    assert any("Partial read" in w for w in partial.warnings)
