"""Step 4 — Leadership dashboard: a single static HTML file (no server needed).

Written for contract managers and leadership, not developers: plain language, no internal codes.
Python computes every figure; a small inline script renders it and handles the vendor filter,
hover details, expandable invoice histories and log search.
"""
import json
from collections import Counter
from datetime import date
from html import escape

from .checks import latest_decisions
from .schedule import deliverable_status, latest_submission
from .store import Store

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
SHORT = {
    "DEL-MISSING": "Report not received", "DEL-UNACCEPTED": "Report not yet accepted",
    "DEL-REJECTED": "Report sent back", "DEL-EVIDENCE": "Missing required file",
    "DEL-CERT": "Data not certified", "DEL-LATE": "Report late",
    "DEL-UNLINKED-OVERDUE": "Other report overdue", "INV-MATH": "Amounts don't add up",
    "INV-RATE": "Wrong price billed", "INV-UNKNOWN-SERVICE": "Service not in contract",
    "INV-PERIOD": "Dates outside contract", "INV-DUPLICATE": "Duplicate invoice",
    "INV-CEILING": "Over contract maximum",
}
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
OUTCOME_TXT = {"CLEAR": "Passed all checks", "REVIEW": "Minor issues", "HOLD": "Problems found"}
DECISION_TXT = {"approve": "Approved", "hold": "On hold", "reject": "Rejected"}


def _period(d) -> str:
    if (d.period_start.year, d.period_start.month) == (d.period_end.year, d.period_end.month):
        return f"{d.period_end:%B %Y}"
    return f"{d.period_start:%b %d} – {d.period_end:%b %d, %Y}"


def build_data(store: Store, as_of: date) -> dict:
    contracts = {c.contract_id: c for c in store.list("contract")}
    terms = {t.term_id: t for t in store.list("term") if t.status == "approved"}
    deliverables = [d for d in store.list("deliverable") if d.term_id in terms]
    subs = store.list("submission")
    invoices = sorted(store.list("invoice"), key=lambda i: (i.received_on, i.invoice_id))
    runs = sorted(store.list("check_run"), key=lambda r: int(r.run_id.rsplit("#check", 1)[1]))
    decs = sorted(store.list("decision"), key=lambda d: int(d.decision_id.rsplit("#decision", 1)[1]))
    kind = latest_decisions(decs)
    audit = store.audit_entries()
    chain_ok, _ = store.verify_audit()
    vendor = {cid: c.vendor for cid, c in contracts.items()}

    # --- months covered by the contracts (columns of the delivery calendar)
    start = min(c.start_date for c in contracts.values())
    end = max(c.end_date for c in contracts.values())
    months, y, m = [], start.year, start.month
    while (y, m) <= (end.year, end.month):
        months.append(f"{y:04d}-{m:02d}")
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)

    obligations = []
    for t in sorted(terms.values(), key=lambda t: (vendor[t.contract_id], t.title)):
        cells = []
        for d in sorted((d for d in deliverables if d.term_id == t.term_id), key=lambda d: d.due_date):
            st = deliverable_status(d, subs, as_of)
            sub = latest_submission(d.deliverable_id, subs)
            late = (sub.submitted_on - d.due_date).days if sub else (as_of - d.due_date).days
            state = {"accepted": "late" if sub and late > 0 else "ontime", "under_review": "review",
                     "rejected": "rejected", "overdue": "overdue"}.get(st, "upcoming")
            cells.append({"month": f"{d.period_end:%Y-%m}", "state": state, "period": _period(d),
                          "due": d.due_date.isoformat(),
                          "submitted": sub.submitted_on.isoformat() if sub else None,
                          "late": max(late, 0) if state in ("late", "overdue") else 0})
        obligations.append({"contract": t.contract_id, "vendor": vendor[t.contract_id], "title": t.title,
                            "freq": FREQ[t.frequency], "pay": t.payment_linked, "owner": t.owner or "",
                            "citation": t.citation or "", "cells": cells})

    inv_rows, caught = [], Counter()
    for inv in invoices:
        my_runs = [r for r in runs if r.invoice_id == inv.invoice_id]
        my_decs = [d for d in decs if d.invoice_id == inv.invoice_id]
        events = []
        for r in my_runs:
            events.append((r.run_id, "check", f"System check: {OUTCOME_TXT[r.outcome]}",
                           sorted({PLAIN[f.check_id] for f in r.findings})))
        for d in my_decs:
            txt = f"Decision: {DECISION_TXT[d.decision]}" + (" (override)" if d.override else "")
            events.append((d.check_run_id + "~", "decision", txt + f" by {d.decided_by}", [d.reason] if d.reason else []))
        events.sort(key=lambda e: (int(e[0].rstrip("~").rsplit("#check", 1)[1]), e[1] == "decision"))
        first = my_runs[0] if my_runs else None
        if first:
            for cid in {f.check_id for f in first.findings if f.severity == "error"}:
                caught[(cid, inv.contract_id)] += 1
        last = my_runs[-1] if my_runs else None
        last_dec = my_decs[-1] if my_decs else None
        dup = (last_dec is not None and last_dec.decision == "reject"
               and sum(o.invoice_number == inv.invoice_number and o.contract_id == inv.contract_id
                       for o in invoices) > 1)
        inv_rows.append({
            "contract": inv.contract_id, "vendor": vendor[inv.contract_id], "number": inv.invoice_number,
            "dup": dup, "month": f"{inv.period_start:%b %Y}", "received": inv.received_on.isoformat(),
            "amount": inv.total, "first": first.outcome if first else None,
            "outcome": last.outcome if last else None, "decision": kind.get(inv.invoice_id),
            "override": bool(last_dec and last_dec.override),
            "findings": [PLAIN[f.check_id] for f in last.findings] if last else [],
            "reason": last_dec.reason if last_dec else "",
            "history": [{"kind": k, "text": t, "detail": det} for _, k, t, det in events],
        })

    actions = []
    for o in obligations:
        for c in o["cells"]:
            if c["state"] == "overdue":
                actions.append({"contract": o["contract"], "level": "block" if o["pay"] else "overdue",
                                "text": f"<b>{escape(o['vendor'])}</b> has not sent the <b>{escape(o['title'].lower())}</b> "
                                        f"for {escape(c['period'])}. It was due {date.fromisoformat(c['due']):%B %d} — "
                                        f"{c['late']} day{'' if c['late'] == 1 else 's'} ago.",
                                "owner": o["owner"], "sort": (0 if o["pay"] else 2, c["due"])})
            elif c["state"] in ("review", "rejected"):
                actions.append({"contract": o["contract"], "level": "review",
                                "text": f"The <b>{escape(o['title'].lower())}</b> from <b>{escape(o['vendor'])}</b> for "
                                        f"{escape(c['period'])} " + ("is waiting for staff review." if c["state"] == "review"
                                                                     else "was sent back and needs a corrected version."),
                                "owner": o["owner"], "sort": (2, c["due"])})
    for i in inv_rows:
        if i["decision"] in ("hold", None):
            reason = i["reason"] or "; ".join(i["findings"]) or "not yet checked"
            actions.append({"contract": i["contract"], "level": "hold",
                            "text": f"Invoice <b>{escape(i['number'])}</b> from <b>{escape(i['vendor'])}</b> for "
                                    f"${i['amount']:,.0f} is on hold. Reason: {escape(reason)}",
                            "owner": "", "sort": (1, i["received"])})
    actions.sort(key=lambda a: a.pop("sort"))

    return {
        "asOf": as_of.isoformat(), "asOfText": f"{as_of:%B %d, %Y}",
        "agency": ", ".join(sorted({c.agency for c in contracts.values()})),
        "contracts": [{"id": cid, "vendor": c.vendor,
                       "type": "Managed care plan" if c.contract_type == "managed_care" else "Administrative vendor",
                       "max": c.max_value} for cid, c in sorted(contracts.items(), key=lambda kv: kv[1].vendor)],
        "months": months, "obligations": obligations, "invoices": inv_rows, "actions": actions,
        "caught": [{"contract": c, "label": SHORT[k], "n": n} for (k, c), n in caught.items()],
        "audit": [{"ts": e["ts"].replace("T", " ")[:16], "actor": e["actor"],
                   "action": ACTION_TEXT.get(e["action"], e["action"]), "item": e["entity_id"]}
                  for e in reversed(audit)],
        "auditOk": chain_ok,
    }


CSS = """
:root{color-scheme:light;--bg:#f6f7f9;--card:#fff;--ink:#191919;--soft:#5f6b76;--rule:#e3e7eb;--blue:#257de0;--blue-l:#cce3fd;
--good:#0aac23;--good-t:#006c10;--warn:#fbb315;--warn-t:#8a5a00;--ser:#f18a59;--crit:#dc3c3d;--crit-t:#a3191a;--up:#e9edf1}
*{box-sizing:border-box;min-width:0}
body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.5 system-ui,-apple-system,"Segoe UI",sans-serif;overflow-x:clip}
header{background:#fff;padding:18px max(4vw,16px) 14px;border-bottom:4px solid #ffd84a}
header h1{margin:0;font-size:24px;letter-spacing:-.01em}
header p{margin:4px 0 0;color:var(--soft)}
main{padding:18px max(4vw,16px) 40px;max-width:1280px;margin:0 auto}
.bar{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin-bottom:14px}
.bar .lbl{font-weight:600;margin-right:4px}
.bar button{font:600 14px system-ui,sans-serif;min-height:40px;padding:6px 14px;border:1px solid #c9d1d9;background:#fff;color:var(--ink);border-radius:20px;cursor:pointer}
.bar button[aria-pressed=true]{background:var(--ink);color:#fff;border-color:var(--ink)}
button:focus-visible,input:focus-visible,summary:focus-visible{outline:3px solid var(--blue);outline-offset:2px}
.note{background:#fff8e1;border:1px solid #f3d27a;padding:7px 12px;border-radius:6px;font-size:13px;margin-bottom:14px}
.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:12px;margin-bottom:16px}
.kpi{background:var(--card);border:1px solid var(--rule);border-radius:10px;padding:12px 14px}
.kpi .l{font-size:13px;color:var(--soft);font-weight:600}.kpi .v{font-size:26px;font-weight:700;font-variant-numeric:tabular-nums;line-height:1.2;white-space:nowrap}
.kpi .s{font-size:13px;color:var(--soft)}
.grid{display:grid;grid-template-columns:minmax(0,3fr) minmax(0,2fr);gap:16px;margin-bottom:16px}
.card{background:var(--card);border:1px solid var(--rule);border-radius:10px;padding:16px 18px;margin-bottom:16px}
.grid .card{margin:0}
h2{font-size:17px;margin:0 0 2px}.sub{color:var(--soft);font-size:13px;margin:0 0 12px}
.stack{display:flex;height:28px;border-radius:4px;overflow:hidden;gap:2px;background:#fff}
.stack div{height:100%}
.legend{display:flex;flex-wrap:wrap;gap:6px 16px;font-size:13px;margin-top:10px;color:var(--ink)}
.legend span{display:inline-flex;align-items:center;gap:6px}.sw{width:12px;height:12px;border-radius:3px;display:inline-block}
.split{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:8px;margin-top:12px}
.split div{font-size:13px;color:var(--soft)}.split b{display:block;font-size:17px;color:var(--ink);font-variant-numeric:tabular-nums}
.hrow{display:grid;grid-template-columns:minmax(0,13em) minmax(0,1fr) 2.5em;gap:10px;align-items:center;padding:5px 0;font-size:14px}
.track{height:14px;background:var(--up);border-radius:3px;position:relative}
.fill{height:100%;background:var(--blue);border-radius:0 4px 4px 0}
.hrow .n{text-align:right;font-variant-numeric:tabular-nums;font-weight:600}
.cal{overflow-x:auto}
.cal table{border-collapse:separate;border-spacing:3px;width:100%;min-width:760px}
.cal th{font-size:12px;color:var(--soft);font-weight:600;text-align:center;padding:2px}
.cal th.o{text-align:left;width:30%}
.cal td.o{font-size:13px;padding:4px 6px 4px 0;line-height:1.3}
.cal td.o small{display:block;color:var(--soft)}
.cell{height:30px;border-radius:4px;text-align:center;font-size:13px;font-weight:700;cursor:default}
.c-ontime{background:var(--good);color:#fff}.c-late{background:var(--warn);color:#4a3200}.c-review{background:var(--ser);color:#4a1d06}
.c-rejected,.c-overdue{background:var(--crit);color:#fff}.c-upcoming{background:var(--up);color:var(--soft)}
.c-none{background:transparent}
.act{display:flex;gap:12px;padding:10px 0;border-bottom:1px solid var(--rule);align-items:baseline}.act:last-child{border:0}
.act .t{flex:1}.act .w{color:var(--soft);font-size:13px;white-space:nowrap}
.tag{display:inline-block;font-size:12px;font-weight:700;padding:2px 9px;border-radius:10px;white-space:nowrap}
.t-block,.t-rej{background:#fde8e8;color:var(--crit-t)}.t-hold,.t-overdue,.t-review{background:#fff4d6;color:var(--warn-t)}
.t-ok{background:#e3f6e7;color:var(--good-t)}.t-none{background:var(--up);color:var(--soft)}
.score{display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:12px}
.vend{border:1px solid var(--rule);border-radius:8px;padding:12px 14px}
.vend h3{margin:0 0 2px;font-size:15px}.vend .ty{font-size:13px;color:var(--soft);margin-bottom:8px}
.meter{display:grid;grid-template-columns:minmax(0,9em) minmax(0,1fr) 3.2em;gap:8px;align-items:center;font-size:13px;padding:3px 0}
.meter .n{text-align:right;font-weight:700;font-variant-numeric:tabular-nums}
.inv{border-top:1px solid var(--rule)}
.inv summary{display:grid;grid-template-columns:minmax(0,2.2fr) minmax(0,1fr) 7em minmax(0,1.3fr) minmax(0,1.1fr);gap:10px;align-items:center;padding:10px 4px;cursor:pointer;list-style:none}
.inv summary::-webkit-details-marker{display:none}
.inv summary:hover{background:#f7f9fb}
.inv .amt{text-align:right;font-weight:700;font-variant-numeric:tabular-nums;white-space:nowrap}
.inv .who b{display:block}.inv .who span{font-size:13px;color:var(--soft)}
.inv .hist{padding:4px 4px 14px 18px;border-left:3px solid var(--rule);margin:0 0 10px 8px}
.inv .hist li{margin:6px 0}.inv .hist ul{margin:2px 0 0;padding-left:18px;color:var(--soft);font-size:14px}
.hd{display:grid;grid-template-columns:minmax(0,2.2fr) minmax(0,1fr) 7em minmax(0,1.3fr) minmax(0,1.1fr);gap:10px;font-size:12px;color:var(--soft);font-weight:600;padding:0 4px 6px}
.hd .r{text-align:right}
input[type=search]{font:16px system-ui,sans-serif;min-height:42px;padding:8px 12px;border:1px solid #c9d1d9;border-radius:8px;width:min(420px,100%);margin-bottom:10px}
table.log{border-collapse:collapse;width:100%}table.log td,table.log th{text-align:left;padding:7px 6px;border-bottom:1px solid var(--rule);font-size:14px}
table.log th{font-size:12px;color:var(--soft)}
.scroll{overflow-x:auto}
details.more>summary{cursor:pointer;font-weight:600;margin-bottom:8px}
#tip{position:fixed;pointer-events:none;background:#191919;color:#fff;font-size:13px;line-height:1.4;padding:8px 10px;border-radius:6px;max-width:260px;z-index:9;display:none;box-shadow:0 4px 14px rgba(0,0,0,.2)}
.empty{color:var(--soft);font-size:14px}
@media(max-width:900px){.grid{grid-template-columns:minmax(0,1fr)}}
@media(max-width:640px){.act{flex-wrap:wrap}.act .t{flex-basis:100%}.act .w{white-space:normal}.inv summary,.hd{grid-template-columns:minmax(0,1fr) auto}.hd{display:none}.inv .c3,.inv .c4{display:none}.split{grid-template-columns:minmax(0,1fr)}.hrow{grid-template-columns:minmax(0,8em) minmax(0,1fr) 2em}}
"""

SCRIPT = r"""
{
const D = JSON.parse(document.getElementById('data').textContent);
const $ = id => document.getElementById(id);
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const usd = v => '$' + Math.round(v).toLocaleString('en-US');
const pct = (a, b) => b ? Math.round(100 * a / b) : null;
const MON = D.months.map(m => new Date(m + '-15T12:00:00').toLocaleString('en-US', {month: 'short'}));
const STATE = {ontime: ['✓', 'Received and accepted on time'], late: ['!', 'Received late, then accepted'],
  review: ['…', 'Received, waiting for staff review'], rejected: ['✕', 'Sent back to vendor'],
  overdue: ['✕', 'Overdue: not received'], upcoming: ['', 'Not due yet']};
const DEC = {approve: ['Approved', 't-ok'], hold: ['On hold', 't-hold'], reject: ['Rejected', 't-rej']};
const OUT = {CLEAR: ['Passed all checks', 't-ok'], REVIEW: ['Minor issues', 't-hold'], HOLD: ['Problems found', 't-block']};
let filter = 'all';
const pick = arr => filter === 'all' ? arr : arr.filter(x => x.contract === filter);

const tip = $('tip');
document.addEventListener('mouseover', e => { const t = e.target.closest('[data-tip]'); if (!t) { tip.style.display = 'none'; return; }
  tip.innerHTML = t.dataset.tip; tip.style.display = 'block'; });
document.addEventListener('mousemove', e => { if (tip.style.display === 'block') {
  const x = Math.min(e.clientX + 14, innerWidth - tip.offsetWidth - 8), y = e.clientY + 16 + tip.offsetHeight > innerHeight ? e.clientY - tip.offsetHeight - 10 : e.clientY + 16;
  tip.style.left = x + 'px'; tip.style.top = y + 'px'; } });

$('filters').innerHTML = '<span class="lbl">Show:</span>' + [['all', 'All vendors'], ...D.contracts.map(c => [c.id, c.vendor])]
  .map(([id, n]) => `<button type="button" data-f="${esc(id)}">${esc(n)}</button>`).join('');
$('filters').addEventListener('click', e => { const b = e.target.closest('button'); if (b) { filter = b.dataset.f; render(); } });

function kpis(inv, obs) {
  const sum = k => inv.filter(i => i.decision === k).reduce((a, i) => a + i.amount, 0);
  const cnt = k => inv.filter(i => i.decision === k).length;
  const cells = obs.flatMap(o => o.cells.map(c => ({...c, pay: o.pay})));
  const due = cells.filter(c => c.state !== 'upcoming');
  const ontime = due.filter(c => c.state === 'ontime').length;
  const overdue = cells.filter(c => c.state === 'overdue'), block = overdue.filter(c => c.pay).length;
  const caught = inv.filter(i => i.first === 'HOLD').length;
  const r = pct(ontime, due.length);
  return [
    ['Approved for payment', usd(sum('approve')), `${cnt('approve')} invoice${cnt('approve') === 1 ? '' : 's'}`],
    ['On hold', usd(sum('hold') + inv.filter(i => !i.decision).reduce((a, i) => a + i.amount, 0)), `${cnt('hold')} waiting on the vendor`],
    ['Rejected', usd(sum('reject')), cnt('reject') ? `${cnt('reject')} stopped, e.g. duplicates` : 'none'],
    ['Problems caught before payment', `${caught} of ${inv.length}`, 'invoices stopped at first check'],
    ['Reports on time', r === null ? '—' : r + '%', `${ontime} of ${due.length} due so far`],
    ['Reports overdue', String(overdue.length), block ? `${block} block payment` : 'none block payment'],
  ].map(([l, v, s]) => `<div class="kpi"><div class="l">${esc(l)}</div><div class="v">${esc(v)}</div><div class="s">${esc(s)}</div></div>`).join('');
}

function money(inv) {
  const parts = [['approve', 'Approved', 'var(--good)'], ['hold', 'On hold', 'var(--warn)'], ['reject', 'Rejected', 'var(--crit)']]
    .map(([k, l, c]) => ({l, c, v: inv.filter(i => (i.decision || 'hold') === k).reduce((a, i) => a + i.amount, 0)}));
  const tot = parts.reduce((a, p) => a + p.v, 0);
  if (!tot) return '<p class="empty">No invoices yet.</p>';
  return `<div class="stack">${parts.filter(p => p.v).map(p => `<div style="width:${Math.max(100 * p.v / tot, 1.2)}%;background:${p.c}" data-tip="<b>${p.l}</b><br>${usd(p.v)} (${(100 * p.v / tot).toFixed(1)}%)"></div>`).join('')}</div>
    <div class="split">${parts.map(p => `<div><b>${usd(p.v)}</b><span class="sw" style="background:${p.c}"></span> ${p.l}</div>`).join('')}</div>
    <p class="sub" style="margin:10px 0 0">${usd(tot)} billed across ${inv.length} invoice${inv.length === 1 ? '' : 's'}. Small slices are widened slightly so they stay visible.</p>`;
}

function caught() {
  const by = {}; for (const c of pick(D.caught)) by[c.label] = (by[c.label] || 0) + c.n;
  const rows = Object.entries(by).sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]));
  if (!rows.length) return '<p class="empty">No problems found.</p>';
  const max = rows[0][1];
  return rows.map(([l, n]) => `<div class="hrow" data-tip="<b>${esc(l)}</b><br>Found on ${n} invoice${n === 1 ? '' : 's'} at first check"><span>${esc(l)}</span><div class="track"><div class="fill" style="width:${100 * n / max}%"></div></div><span class="n">${n}</span></div>`).join('');
}

function calendar(obs) {
  if (!obs.length) return '<p class="empty">No required reports.</p>';
  const head = `<tr><th class="o">Required report</th>${MON.map(m => `<th>${m}</th>`).join('')}</tr>`;
  const body = obs.map(o => {
    const byM = {}; for (const c of o.cells) byM[c.month] = c;
    const tds = D.months.map(m => { const c = byM[m];
      if (!c) return `<td><div class="cell c-none"></div></td>`;
      const [g, t] = STATE[c.state];
      const d = new Date(c.due + 'T12:00:00').toLocaleDateString('en-US', {month: 'short', day: 'numeric', year: 'numeric'});
      const extra = c.submitted ? `<br>Received ${new Date(c.submitted + 'T12:00:00').toLocaleDateString('en-US', {month: 'short', day: 'numeric'})}` : '';
      const lt = c.late ? `<br>${c.late} day${c.late === 1 ? '' : 's'} ${c.state === 'overdue' ? 'overdue' : 'late'}` : '';
      return `<td><div class="cell c-${c.state}" data-tip="<b>${esc(o.title)}</b><br>${esc(c.period)} · due ${d}${extra}${lt}<br><b>${t}</b>" aria-label="${esc(o.title)}, ${esc(c.period)}: ${t}">${g}</div></td>`; }).join('');
    return `<tr><td class="o">${esc(o.title)}<small>${esc(filter === 'all' ? o.vendor + ' · ' : '')}${esc(o.freq)}${o.pay ? ' · payment depends on it' : ''}</small></td>${tds}</tr>`;
  }).join('');
  return `<div class="cal"><table>${head}${body}</table></div>`;
}

function scorecard(obs, inv) {
  const cs = filter === 'all' ? D.contracts : D.contracts.filter(c => c.id === filter);
  return cs.map(c => {
    const cells = obs.filter(o => o.contract === c.id).flatMap(o => o.cells);
    const due = cells.filter(x => x.state !== 'upcoming');
    const on = due.filter(x => x.state === 'ontime').length, got = due.filter(x => ['ontime', 'late'].includes(x.state)).length;
    const iv = inv.filter(i => i.contract === c.id), clean = iv.filter(i => i.first === 'CLEAR').length;
    const paid = iv.filter(i => i.decision === 'approve').reduce((a, i) => a + i.amount, 0);
    const over = cells.filter(x => x.state === 'overdue').length;
    const m = (l, a, b) => { const p = pct(a, b); return `<div class="meter" data-tip="<b>${l}</b><br>${a} of ${b}"><span>${l}</span><div class="track"><div class="fill" style="width:${p ?? 0}%"></div></div><span class="n">${p === null ? '—' : p + '%'}</span></div>`; };
    const st = over ? `<span class="tag t-block">✕ ${over} overdue</span>` : `<span class="tag t-ok">✓ On track</span>`;
    return `<div class="vend"><h3>${esc(c.vendor)} ${st}</h3><div class="ty">${esc(c.type)}${c.max ? ' · contract maximum ' + usd(c.max) : ''}</div>
      ${m('Reports on time', on, due.length)}${m('Reports received', got, due.length)}${m('Invoices clean first time', clean, iv.length)}
      ${c.max ? m('Contract value used', Math.round(paid), Math.round(c.max)) : ''}</div>`;
  }).join('');
}

function actions() {
  const a = pick(D.actions);
  if (!a.length) return '<p class="empty">Nothing needs attention.</p>';
  const T = {block: ['✕ Blocks payment', 't-block'], hold: ['Payment on hold', 't-hold'], overdue: ['Overdue', 't-overdue'], review: ['Review needed', 't-review']};
  return a.map(x => `<div class="act"><span class="tag ${T[x.level][1]}">${T[x.level][0]}</span><div class="t">${x.text}</div><div class="w">${x.owner ? 'Owner: ' + esc(x.owner) : ''}</div></div>`).join('');
}

function invoices(inv) {
  if (!inv.length) return '<p class="empty">No invoices.</p>';
  return `<div class="hd"><span>Vendor and invoice</span><span>Month billed</span><span class="r">Amount</span><span>Latest system check</span><span>Decision</span></div>` +
    inv.map(i => { const [dt, dc] = DEC[i.decision] || ['Awaiting decision', 't-none']; const [ot, oc] = OUT[i.outcome] || ['Not checked', 't-none'];
      return `<details class="inv"><summary><span class="who"><b>${esc(i.vendor)}</b><span>Invoice ${esc(i.number)}${i.dup ? ' (duplicate resubmission)' : ''} · click for history</span></span>
        <span class="c3">${esc(i.month)}</span><span class="amt">${usd(i.amount)}</span><span class="c4"><span class="tag ${oc}">${ot}</span></span>
        <span><span class="tag ${dc}">${dt}${i.override ? ' (override)' : ''}</span></span></summary>
        <ol class="hist">${i.history.map(h => `<li><b>${esc(h.text)}</b>${h.detail.length ? `<ul>${h.detail.map(d => `<li>${esc(d)}</li>`).join('')}</ul>` : (h.kind === 'check' ? '<ul><li>Everything matched the contract.</li></ul>' : '')}</li>`).join('')}</ol></details>`; }).join('');
}

function log() {
  const q = $('q').value.trim().toLowerCase();
  const rows = D.audit.filter(e => !q || (e.actor + ' ' + e.action + ' ' + e.item).toLowerCase().includes(q));
  $('logcount').textContent = `${rows.length} of ${D.audit.length} entries`;
  $('log').innerHTML = rows.map(e => `<tr><td style="white-space:nowrap">${esc(e.ts)}</td><td>${esc(e.actor)}</td><td>${esc(e.action)}</td><td>${esc(e.item)}</td></tr>`).join('');
}

function render() {
  for (const b of document.querySelectorAll('#filters button')) b.setAttribute('aria-pressed', b.dataset.f === filter);
  const inv = pick(D.invoices), obs = pick(D.obligations);
  $('kpis').innerHTML = kpis(inv, obs);
  $('money').innerHTML = money(inv);
  $('caught').innerHTML = caught();
  $('actions').innerHTML = actions();
  $('calendar').innerHTML = calendar(obs);
  $('score').innerHTML = scorecard(obs, inv);
  $('invoices').innerHTML = invoices(inv);
}
$('q').addEventListener('input', log);
render(); log();
}
"""


def render(store: Store, as_of: date) -> str:
    data = build_data(store, as_of)
    payload = json.dumps(data).replace("</", "<\\/")
    integrity = ("Verified: no entry has been changed or deleted since it was recorded." if data["auditOk"]
                 else "WARNING: the activity log has been altered. Investigate immediately.")
    legend = "".join(f'<span><span class="sw c-{k}"></span>{g + " " if g else ""}{t}</span>' for k, g, t in [
        ("ontime", "✓", "On time"), ("late", "!", "Late, then accepted"), ("review", "…", "Waiting for review"),
        ("overdue", "✕", "Overdue or sent back"), ("upcoming", "", "Not due yet")])
    return f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Contract Oversight Dashboard</title><style>{CSS}</style></head><body>
<header><h1>Contract Oversight Dashboard</h1><p style="margin:4px 0 0;font-size:.9em;opacity:.8">Prototype of the State Medicaid Contract Oversight &amp; Data Validation Framework</p>
<p>{escape(data['agency'])} · {len(data['contracts'])} vendor contracts · status as of {escape(data['asOfText'])}</p></header>
<main>
<div class="note">Demonstration only. All agencies, vendors, contracts and amounts on this page are fictional.</div>
<div class="bar" id="filters" role="group" aria-label="Filter by vendor"></div>
<div class="kpis" id="kpis"></div>
<div class="grid">
<section class="card"><h2>Where the money went</h2><p class="sub">Every invoice billed so far, by the decision staff made after the checks.</p><div id="money"></div></section>
<section class="card"><h2>Problems caught before payment</h2><p class="sub">What the first check found on each invoice. Hover a bar for details.</p><div id="caught"></div></section>
</div>
<section class="card"><h2>Needs attention</h2><p class="sub">Most urgent first. "Blocks payment" means the vendor can't be paid until it's resolved.</p><div id="actions"></div></section>
<section class="card"><h2>Delivery calendar</h2><p class="sub">Every report the contracts require, placed in the month its reporting period ends. Hover a square for dates.</p>
<div id="calendar"></div><div class="legend">{legend}</div></section>
<section class="card"><h2>Vendor scorecard</h2><p class="sub">How each vendor is performing against its contract so far.</p><div class="score" id="score"></div></section>
<section class="card"><h2>Invoices and payment decisions</h2><p class="sub">Click an invoice to see each check and decision in order, with the reasons.</p><div id="invoices"></div></section>
<section class="card"><h2>Activity log</h2><p class="sub">Every action taken in the system, by whom. Record integrity: {escape(integrity)}</p>
<details class="more"><summary>Show and search the activity log</summary>
<input type="search" id="q" placeholder="Search by person, action or item" aria-label="Search the activity log"> <span class="sub" id="logcount"></span>
<div class="scroll"><table class="log"><thead><tr><th>Recorded</th><th>Person</th><th>Action</th><th>Item</th></tr></thead><tbody id="log"></tbody></table></div></details></section>
</main><div id="tip" role="tooltip"></div>
<script type="application/json" id="data">{payload}</script>
<script>{SCRIPT}</script>
</body></html>"""
