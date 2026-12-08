"""Step 4 — Leadership dashboard: a single static HTML file (no server needed).

Written for contract managers and leadership, not developers: plain language, no internal codes.
"""
from collections import Counter
from datetime import date
from html import escape

from .checks import latest_decisions
from .schedule import deliverable_status, latest_submission
from .store import Store

CSS = """
html{color-scheme:light}body{font:15px/1.5 system-ui,-apple-system,Segoe UI,sans-serif;margin:0;color:#1f2933;background:#f5f7fa}
header{background:#fff;color:#101418;padding:20px 32px;border-bottom:4px solid #ffd84a}header h1{margin:0;font-size:22px}
header p{margin:4px 0 0;color:#52606d}main{padding:24px 32px;max-width:1100px}
.note{background:#fff4e5;border:1px solid #f0b429;padding:8px 12px;border-radius:6px;margin-bottom:16px;font-size:13px}
.help{background:#eef4fb;border:1px solid #bcd3ee;padding:10px 14px;border-radius:6px;margin-bottom:20px;font-size:14px}
.help ul{margin:4px 0 0;padding-left:20px}
.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:12px;margin-bottom:24px}
.kpi{background:#fff;border:1px solid #d9e2ec;border-radius:8px;padding:14px 16px;border-top:4px solid #9aa5b1}
.kpi.good{border-top-color:#31a06b}.kpi.warn{border-top-color:#e8a317}.kpi.bad{border-top-color:#d64545}
.kpi .v{font-size:26px;font-weight:600}.kpi .l{font-weight:600}.kpi .s{color:#52606d;font-size:13px}
section{background:#fff;border:1px solid #d9e2ec;border-radius:8px;padding:16px 18px;margin-bottom:20px}
h2{font-size:17px;margin:0 0 4px}.sub{color:#52606d;font-size:13px;margin:0 0 12px}
table{border-collapse:collapse;width:100%}th,td{text-align:left;padding:8px;border-bottom:1px solid #e4e7eb;vertical-align:top}
th{font-size:12px;color:#52606d;font-weight:600;text-transform:uppercase;letter-spacing:.03em}
td.num{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}
.b{display:inline-block;padding:2px 9px;border-radius:10px;font-size:12px;font-weight:600;white-space:nowrap}
.red{background:#fde8e8;color:#9b1c1c}.amber{background:#fef3c7;color:#92400e}.green{background:#def7ec;color:#03543f}
.grey{background:#e4e7eb;color:#323f4b}
.action{display:flex;gap:12px;padding:10px 0;border-bottom:1px solid #e4e7eb}.action:last-child{border:0}
.action .what{flex:1}.action .who{color:#52606d;font-size:13px;white-space:nowrap}
ul.why{margin:0;padding-left:18px}.muted{color:#7b8794;font-size:13px}
details summary{cursor:pointer;font-weight:600}
"""

# Plain-language meaning of each automated check.
PLAIN = {
    "DEL-MISSING": "Required report not received",
    "DEL-UNACCEPTED": "Report received but not yet reviewed and accepted by staff",
    "DEL-REJECTED": "Report was sent back to the vendor",
    "DEL-EVIDENCE": "Report is missing a required file",
    "DEL-CERT": "Data was not signed off (certified) by the vendor's executive, as federal rules require",
    "DEL-LATE": "Report arrived late",
    "DEL-UNLINKED-OVERDUE": "Another report is overdue (does not affect this payment)",
    "INV-MATH": "Invoice amounts don't add up",
    "INV-RATE": "Vendor billed a different price than the contract allows",
    "INV-UNKNOWN-SERVICE": "Invoice bills for a service that isn't in the contract",
    "INV-PERIOD": "Invoice covers dates outside the contract",
    "INV-DUPLICATE": "This invoice was already submitted",
    "INV-CEILING": "Paying this would exceed the contract's maximum value",
}
OUTCOME = {"CLEAR": ("Passed all checks", "green"), "REVIEW": ("Minor issues", "amber"),
           "HOLD": ("Problems found", "red")}
DECISION = {"approve": ("Approved for payment", "green"), "hold": ("On hold", "amber"),
            "reject": ("Rejected", "red"), None: ("Awaiting decision", "grey")}
FREQ = {"monthly": "Every month", "quarterly": "Every quarter", "annual": "Every year",
        "one_time": "Once", "event_driven": "When something changes"}
ACTION_TEXT = {
    "contract_registered": "added a contract",
    "term_proposed": "pulled a requirement from the contract (pending approval)",
    "term_approved": "approved a contract requirement",
    "term_rejected": "rejected a proposed contract requirement",
    "submission_recorded": "logged a report from the vendor",
    "submission_accepted": "reviewed and accepted a vendor report",
    "submission_rejected": "sent a vendor report back",
    "invoice_received": "logged an invoice",
    "checks_run": "ran the pre-payment checks on an invoice",
    "payment_approve": "approved a payment",
    "payment_approve_override": "approved a payment despite problems (override, with written reason)",
    "payment_hold": "put a payment on hold",
    "payment_reject": "rejected a payment",
    "permission_denied": "tried something their role doesn't allow — blocked",
}


def _b(text: str, color: str) -> str:
    return f'<span class="b {color}">{escape(text)}</span>'


def _money(v: float) -> str:
    return f"${v:,.0f}" if v >= 1000 else f"${v:,.2f}"


def _table(headers, rows, num_cols=()) -> str:
    if not rows:
        return '<p class="muted">Nothing to show.</p>'
    th = "".join(f"<th>{escape(h)}</th>" for h in headers)
    body = "".join("<tr>" + "".join(f'<td class="num">{c}</td>' if i in num_cols else f"<td>{c}</td>"
                                    for i, c in enumerate(r)) + "</tr>" for r in rows)
    return f"<table><thead><tr>{th}</tr></thead><tbody>{body}</tbody></table>"


def _period(d) -> str:
    if d.period_start.month == d.period_end.month and d.period_start.year == d.period_end.year:
        return f"{d.period_end:%B %Y}"
    return f"{d.period_start:%b %d} – {d.period_end:%b %d, %Y}"


def render(store: Store, as_of: date) -> str:
    contracts = {c.contract_id: c for c in store.list("contract")}
    terms = {t.term_id: t for t in store.list("term") if t.status == "approved"}
    deliverables = [d for d in store.list("deliverable") if d.term_id in terms]
    subs = store.list("submission")
    invoices = store.list("invoice")
    audit = store.audit_entries()
    chain_ok, _ = store.verify_audit()
    vendor = lambda cid: contracts[cid].vendor  # noqa: E731

    latest_run = {r.invoice_id: r for r in sorted(store.list("check_run"), key=lambda r: int(r.run_id.rsplit("#check", 1)[1]))}
    latest_dec = {d.invoice_id: d for d in sorted(store.list("decision"), key=lambda d: int(d.decision_id.rsplit("#decision", 1)[1]))}
    dec_kind = latest_decisions(store.list("decision"))
    agencies = sorted({c.agency for c in contracts.values()})

    status = {d.deliverable_id: deliverable_status(d, subs, as_of) for d in deliverables}
    overdue = [d for d in deliverables if status[d.deliverable_id] == "overdue"]
    overdue_blocking = [d for d in overdue if terms[d.term_id].payment_linked]

    by_dec = Counter()
    count = Counter()
    for inv in invoices:
        k = dec_kind.get(inv.invoice_id)
        by_dec[k] += inv.total
        count[k] += 1

    # ---- headline numbers -----------------------------------------------------------
    kpis = [
        ("good", _money(by_dec["approve"]), "Approved for payment", f"{count['approve']} invoices passed review"),
        ("warn" if count["hold"] or count[None] else "good", _money(by_dec["hold"] + by_dec[None]),
         "On hold", f"{count['hold'] + count[None]} invoice(s) waiting on the vendor or a decision"),
        ("bad" if count["reject"] else "good", _money(by_dec["reject"]), "Stopped (rejected)",
         f"{count['reject']} invoice(s), e.g. duplicates"),
        ("bad" if overdue else "good", str(len(overdue)), "Vendor reports overdue",
         f"{len(overdue_blocking)} of them must arrive before the vendor can be paid"),
    ]
    kpi_html = "".join(f'<div class="kpi {c}"><div class="l">{escape(l)}</div><div class="v">{escape(v)}</div>'
                       f'<div class="s">{escape(s)}</div></div>' for c, v, l, s in kpis)

    # ---- action list ----------------------------------------------------------------
    actions = []
    for d in sorted(overdue, key=lambda d: d.due_date):
        t = terms[d.term_id]
        days = (as_of - d.due_date).days
        tag = _b("Blocks payment", "red") if t.payment_linked else _b("Overdue", "amber")
        actions.append((0 if t.payment_linked else 1, tag,
                        f"<b>{escape(vendor(d.contract_id))}</b> has not sent the <b>{escape(t.title.lower())}</b> "
                        f"for {escape(_period(d))}. It was due {d.due_date:%B %d} — {days} day{'' if days == 1 else 's'} ago.",
                        t.owner))
    for d in deliverables:
        if status[d.deliverable_id] in ("under_review", "rejected"):
            t = terms[d.term_id]
            text = ("is waiting for staff review" if status[d.deliverable_id] == "under_review"
                    else "was sent back and needs a corrected version")
            actions.append((1, _b("Review needed", "amber"),
                            f"The <b>{escape(t.title.lower())}</b> from <b>{escape(vendor(d.contract_id))}</b> "
                            f"for {escape(_period(d))} {text}.", t.owner))
    for inv in invoices:
        k = dec_kind.get(inv.invoice_id)
        if k in ("hold", None):
            run = latest_run.get(inv.invoice_id)
            dec = latest_dec.get(inv.invoice_id)
            reason = dec.reason if dec and dec.reason else (
                "; ".join(PLAIN[f.check_id] for f in run.findings if f.severity == "error") if run else "not yet checked")
            actions.append((0, _b("Payment on hold", "amber"),
                            f"Invoice <b>{escape(inv.invoice_number)}</b> from <b>{escape(vendor(inv.contract_id))}</b> "
                            f"for {_money(inv.total)} is on hold. Reason: {escape(reason)}", None))
    actions.sort(key=lambda a: a[0])
    action_html = "".join(f'<div class="action"><div>{tag}</div><div class="what">{text}</div>'
                          f'<div class="who">{"Owner: " + escape(o) if o else ""}</div></div>'
                          for _, tag, text, o in actions) or '<p class="muted">Nothing needs attention.</p>'

    # ---- payments -------------------------------------------------------------------
    pay_rows = []
    for inv in sorted(invoices, key=lambda i: (i.received_on, i.invoice_id)):
        run, dec = latest_run.get(inv.invoice_id), latest_dec.get(inv.invoice_id)
        check = _b(*OUTCOME[run.outcome]) if run else _b("Not checked", "grey")
        decision = _b(*DECISION[dec.decision if dec else None])
        if run and run.findings:
            seen, items = set(), []
            for f in run.findings:
                if f.check_id not in seen:
                    seen.add(f.check_id)
                    items.append(f"<li>{escape(PLAIN.get(f.check_id, f.message))}</li>")
            why = f'<ul class="why">{"".join(items)}</ul>'
        else:
            why = "Everything matched the contract."
        if dec and dec.reason:
            why += f'<div class="muted">Reviewer note: {escape(dec.reason)}</div>'
        if dec and dec.override:
            why += '<div class="muted"><b>Approved despite problems (override).</b></div>'
        dup = (dec is not None and dec.decision == "reject"
               and sum(o.invoice_number == inv.invoice_number and o.contract_id == inv.contract_id for o in invoices) > 1)
        label = f"Invoice {escape(inv.invoice_number)}" + (" (duplicate resubmission)" if dup else "")
        pay_rows.append([f"{escape(vendor(inv.contract_id))}<div class='muted'>{label}</div>",
                         f"{inv.period_start:%B %Y}", _money(inv.total), check, decision, why])

    # ---- vendor reports -------------------------------------------------------------
    report_rows = []
    for t in sorted(terms.values(), key=lambda t: (vendor(t.contract_id), t.title)):
        ds = [d for d in deliverables if d.term_id == t.term_id]
        due_so_far = [d for d in ds if d.due_date <= as_of]
        got = sum(status[d.deliverable_id] == "accepted" for d in due_so_far)
        late = sum(1 for d in due_so_far
                   if (s := latest_submission(d.deliverable_id, subs)) and s.submitted_on > d.due_date)
        nxt = min((d.due_date for d in ds if d.due_date > as_of), default=None)
        n_over = sum(status[d.deliverable_id] == "overdue" for d in ds)
        if t.frequency == "event_driven":
            state, received, next_due = _b("As needed", "grey"), "—", "When a change happens"
        else:
            state = _b(f"{n_over} overdue", "red") if n_over else _b("On track", "green")
            received = f"{got} of {len(due_so_far)}" + (f" <span class='muted'>({late} late)</span>" if late else "")
            next_due = f"{nxt:%b %d, %Y}" if nxt else "—"
        report_rows.append([escape(vendor(t.contract_id)), escape(t.title), FREQ[t.frequency], received,
                            next_due, "Yes" if t.payment_linked else "No", state])

    # ---- activity log ---------------------------------------------------------------
    log_rows = [[escape(e["ts"].replace("T", " ")[:16]), escape(e["actor"]),
                 escape(ACTION_TEXT.get(e["action"], e["action"])), escape(e["entity_id"])]
                for e in reversed(audit)]
    integrity = ("Verified — no entry has been changed or deleted since it was recorded." if chain_ok
                 else "WARNING — the activity log has been altered. Investigate immediately.")

    return f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Contract Oversight Dashboard</title><style>{CSS}</style></head><body>
<header><h1>Contract Oversight Dashboard</h1><p style="margin:4px 0 0;font-size:.9em;opacity:.8">Prototype of the State Medicaid Contract Oversight &amp; Data Validation Framework</p>
<p>{escape(", ".join(agencies))} · {len(contracts)} vendor contracts · status as of {as_of:%B %d, %Y}</p></header><main>
<div class="note">Demonstration only. All agencies, vendors, contracts and amounts on this page are fictional.</div>
<div class="help"><b>How to read this page.</b> Before any vendor is paid, the system checks two things:
<ul><li>Did the vendor send every report the contract requires, on time and complete?</li>
<li>Does the invoice match the contract (correct prices, correct dates, not billed twice, within budget)?</li></ul>
Staff make every final decision. The system only flags problems.</div>
<div class="kpis">{kpi_html}</div>
<section><h2>Needs attention</h2><p class="sub">Most urgent first. "Blocks payment" means the vendor can't be paid until it's resolved.</p>
{action_html}</section>
<section><h2>Invoices and payment decisions</h2><p class="sub">Each invoice, what the checks found, and what staff decided.</p>
{_table(["Vendor", "Month billed", "Amount", "System check", "Decision", "Why"], pay_rows, (2,))}</section>
<section><h2>Required vendor reports</h2><p class="sub">Every report the contracts require, and whether vendors are keeping up.</p>
{_table(["Vendor", "Report", "How often", "Received so far", "Next due", "Payment depends on it", "Status"], report_rows)}</section>
<section><h2>Activity log</h2><p class="sub">Every action taken in the system, by whom. Record integrity: {escape(integrity)}</p>
<details><summary>Show all {len(audit)} entries</summary>
{_table(["Recorded", "Person", "Action", "Item"], log_rows)}</details></section>
</main></body></html>"""
