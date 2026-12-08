"""Step 2 — Turn approved obligations into a dated register of deliverables."""
from datetime import date, timedelta

from .models import Contract, Deliverable, ObligationTerm, Submission


def _month_end(d: date) -> date:
    nxt = date(d.year + (d.month == 12), d.month % 12 + 1, 1)
    return nxt - timedelta(days=1)


def _add_months(d: date, n: int) -> date:
    y, m = divmod(d.month - 1 + n, 12)
    return date(d.year + y, m + 1, 1)


def periods(frequency: str, start: date, end: date) -> list[tuple[date, date]]:
    """Reporting periods overlapping [start, end], clipped to the contract term.

    monthly / quarterly follow calendar months / quarters; annual follows contract years.
    """
    out: list[tuple[date, date]] = []
    if frequency in ("monthly", "quarterly"):
        step = 1 if frequency == "monthly" else 3
        cur = date(start.year, start.month if step == 1 else (start.month - 1) // 3 * 3 + 1, 1)
        while cur <= end:
            pend = _month_end(_add_months(cur, step - 1))
            out.append((max(cur, start), min(pend, end)))
            cur = _add_months(cur, step)
    elif frequency == "annual":
        cur = start
        while cur <= end:
            try:
                nxt = cur.replace(year=cur.year + 1)
            except ValueError:  # Feb 29
                nxt = cur.replace(year=cur.year + 1, day=28)
            out.append((cur, min(nxt - timedelta(days=1), end)))
            cur = nxt
    return out


def build_schedule(contract: Contract, term: ObligationTerm) -> list[Deliverable]:
    if term.status != "approved" or term.frequency == "event_driven":
        return []
    if term.frequency == "one_time":
        if term.fixed_due_date is None:
            return []
        spans = [(contract.start_date, min(term.fixed_due_date, contract.end_date), term.fixed_due_date)]
    else:
        spans = [(s, e, e + timedelta(days=term.due_offset_days))
                 for s, e in periods(term.frequency, contract.start_date, contract.end_date)]
    return [
        Deliverable(deliverable_id=f"{term.term_id}:{s.isoformat()}", term_id=term.term_id,
                    contract_id=contract.contract_id, period_start=s, period_end=e, due_date=due)
        for s, e, due in spans
    ]


def latest_submission(deliverable_id: str, submissions: list[Submission]) -> Submission | None:
    subs = [s for s in submissions if s.deliverable_id == deliverable_id]
    return max(subs, key=lambda s: (s.submitted_on, s.submission_id)) if subs else None


def deliverable_status(d: Deliverable, submissions: list[Submission], as_of: date) -> str:
    """accepted | rejected | under_review | overdue | due_soon | upcoming"""
    sub = latest_submission(d.deliverable_id, submissions)
    if sub is not None:
        return {True: "accepted", False: "rejected", None: "under_review"}[sub.accepted]
    if d.due_date < as_of:
        return "overdue"
    return "due_soon" if (d.due_date - as_of).days <= 14 else "upcoming"
