"""The "Real contract" page: a publicly posted state Medicaid contract, as read by the AI contract reader,
plus a few simulated invoices run through the same pre-payment checks as the rest of the app.

The contract and its requirements are real. The invoices are invented: real invoices are not public.
"""
import json
from datetime import date
from functools import lru_cache

from ..checks import CheckContext, Policy, outcome_for, run_checks
from ..demo import SAMPLE_DIR
from ..models import Contract, Invoice, InvoiceLine, PaymentDecision

DATA = SAMPLE_DIR / "real_contracts" / "louisiana_maximus_2011.json"


def _inv(iid, number, start, end, received, lines):
    lines = [InvoiceLine(code, qty, rate, round(qty * rate, 2)) for code, qty, rate in lines]
    return Invoice(iid, "LA-708339", number, date.fromisoformat(start), date.fromisoformat(end),
                   date.fromisoformat(received), round(sum(l.amount for l in lines), 2), lines)


# Simulated invoices. The contract says to bill members x the per-member-per-month (PMPM) amount, with the
# CCN and GNOCHC programs shown separately, but the PMPM amount itself is not in the posted document.
SIMULATED = [
    ("A normal monthly invoice, checked before anyone enters the rate",
     "The contract says payment is members times the PMPM amount, but the amount itself is in Attachment 3 "
     "and the RFP, which are not in the posted document. The checks refuse to pass a price they cannot verify.",
     _inv("SIM-1", "LA-2011-12", "2011-12-01", "2011-12-31", "2012-01-10",
          [("CCN-PMPM", 410_000, 0.80), ("GNOCHC-PMPM", 52_000, 0.80)])),
    ("An invoice for services after the contract ended",
     "The contract runs from November 1, 2011 to October 31, 2014. This invoice bills November 2014.",
     _inv("SIM-2", "LA-2014-11", "2014-11-01", "2014-11-30", "2014-12-10",
          [("CCN-PMPM", 400_000, 0.80)])),
    ("An invoice that would take payments past the contract maximum",
     "Simulated earlier payments total $11,700,000. Paying this invoice would pass the contract maximum of "
     "$11,888,545.",
     _inv("SIM-3", "LA-2014-09", "2014-09-01", "2014-09-30", "2014-10-10",
          [("CCN-PMPM", 300_000, 0.80)])),
]
EARLIER = _inv("SIM-0", "LA-EARLIER", "2011-11-01", "2014-08-31", "2014-09-15", [("CCN-PMPM", 1, 11_700_000.0)])

PLAIN = {
    "INV-UNKNOWN-SERVICE": "Price can't be checked: the per-member rate is not in this contract document",
    "INV-PERIOD": "Service period is outside the contract term",
    "INV-CEILING": "Paying this would exceed the contract maximum",
}


@lru_cache(maxsize=1)
def load() -> dict:
    d = json.loads(DATA.read_text())
    for t in d["terms"]:
        fixed = t["fixed_due_date"] and date.fromisoformat(t["fixed_due_date"])
        t["due_label"] = (f"{fixed:%b} {fixed.day}, {fixed.year}" if fixed
                          else f"{t['due_offset_days']} days" if t["due_offset_days"] else "")
    return d


def contract(d: dict) -> Contract:
    c = d["contract"]
    return Contract("LA-708339", c["agency"], c["vendor"], c["contract_type"],
                    date.fromisoformat(c["start_date"]), date.fromisoformat(c["end_date"]), c["max_value"], {})


def simulated_checks(policy: Policy) -> list[dict]:
    d = load()
    c = contract(d)
    out = []
    for title, why, inv in SIMULATED:
        earlier = [EARLIER] if inv.invoice_id == "SIM-3" else []
        decisions = [PaymentDecision("SIM-0#decision1", "SIM-0", c.contract_id, "approve", "simulated",
                                     "simulated earlier payments", "-")] if earlier else []
        ctx = CheckContext(c, {}, [], [], earlier + [inv], decisions)
        findings = run_checks(inv, ctx, policy)
        out.append({"title": title, "why": why, "invoice": inv, "outcome": outcome_for(findings),
                    "findings": [(f, PLAIN.get(f.check_id, f.message)) for f in findings]})
    return out
