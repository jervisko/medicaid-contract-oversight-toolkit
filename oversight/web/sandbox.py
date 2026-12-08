"""Per-visitor sandboxes for the hosted demo.

Each visitor gets a private copy of the fictional sample data, so nobody sees anyone else's clicks.
The copy is the full demo scenario with a few steps deliberately left open for the visitor to do:

  * one contract requirement (the annual medical loss ratio report) is still awaiting approval;
  * the vendor's April activity report has arrived but nobody has reviewed it yet;
  * invoice 1004 for April has arrived but has not been checked or decided.
"""
from __future__ import annotations

import json
import os
import secrets
import shutil
import tempfile
import threading
import time
from datetime import date
from pathlib import Path

from ..checks import Policy
from ..demo import SAMPLE_DIR, load_scenario
from ..service import OversightService
from ..store import Store

SCENARIO = SAMPLE_DIR / "scenario.json"
LEFT_FOR_VISITOR = {
    "term_review": ("DEMO-MC-2026-001", "MC-MLR-01"),
    "timeline": [("review", "S-EB-STAT-04"), ("check", "EB-INV-1004"), ("decide", "EB-INV-1004")],
}
MAX_AGE_SECONDS = 24 * 3600
MAX_SANDBOXES = 300


def sandbox_scenario() -> dict:
    sc = json.loads(SCENARIO.read_text())
    contract, lib_id = LEFT_FOR_VISITOR["term_review"]
    sc["term_reviews"] = [r for r in sc["term_reviews"]
                          if not (r["contract"] == contract and r["library_id"] == lib_id)]
    skip = set(LEFT_FOR_VISITOR["timeline"])
    sc["timeline"] = [e for e in sc["timeline"] if (e["type"], e.get("id") or e.get("invoice")) not in skip]
    return sc


class Sandboxes:
    def __init__(self, root: str | Path | None = None, policy: Policy | None = None):
        self.root = Path(root or os.environ.get("SANDBOX_DIR") or Path(tempfile.gettempdir()) / "oversight-sandboxes")
        self.root.mkdir(parents=True, exist_ok=True)
        self.policy = policy or Policy.load()
        sc = sandbox_scenario()
        self.as_of = date.fromisoformat(sc["as_of"])
        self._lock = threading.Lock()
        self.template = self.root / "_template.db"
        tmp = self.root / f"_template.{secrets.token_hex(4)}.db"
        store = Store(str(tmp))
        load_scenario(store, OversightService(store, self.policy), sc, SCENARIO.parent, log=lambda *a: None)
        store.conn.close()
        os.replace(tmp, self.template)

    def path(self, sid: str) -> Path:
        return self.root / f"sb_{sid}.db"

    def exists(self, sid: str | None) -> bool:
        return bool(sid) and sid.isalnum() and self.path(sid).exists()

    def create(self) -> str:
        self._cleanup()
        sid = secrets.token_hex(16)
        shutil.copyfile(self.template, self.path(sid))
        return sid

    def reset(self, sid: str) -> None:
        shutil.copyfile(self.template, self.path(sid))

    def open(self, sid: str) -> Store:
        return Store(str(self.path(sid)))

    def _cleanup(self) -> None:
        with self._lock:
            files = sorted(self.root.glob("sb_*.db"), key=lambda p: p.stat().st_mtime)
            now = time.time()
            for i, p in enumerate(files):
                if now - p.stat().st_mtime > MAX_AGE_SECONDS or len(files) - i >= MAX_SANDBOXES:
                    p.unlink(missing_ok=True)
