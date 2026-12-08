"""Hosted demo: a small web app where anyone can try the oversight workflow on fictional data.

    pip install -e ".[web]"
    flask --app oversight.web run            # local, http://127.0.0.1:5000
    gunicorn "oversight.web:create_app()"    # production (see Dockerfile)

Every action goes through OversightService, so the same role checks, pre-payment rules and
tamper-evident activity log apply as in the command-line toolkit.
"""
from __future__ import annotations

import os
import secrets
from calendar import monthrange
from collections import Counter
from datetime import date
from functools import wraps

from flask import Flask, abort, flash, g, redirect, render_template, request, session, url_for

from ..checks import latest_decisions
from ..dashboard import ACTION_TEXT, DECISION_TXT, FREQ, OUTCOME_TXT, PLAIN, render as render_dashboard
from ..library import RuleLibrary
from ..models import EvidenceFile, Invoice, InvoiceLine, Submission
from ..schedule import deliverable_status, latest_submission
from ..service import OversightService, PermissionDenied, User
from . import real_contract
from .sandbox import Sandboxes

ROLES = {
    "analyst": ("analyst.demo", "Analyst", "logs reports and invoices and runs the checks"),
    "approver": ("approver.demo", "Approver", "approves requirements, accepts reports and decides payments"),
    "viewer": ("viewer.demo", "Viewer", "can look but not change anything"),
}
STATUS_TXT = {"accepted": "Accepted", "rejected": "Sent back", "under_review": "Awaiting review",
              "overdue": "Overdue", "due_soon": "Due soon", "upcoming": "Upcoming"}
ROLE_NEEDED = {"approve_terms": "Approver", "review_submission": "Approver", "decide_payment": "Approver",
               "record_submission": "Analyst", "record_invoice": "Analyst", "run_checks": "Analyst or Approver"}
MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September",
          "October", "November", "December"]


def period_label(start: date, end: date) -> str:
    months = (end.year - start.year) * 12 + end.month - start.month + 1
    if months == 1:
        return f"{MONTHS[start.month - 1]} {start.year}"
    if months == 3:
        return f"Q{(start.month - 1) // 3 + 1} {start.year}"
    if months == 12 and start.month == 1:
        return str(start.year)
    return f"{start:%b %-d, %Y} – {end:%b %-d, %Y}"


def money(v) -> str:
    return f"${v:,.2f}" if v is not None and v % 1 else f"${v:,.0f}" if v is not None else "—"


def create_app(sandbox_dir: str | None = None) -> Flask:
    app = Flask(__name__)
    app.config.update(
        SECRET_KEY=os.environ.get("SECRET_KEY") or secrets.token_hex(32),
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SECURE=os.environ.get("SECURE_COOKIES", "") == "1",
    )
    boxes = Sandboxes(sandbox_dir)
    library = RuleLibrary.load()
    app.jinja_env.filters.update(money=money)
    app.jinja_env.globals.update(PLAIN=PLAIN, FREQ=FREQ, OUTCOME_TXT=OUTCOME_TXT, DECISION_TXT=DECISION_TXT,
                                 STATUS_TXT=STATUS_TXT, ROLES=ROLES, period_label=period_label,
                                 AS_OF=boxes.as_of)

    # --- per-request sandbox ------------------------------------------------------
    @app.before_request
    def load_sandbox():
        if request.endpoint in ("static", "health"):
            return
        sid = session.get("sid")
        if not boxes.exists(sid):
            sid = session["sid"] = boxes.create()
            session.setdefault("role", "approver")
        if session.get("role") not in ROLES:
            session["role"] = "approver"
        session.permanent = False
        g.store = boxes.open(sid)
        g.svc = OversightService(g.store, boxes.policy)
        uid, label, _ = ROLES[session["role"]]
        g.user = User(uid, session["role"])
        g.role_label = label

    @app.teardown_request
    def close_sandbox(exc):
        store = g.pop("store", None)
        if store is not None:
            store.conn.close()

    def action(fn):
        """Run a state-changing action; turn rule and permission errors into plain messages."""
        @wraps(fn)
        def wrapper(*a, **kw):
            try:
                return fn(*a, **kw)
            except PermissionDenied as e:
                perm = str(e).rsplit(" may not ", 1)[-1]
                flash(f"Blocked: the {g.role_label} role can't do this. It needs the {ROLE_NEEDED.get(perm, 'right')} "
                      f"role. The attempt has been recorded in the activity log.", "error")
            except (ValueError, KeyError) as e:
                flash(_plain_error(e), "error")
            return redirect(request.referrer or url_for("home"))
        return wrapper

    # --- pages ---------------------------------------------------------------------
    @app.get("/health")
    def health():
        return "ok"

    @app.get("/")
    def home():
        s = g.store
        log = s.audit_entries()
        acted = Counter(e["action"] for e in log)
        terms = {t.term_id: t for t in s.list("term")}
        mlr = next((t for t in terms.values() if t.library_id == "MC-MLR-01"), None)
        sub = s.get("submission", "S-EB-STAT-04")
        decided = latest_decisions(s.list("decision"))
        web_invoices = [i for i in s.list("invoice") if i.invoice_id.startswith("WEB-")]
        tasks = [
            ("Approve a contract requirement",
             "The managed care plan's 2026 medical loss ratio report requirement was pulled from the contract and is waiting "
             "for a person to approve it. Read the contract sentence it came from, then approve or reject it.",
             url_for("requirements") + "#pending", mlr is not None and mlr.status != "proposed"),
            ("Review the vendor's April report",
             "The enrollment vendor's April activity report has arrived. Check its files and accept it or send it back.",
             url_for("reports") + "#review", sub is not None and sub.accepted is not None),
            ("Check invoice 1004 and decide whether to pay it",
             "Run the pre-payment checks, read what they found, and approve, hold or reject the payment. "
             "Tip: try running the checks before and after accepting the April report.",
             url_for("invoice", invoice_id="EB-INV-1004"), "EB-INV-1004" in decided),
            ("Send in an invoice with the wrong price",
             "Create an invoice yourself, bill a different price than the contract allows, and see it stopped.",
             url_for("new_invoice"), any(r.invoice_id.startswith("WEB-") for r in s.list("check_run"))
             and bool(web_invoices)),
            ("Try to approve a payment as an Analyst",
             "Switch your role to Analyst (top right) and try to approve a payment. The system blocks it and "
             "records the attempt.",
             url_for("invoices"), acted["permission_denied"] > 0),
            ("Confirm the activity log has not been altered",
             "Every action above was recorded. The log is chained so that any later change to it is detected.",
             url_for("activity"), session.get("verified", False)),
        ]
        return render_template("home.html", tasks=tasks, done=sum(t[3] for t in tasks))

    @app.post("/role")
    def set_role():
        role = request.form.get("role")
        if role in ROLES:
            session["role"] = role
            flash(f"You are now acting as {ROLES[role][1]}: {ROLES[role][2]}.", "info")
        return redirect(request.referrer or url_for("home"))

    @app.post("/reset")
    def reset():
        boxes.reset(session["sid"])
        session.pop("verified", None)
        flash("Your copy of the sample data has been reset to the start.", "info")
        return redirect(url_for("home"))

    # Step 1 ------------------------------------------------------------------------
    @app.get("/requirements")
    def requirements():
        s = g.store
        contracts = s.list("contract")
        terms = {c.contract_id: s.list("term", c.contract_id) for c in contracts}
        pending = [t for ts in terms.values() for t in ts if t.status == "proposed"]
        return render_template("requirements.html", contracts=contracts, terms=terms, pending=pending,
                               library=library)

    @app.post("/requirements/<term_id>")
    @action
    def review_term(term_id):
        approve = request.form.get("decision") == "approve"
        g.svc.review_term(g.user, term_id, approve, owner=request.form.get("owner", "").strip() or None,
                          reason=request.form.get("reason", "").strip())
        flash("Requirement approved. Its deadlines are now on the reports calendar." if approve
              else "Requirement rejected. It will not be tracked.", "ok")
        return redirect(url_for("requirements"))

    # Step 2 ------------------------------------------------------------------------
    @app.get("/reports")
    def reports():
        s = g.store
        terms = {t.term_id: t for t in s.list("term")}
        contracts = {c.contract_id: c for c in s.list("contract")}
        subs = s.list("submission")
        rows = []
        for d in s.list("deliverable"):
            st = deliverable_status(d, subs, boxes.as_of)
            if d.period_start > boxes.as_of:
                continue
            rows.append({"d": d, "t": terms[d.term_id], "c": contracts[d.contract_id], "status": st,
                         "sub": latest_submission(d.deliverable_id, subs)})
        rows.sort(key=lambda r: (r["d"].due_date, r["t"].title))
        waiting = [r for r in rows if r["status"] == "under_review"]
        missing = [r for r in rows if r["status"] in ("overdue", "rejected")]
        return render_template("reports.html", rows=rows, waiting=waiting, missing=missing)

    @app.post("/reports/<path:submission_id>/review")
    @action
    def review_report(submission_id):
        accept = request.form.get("decision") == "accept"
        notes = request.form.get("notes", "").strip()
        if not accept and not notes:
            raise ValueError("Say why the report is being sent back, so the vendor knows what to fix.")
        g.svc.review_submission(g.user, submission_id, accept, notes)
        flash("Report accepted." if accept else "Report sent back to the vendor.", "ok")
        return redirect(url_for("reports"))

    @app.post("/reports/log")
    @action
    def log_report():
        s = g.store
        d = s.get("deliverable", request.form.get("deliverable_id", ""))
        if d is None:
            raise KeyError("That report is not on the calendar.")
        term = s.get("term", d.term_id)
        files = [EvidenceFile(ev, f"{ev.replace(' ', '_')}_{d.period_start:%Y-%m}.pdf")
                 for ev in term.evidence if request.form.get(f"ev_{ev}")]
        n = len([x for x in s.list("submission") if x.submission_id.startswith("WEB-S-")]) + 1
        g.svc.record_submission(g.user, Submission(
            submission_id=f"WEB-S-{n}", deliverable_id=d.deliverable_id, submitted_on=boxes.as_of,
            files=files, certified=bool(request.form.get("certified"))))
        flash("Report logged. An Approver now needs to review it.", "ok")
        return redirect(url_for("reports") + "#review")

    # Step 3 ------------------------------------------------------------------------
    def _invoice_rows():
        s = g.store
        runs = s.list("check_run")
        decided = latest_decisions(s.list("decision"))
        contracts = {c.contract_id: c for c in s.list("contract")}
        rows = []
        for inv in sorted(s.list("invoice"), key=lambda i: (i.received_on, i.invoice_id), reverse=True):
            mine = [r for r in runs if r.invoice_id == inv.invoice_id]
            last = max(mine, key=lambda r: int(r.run_id.rsplit("#check", 1)[1])) if mine else None
            rows.append({"inv": inv, "c": contracts[inv.contract_id], "run": last,
                         "decision": decided.get(inv.invoice_id)})
        return rows

    @app.get("/invoices")
    def invoices():
        return render_template("invoices.html", rows=_invoice_rows())

    @app.get("/invoices/<invoice_id>")
    def invoice(invoice_id):
        s = g.store
        inv = s.get("invoice", invoice_id)
        if inv is None:
            abort(404)
        c = s.get("contract", inv.contract_id)
        runs = sorted([r for r in s.list("check_run") if r.invoice_id == invoice_id],
                      key=lambda r: int(r.run_id.rsplit("#check", 1)[1]))
        decisions = sorted([d for d in s.list("decision") if d.invoice_id == invoice_id],
                           key=lambda d: int(d.decision_id.rsplit("#decision", 1)[1]))
        history = []
        for e in s.audit_entries():
            if e["entity"] == "invoice" and e["entity_id"] == invoice_id:
                history.append(e)
        return render_template("invoice.html", inv=inv, c=c, runs=runs, decisions=decisions,
                               last=runs[-1] if runs else None, history=history, ACTION_TEXT=ACTION_TEXT)

    @app.post("/invoices/<invoice_id>/check")
    @action
    def check(invoice_id):
        run = g.svc.check_invoice(g.user, invoice_id)
        flash(f"Checks finished: {OUTCOME_TXT[run.outcome]}.", "ok" if run.outcome == "CLEAR" else "warn")
        return redirect(url_for("invoice", invoice_id=invoice_id) + "#result")

    @app.post("/invoices/<invoice_id>/decide")
    @action
    def decide(invoice_id):
        d = g.svc.decide_payment(g.user, invoice_id, request.form.get("decision", ""),
                                 request.form.get("reason", "").strip())
        msg = {"approve": "Payment approved", "hold": "Payment put on hold", "reject": "Payment rejected"}[d.decision]
        flash(msg + (" despite the problems found. Your written reason is in the activity log." if d.override else "."),
              "ok")
        return redirect(url_for("invoice", invoice_id=invoice_id))

    @app.route("/invoices/new", methods=["GET", "POST"])
    def new_invoice():
        s = g.store
        contracts = s.list("contract")
        if request.method == "GET":
            return render_template("new_invoice.html", contracts=contracts)
        return _create_invoice(contracts)

    @action
    def _create_invoice(contracts):
        s = g.store
        c = next((x for x in contracts if x.contract_id == request.form.get("contract_id")), None)
        if c is None:
            raise KeyError("Choose a contract.")
        month = int(request.form.get("month", "5"))
        if not 1 <= month <= 12:
            raise ValueError("Choose a billing month.")
        start, end = date(2026, month, 1), date(2026, month, monthrange(2026, month)[1])
        lines = []
        for code in c.rates:
            qty = _num(request.form.get(f"qty_{code}", "0"), "quantity")
            rate = _num(request.form.get(f"rate_{code}", "0"), "price")
            if qty:
                lines.append(InvoiceLine(code, qty, rate, round(qty * rate, 2)))
        if not lines:
            raise ValueError("Enter a quantity for at least one service.")
        number = request.form.get("number", "").strip()[:20] or f"WEB-{secrets.token_hex(2).upper()}"
        n = len([i for i in s.list("invoice") if i.invoice_id.startswith("WEB-")]) + 1
        inv = Invoice(invoice_id=f"WEB-INV-{n}", contract_id=c.contract_id, invoice_number=number,
                      period_start=start, period_end=end, received_on=boxes.as_of,
                      total=round(sum(l.amount for l in lines), 2), lines=lines)
        g.svc.record_invoice(g.user, inv)
        flash("Invoice logged. Now run the pre-payment checks on it.", "ok")
        return redirect(url_for("invoice", invoice_id=inv.invoice_id))

    # Step 4 ------------------------------------------------------------------------
    @app.get("/activity")
    def activity():
        entries = list(reversed(g.store.audit_entries()))
        return render_template("activity.html", entries=entries, ACTION_TEXT=ACTION_TEXT,
                               verified=session.pop("verify_result", None))

    @app.post("/activity/verify")
    def verify():
        ok, bad = g.store.verify_audit()
        session["verified"] = True
        session["verify_result"] = {"ok": ok, "bad": bad, "n": len(g.store.audit_entries())}
        return redirect(url_for("activity"))

    @app.get("/dashboard")
    def dashboard():
        return render_dashboard(g.store, boxes.as_of)

    @app.get("/real-contract")
    def real_contract_page():
        d = real_contract.load()
        c = d["contract"]
        return render_template("real_contract.html", d=d, start=date.fromisoformat(c["start_date"]),
                               end=date.fromisoformat(c["end_date"]),
                               sims=real_contract.simulated_checks(boxes.policy))

    @app.errorhandler(404)
    def not_found(e):
        return render_template("message.html", title="Page not found",
                               text="That page doesn't exist in this demo."), 404

    return app


def _num(v: str, what: str) -> float:
    try:
        x = float(str(v).replace(",", "").replace("$", "").strip() or 0)
    except ValueError:
        raise ValueError(f"Enter a number for the {what}.")
    if x < 0 or x > 1e9:
        raise ValueError(f"Enter a {what} between 0 and 1,000,000,000.")
    return x


def _plain_error(e: Exception) -> str:
    msg = str(e.args[0]) if e.args else str(e)
    if "20+ characters" in msg:
        return ("The checks found problems with this invoice. To approve it anyway, write a reason of at least "
                "20 characters explaining why. It will be kept in the activity log.")
    if "REVIEW outcome" in msg:
        return "The checks found minor issues. Add a short note saying what you looked at before approving."
    if "run pre-payment checks" in msg:
        return "Run the pre-payment checks before deciding on payment."
    return msg
