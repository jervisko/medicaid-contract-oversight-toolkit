"""Build the public project page from a real run of the demo.

    python showcase/build.py           -> showcase/site/index.html + dashboard.html

Every number on the page is computed from the demo run and the rule library, not typed by hand.
"""
import json
import re
import sys
from collections import Counter
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from oversight.checks import latest_decisions  # noqa: E402
from oversight.dashboard import PLAIN  # noqa: E402
from oversight.demo import run_demo  # noqa: E402
from oversight.library import RuleLibrary  # noqa: E402


def main() -> None:
    site = ROOT / "showcase" / "site"
    work = ROOT / "demo_output"
    store = run_demo(work, log=lambda *a: None)["store"]
    site.mkdir(parents=True, exist_ok=True)
    (site / "dashboard.html").write_text((work / "dashboard.html").read_text())
    og = ROOT / "showcase" / "og-image.png"  # link-preview image; regenerate with showcase/og_image.js
    if og.exists():
        (site / "og-image.png").write_bytes(og.read_bytes())

    contracts = {c.contract_id: c for c in store.list("contract")}
    runs = sorted(store.list("check_run"), key=lambda r: int(r.run_id.rsplit("#check", 1)[1]))
    first_run, last_run = {}, {}
    for r in runs:
        first_run.setdefault(r.invoice_id, r)
        last_run[r.invoice_id] = r
    decs = sorted(store.list("decision"), key=lambda d: int(d.decision_id.rsplit("#decision", 1)[1]))
    last_dec = {d.invoice_id: d for d in decs}
    kind = latest_decisions(decs)

    invoices = []
    for inv in sorted(store.list("invoice"), key=lambda i: (i.received_on, i.invoice_id)):
        fr = first_run[inv.invoice_id]
        reasons = list(dict.fromkeys(PLAIN[f.check_id] for f in fr.findings if f.severity == "error"))
        invoices.append({
            "vendor": contracts[inv.contract_id].vendor, "number": inv.invoice_number,
            "month": f"{inv.period_start:%b %Y}", "amount": inv.total,
            "first": fr.outcome, "checks": len([r for r in runs if r.invoice_id == inv.invoice_id]),
            "decision": kind.get(inv.invoice_id), "reasons": reasons,
            "note": last_dec[inv.invoice_id].reason if inv.invoice_id in last_dec else "",
        })
    money = Counter()
    for inv in store.list("invoice"):
        money[kind.get(inv.invoice_id)] += inv.total

    lib = RuleLibrary.load()
    tests = sum(len(re.findall(r"^def test_", p.read_text(), re.M)) for p in (ROOT / "tests").glob("test_*.py"))
    audit_ok, _ = store.verify_audit()
    data = {
        "generated": date.today().isoformat(),
        "summary": {
            "invoices": len(invoices), "caught": sum(i["first"] == "HOLD" for i in invoices),
            "reviewed": sum(i["amount"] for i in invoices), "approved": money["approve"],
            "held": money["hold"], "rejected": money["reject"],
            "terms": len([t for t in store.list("term") if t.status == "approved"]),
            "deliverables": len(store.list("deliverable")),
            "audit": len(store.audit_entries()), "audit_ok": audit_ok, "tests": tests,
            "templates": len(lib.templates),
            "federal": sum(1 for t in lib.templates if t.citation and "CFR" in t.citation),
        },
        "invoices": invoices,
        "library": [{"title": t.title, "citation": t.citation or "", "source": t.source or "",
                     "freq": t.default_frequency, "pay": t.payment_linked,
                     "kind": "Managed care" if "managed_care" in t.applies_to and len(t.applies_to) == 1
                     else "Administrative vendor" if t.applies_to == ["administrative"] else "Both"}
                    for t in lib.templates],
    }
    html = (ROOT / "showcase" / "template.html").read_text()
    payload = json.dumps(data).replace("</", "<\\/")
    (site / "index.html").write_text(html.replace("/*DATA*/null", payload))
    print(f"Wrote {site / 'index.html'} and dashboard.html")


if __name__ == "__main__":
    main()
