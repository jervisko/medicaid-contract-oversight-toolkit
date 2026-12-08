"""SQLite storage: a simple document store for records plus an append-only, hash-chained audit log.

Phase 1 keeps records as JSON documents so the data model can change quickly during expert
review (Phase 2) without migrations. The audit log is a real table because it must be tamper-evident.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import types
from dataclasses import asdict, fields, is_dataclass
from datetime import date, datetime, timezone
from typing import Union, get_args, get_origin, get_type_hints

from . import models as m

KINDS = {
    "contract": m.Contract,
    "term": m.ObligationTerm,
    "deliverable": m.Deliverable,
    "submission": m.Submission,
    "invoice": m.Invoice,
    "check_run": m.CheckRun,
    "decision": m.PaymentDecision,
}
GENESIS_HASH = "0" * 64


def _json_default(v):
    if isinstance(v, (date, datetime)):
        return v.isoformat()
    raise TypeError(f"not serializable: {type(v)}")


def to_json(obj) -> str:
    return json.dumps(asdict(obj), default=_json_default, sort_keys=True)


def _decode(tp, v):
    if v is None:
        return None
    origin = get_origin(tp)
    if origin in (Union, types.UnionType):
        inner = [a for a in get_args(tp) if a is not type(None)]
        return _decode(inner[0], v)
    if origin is list:
        (item,) = get_args(tp)
        return [_decode(item, x) for x in v]
    if origin is dict:
        return dict(v)
    if tp is date:
        return date.fromisoformat(v)
    if is_dataclass(tp):
        return from_dict(tp, v)
    return v


def from_dict(cls, data: dict):
    hints = get_type_hints(cls)
    return cls(**{f.name: _decode(hints[f.name], data[f.name]) for f in fields(cls) if f.name in data})


def record_id(obj) -> str:
    return getattr(obj, fields(obj)[0].name)


class Store:
    def __init__(self, path: str = ":memory:"):
        self.conn = sqlite3.connect(path)
        self.conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS records (
                kind TEXT NOT NULL, id TEXT NOT NULL, contract_id TEXT, data TEXT NOT NULL,
                PRIMARY KEY (kind, id));
            CREATE TABLE IF NOT EXISTS audit_log (
                seq INTEGER PRIMARY KEY, ts TEXT NOT NULL, actor TEXT NOT NULL, role TEXT NOT NULL,
                action TEXT NOT NULL, entity TEXT NOT NULL, entity_id TEXT NOT NULL,
                details TEXT NOT NULL, prev_hash TEXT NOT NULL, hash TEXT NOT NULL);
            CREATE TRIGGER IF NOT EXISTS audit_no_update BEFORE UPDATE ON audit_log
                BEGIN SELECT RAISE(ABORT, 'audit log is append-only'); END;
            CREATE TRIGGER IF NOT EXISTS audit_no_delete BEFORE DELETE ON audit_log
                BEGIN SELECT RAISE(ABORT, 'audit log is append-only'); END;
            """
        )

    # --- records -------------------------------------------------------------
    def put(self, obj) -> None:
        kind = next(k for k, c in KINDS.items() if isinstance(obj, c))
        self.conn.execute(
            "INSERT OR REPLACE INTO records (kind, id, contract_id, data) VALUES (?, ?, ?, ?)",
            (kind, record_id(obj), getattr(obj, "contract_id", None), to_json(obj)),
        )
        self.conn.commit()

    def get(self, kind: str, id_: str):
        row = self.conn.execute("SELECT data FROM records WHERE kind=? AND id=?", (kind, id_)).fetchone()
        return from_dict(KINDS[kind], json.loads(row[0])) if row else None

    def list(self, kind: str, contract_id: str | None = None) -> list:
        sql, args = "SELECT data FROM records WHERE kind=?", [kind]
        if contract_id is not None:
            sql += " AND contract_id=?"
            args.append(contract_id)
        rows = self.conn.execute(sql + " ORDER BY id", args).fetchall()
        return [from_dict(KINDS[kind], json.loads(r[0])) for r in rows]

    # --- audit trail ---------------------------------------------------------
    @staticmethod
    def _hash(prev_hash: str, entry: dict) -> str:
        payload = prev_hash + json.dumps(entry, sort_keys=True, default=_json_default)
        return hashlib.sha256(payload.encode()).hexdigest()

    def audit(self, actor: str, role: str, action: str, entity: str, entity_id: str, details: dict | None = None):
        row = self.conn.execute("SELECT hash FROM audit_log ORDER BY seq DESC LIMIT 1").fetchone()
        prev = row[0] if row else GENESIS_HASH
        entry = {
            "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "actor": actor, "role": role, "action": action,
            "entity": entity, "entity_id": entity_id, "details": details or {},
        }
        h = self._hash(prev, entry)
        self.conn.execute(
            "INSERT INTO audit_log (ts, actor, role, action, entity, entity_id, details, prev_hash, hash)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (entry["ts"], actor, role, action, entity, entity_id,
             json.dumps(entry["details"], sort_keys=True, default=_json_default), prev, h),
        )
        self.conn.commit()

    def audit_entries(self) -> list[dict]:
        cols = ["seq", "ts", "actor", "role", "action", "entity", "entity_id", "details", "prev_hash", "hash"]
        rows = self.conn.execute(f"SELECT {', '.join(cols)} FROM audit_log ORDER BY seq").fetchall()
        out = []
        for r in rows:
            e = dict(zip(cols, r))
            e["details"] = json.loads(e["details"])
            out.append(e)
        return out

    def verify_audit(self) -> tuple[bool, int | None]:
        """Recompute the hash chain. Returns (ok, seq of first bad entry)."""
        prev = GENESIS_HASH
        for e in self.audit_entries():
            entry = {k: e[k] for k in ("ts", "actor", "role", "action", "entity", "entity_id", "details")}
            if e["prev_hash"] != prev or self._hash(prev, entry) != e["hash"]:
                return False, e["seq"]
            prev = e["hash"]
        return True, None
