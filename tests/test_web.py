"""Hosted demo: walk through every task a visitor is asked to do, using Flask's test client."""
import re

import pytest

flask = pytest.importorskip("flask")

from oversight.web import create_app  # noqa: E402


@pytest.fixture()
def client(tmp_path):
    app = create_app(str(tmp_path))
    app.config["TESTING"] = True
    return app.test_client()


def as_role(c, role):
    c.post("/role", data={"role": role})


def page(c, url):
    r = c.get(url)
    assert r.status_code == 200, url
    return r.get_data(as_text=True)


def test_all_pages_load(client):
    for url in ["/", "/requirements", "/reports", "/invoices", "/invoices/EB-INV-1004", "/invoices/new",
                "/activity", "/dashboard"]:
        page(client, url)
    assert client.get("/invoices/NOPE").status_code == 404
    assert "0 of 6 tasks done" in page(client, "/")


def test_visitor_walkthrough(client):
    c = client
    as_role(c, "approver")
    # 1. approve the pending requirement
    assert "Waiting for your approval" in page(c, "/requirements")
    (tid,) = re.findall(r'action="/requirements/([^"]+)"', page(c, "/requirements"))
    c.post(f"/requirements/{tid}", data={"decision": "approve", "owner": "Finance Lead"})
    assert "Waiting for your approval" not in page(c, "/requirements")

    # 3a. checks before the April report is accepted: payment is stopped
    c.post("/invoices/EB-INV-1004/check")
    html = page(c, "/invoices/EB-INV-1004")
    assert "STOPPED" in html and "not yet reviewed and accepted" in html
    # approving over a HOLD without a reason is refused
    r = c.post("/invoices/EB-INV-1004/decide", data={"decision": "approve", "reason": ""}, follow_redirects=True)
    assert "at least 20 characters" in r.get_data(as_text=True)

    # 2. accept the April report; sending back without a note is refused
    r = c.post("/reports/S-EB-STAT-04/review", data={"decision": "reject"}, follow_redirects=True)
    assert "Say why" in r.get_data(as_text=True)
    c.post("/reports/S-EB-STAT-04/review", data={"decision": "accept"})
    assert "Nothing is waiting for review" in page(c, "/reports")

    # 3b. checks again: only the one-day-late warning remains; approve with a note
    c.post("/invoices/EB-INV-1004/check")
    html = page(c, "/invoices/EB-INV-1004")
    assert "LOOK FIRST" in html and "Report arrived late" in html
    c.post("/invoices/EB-INV-1004/decide", data={"decision": "approve", "reason": "One day late, noted."})
    assert 'Current decision: <span class="pill approve">Approved' in page(c, "/invoices/EB-INV-1004")

    # 4. a new invoice at the wrong price, logged by an analyst, is stopped
    as_role(c, "approver")
    r = c.post("/invoices/new", data={"contract_id": "DEMO-EB-2026-001", "month": "5", "number": "1005",
                                      "qty_ADMIN-FEE": "1", "rate_ADMIN-FEE": "25000",
                                      "qty_ENR-PROC": "100", "rate_ENR-PROC": "2.5"}, follow_redirects=True)
    assert "Analyst role" in r.get_data(as_text=True)  # approvers can't log invoices
    as_role(c, "analyst")
    r = c.post("/invoices/new", data={"contract_id": "DEMO-EB-2026-001", "month": "5", "number": "1005",
                                      "qty_ADMIN-FEE": "1", "rate_ADMIN-FEE": "25000",
                                      "qty_ENR-PROC": "100", "rate_ENR-PROC": "3.10"})
    assert r.status_code == 302 and "/invoices/WEB-INV-1" in r.headers["Location"]
    c.post("/invoices/WEB-INV-1/check")
    html = page(c, "/invoices/WEB-INV-1")
    assert "STOPPED" in html and "different price than the contract allows" in html

    # 5. an analyst cannot approve a payment; the attempt is logged
    r = c.post("/invoices/WEB-INV-1/decide", data={"decision": "approve", "reason": "x" * 30}, follow_redirects=True)
    assert "Blocked" in r.get_data(as_text=True)

    # 6. verify the activity log
    r = c.post("/activity/verify", follow_redirects=True)
    assert "Verified: all" in r.get_data(as_text=True)
    assert "6 of 6 tasks done" in page(c, "/")


def test_reset_and_isolation(client, tmp_path):
    c = client
    as_role(c, "approver")
    c.post("/reports/S-EB-STAT-04/review", data={"decision": "accept"})
    other = create_app(str(tmp_path / "other")).test_client()
    assert "Nothing is waiting for review" not in page(other, "/reports")  # visitors don't share data
    c.post("/reset")
    assert "Nothing is waiting for review" not in page(c, "/reports")


def test_log_overdue_report(client):
    c = client
    as_role(c, "analyst")
    html = page(c, "/reports")
    before = html.count('action="/reports/')
    did = re.search(r'name="deliverable_id" value="([^"]+)"', html).group(1)
    r = c.post("/reports/log", data={"deliverable_id": did, "ev_report": "on"}, follow_redirects=True)
    assert "Report logged" in r.get_data(as_text=True)
    assert 'action="/reports/WEB-S-1/review"' in page(c, "/reports")


def test_real_contract_page(client):
    html = page(client, "/real-contract")
    assert "MAXIMUS Health Services" in html and "11,888,545" in html
    assert html.count("Contract wording") == 49
    assert "real, publicly posted contract" in html and "invoices checked against it are simulated" in html
    # the simulated invoices go through the real checks: unpriced service, out of term, over the maximum
    assert html.count("STOPPED") == 3
    assert "outside the contract term" in html and "exceed the contract maximum" in html
    assert "per-member rate is not in this contract document" in html
