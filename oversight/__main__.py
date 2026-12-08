"""Command line: python -m oversight <command>"""
import argparse
import json
import sys
from dataclasses import asdict

from .extract import RuleBasedExtractor, read_contract
from .library import RuleLibrary
from .store import Store, _json_default


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="oversight", description="Medicaid contract oversight toolkit (Phase 1 demo)")
    sub = p.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("demo", help="run the fictional sample scenario end-to-end")
    d.add_argument("--out", default="demo_output")
    e = sub.add_parser("extract", help="propose obligation terms from a contract (.txt or .pdf)")
    e.add_argument("file")
    e.add_argument("--ai", action="store_true",
                   help="read free-form contract language with Claude (needs the [ai] extra and an API key)")
    e.add_argument("--model", default=None, help="Claude model id for --ai (default: claude-opus-5-5)")
    e.add_argument("--parts", type=int, default=None,
                   help="with --ai: read only the first N parts (about 40 pages each) for a cheaper test")
    e.add_argument("--effort", default="high", choices=["low", "medium", "high"],
                   help="with --ai: how carefully the model reads (lower is cheaper)")
    e.add_argument("--out", default=None, help="write the results to this file (UTF-8) instead of the screen")
    sub.add_parser("library", help="list the obligation rule library")
    v = sub.add_parser("verify-audit", help="verify the audit-trail hash chain in a database")
    v.add_argument("db")
    a = p.parse_args(argv)

    if a.cmd == "demo":
        from .demo import run_demo
        return 0 if run_demo(a.out)["audit_ok"] else 1
    if a.cmd == "extract":
        text = read_contract(a.file)
        if a.ai:
            from .ai_extract import DEFAULT_MODEL, LLMExtractor
            extractor = LLMExtractor(RuleLibrary.load(), model=a.model or DEFAULT_MODEL, effort=a.effort,
                                     progress=lambda msg: print(msg, file=sys.stderr, flush=True),
                                     cache_dir=".ai_cache", max_parts=a.parts)
        else:
            extractor = RuleBasedExtractor(RuleLibrary.load())
        r = extractor.extract(text, source_file=a.file)
        result = json.dumps({"contract": asdict(r.contract), "terms": [asdict(t) for t in r.terms],
                             "warnings": r.warnings}, indent=2, default=_json_default)
        if a.out:
            with open(a.out, "w", encoding="utf-8") as fh:
                fh.write(result + "\n")
            print(f"Wrote {len(r.terms)} proposed terms to {a.out}", file=sys.stderr)
        else:
            print(result)
        return 0
    if a.cmd == "library":
        lib = RuleLibrary.load()
        print(f"Rule library v{lib.version}")
        for t in lib.templates:
            print(f"  {t.id:<11} {t.title:<62} {t.citation or t.source or ''}")
        return 0
    if a.cmd == "verify-audit":
        ok, bad = Store(a.db).verify_audit()
        print("Audit trail verified" if ok else f"Audit trail BROKEN at entry #{bad}")
        return 0 if ok else 1
    return 2


if __name__ == "__main__":
    sys.exit(main())
