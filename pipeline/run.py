"""Entry point.  PYTHONUTF8=1 py pipeline/run.py <step> --round r1 [options]      (steps: see docs/RULES.md or --help)
Paid steps (discover, owners google/leads/tavily, verify, qc) refuse to run without an explicit cap. --dry-run prints the plan and the maximum cost."""
import argparse, json, os, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common as C

STEPS = ["prep", "draft", "people", "corro", "merge", "findp", "findn", "draft02", "header", "check", "discover", "scan", "review", "sop01", "owners", "verify", "sop02", "qc", "hold", "status", "append", "search", "recover"]


def mask(k): return "…" + k[-4:] if k else "(none)"


def check(a):
    print("config budget caps ->", f"Apify ${C.apify_cap()} (env APIFY_BUDGET_USD={C.env('APIFY_BUDGET_USD') or 'unset'}, config {C.cfg()['budget']['apify_usd']}),",
          f"Tavily {C.tavily_cap()} credits (env {C.env('TAVILY_CREDIT_CAP') or 'unset'}, config {C.cfg()['budget']['tavily_credits']})")
    print(f"ledgers: Apify spent ${C.spent_total()}, Tavily used {C.tavily_used()}   (workdir {C.WORK})")
    bal = sorted(((C.apify_balance(t), t) for t in C.apify_tokens()), key=lambda x: -(x[0] if x[0] is not None else -99))
    live = [(b, t) for b, t in bal if b is not None and b >= 0.5]
    print(f"  apify keys: {len(bal)} configured, {sum(1 for b, _ in bal if b is None)} invalid/unreachable, {len(live)} with >= $0.50; best 3:",
          ", ".join(f"{mask(t)} ${b:.2f}" for b, t in live[:3]) or "none", "(one run uses ONE key, so a run ceiling cannot exceed the best single balance)")
    keys = C.tavily_keys(); print(f"  tavily: {len(keys)} keys configured" + (" (use --live to spend 1 credit testing the first)" if not a.live else ""))
    if a.live and keys:
        import search
        try: print("  tavily live test:", len(search.tavily_search("dynamic trajectory memory", step_cap=1)), "results (1 credit)")
        except Exception as e: print("  tavily live test failed:", type(e).__name__, e)
    sid, cred = C.env("GOOGLE_SHEET_ID"), C.env("GOOGLE_APPLICATION_CREDENTIALS")
    print("sheet:", mask(sid), "| service account file:", "found" if cred and os.path.exists(C.cred_path()) else "MISSING", "|", "target tab", repr(C.cfg()["sheet"]["tab"]))
    if sid and cred and os.path.exists(C.cred_path()):
        try:
            tok = C.sheets_token(); titles = C.tab_titles(tok); tab = C.cfg()["sheet"]["tab"]
            print("  tabs on the sheet:", titles)
            if tab in titles:
                hdr, recs = C.read_column_range(tab, tok); cols = C.cfg()["sheet"]["columns"]
                print(f"  {tab}: {len(recs)} rows; header", "EMPTY" if not hdr else ("matches config" if hdr == cols else "DIFFERS from config: " + " | ".join(hdr)))
            else: print(f"  tab {tab!r} not found: create it (empty) before the first append")
        except Exception as e: print("  sheet check failed:", type(e).__name__, str(e)[:160])


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("step", choices=STEPS); p.add_argument("--round", default="r1")
    p.add_argument("--cap", type=float, help="Apify USD ceiling for this step"); p.add_argument("--credits", type=int, help="Tavily credit ceiling for this step")
    p.add_argument("--dry-run", action="store_true"); p.add_argument("--judgments"); p.add_argument("--stage", choices=["site", "tavily", "google", "leads"])
    p.add_argument("--sop", type=int, choices=[1, 2], default=1); p.add_argument("--limit", type=int); p.add_argument("--domains", nargs="*")
    p.add_argument("--n", type=int, default=0); p.add_argument("--confirm", action="store_true"); p.add_argument("--write-header", action="store_true")
    p.add_argument("--no-maps", action="store_true"); p.add_argument("--no-tavily", action="store_true"); p.add_argument("--cities", help="comma separated override")
    p.add_argument("--max-queries", type=int); p.add_argument("--terms", help="pipe-separated maps terms with {city}"); p.add_argument("--redo", action="store_true"); p.add_argument("--escalated", action="store_true"); p.add_argument("--picks", nargs="*"); p.add_argument("--live", action="store_true")
    p.add_argument("--q"); p.add_argument("--include", nargs="*"); p.add_argument("--run-id")
    a = p.parse_args(); s = a.step
    if s == "header": import append; append.write_header(a.confirm)
    elif s == "check": check(a)
    elif s == "prep": import prep; prep.run(a.round)
    elif s == "draft": import prep; prep.draft(a.round, a.picks)
    elif s == "people": import prep; prep.add_people(a.round)
    elif s == "findp": import prep; prep.find_people(a.round, a.credits)
    elif s == "merge": import prep; prep.merge_people(a.round)
    elif s == "findn": import prep; prep.find_names(a.round, a.credits)
    elif s == "corro": import prep; prep.corroborate(a.round, a.credits)
    elif s == "draft02": import prep; prep.draft_j02(a.round)
    elif s == "discover":
        import discover; discover.run(a.round, a.cap, a.credits, a.dry_run, a.cities.split(",") if a.cities else None, a.terms.split("|") if a.terms else None, not a.no_maps, not a.no_tavily, a.max_queries)
    elif s == "scan": import scan; scan.run(a.round, a.limit)
    elif s == "review":
        if a.sop == 1: import scan; scan.review01(a.round)
        else: import verify; verify.write_review(a.round)
    elif s == "sop01": import sop01; sop01.run(a.round, a.judgments)
    elif s == "owners":
        if not a.stage: raise SystemExit("--stage site|tavily|google|leads")
        import owners; owners.run(a.round, a.stage, a.cap, a.credits, a.dry_run, set(a.domains) if a.domains else None, a.limit)
    elif s == "verify": import verify; verify.run(a.round, a.credits, a.dry_run)
    elif s == "sop02":
        if not a.judgments: raise SystemExit("--judgments <file> (IDs come from rounds/<r>/review_sop02.txt)")
        import sop02; sop02.run(a.round, a.judgments)
    elif s == "qc": import qc; qc.run(a.round, a.credits, a.dry_run, a.redo, a.escalated)
    elif s == "hold": import hold; hold.run(a.round)
    elif s == "status": import hold; hold.status()
    elif s == "append":
        if not a.n: raise SystemExit("--n <rows> (shows the plan; add --confirm to write)")
        import append; append.run(a.n, a.confirm, a.write_header)
    elif s == "search":                                       # the single targeted search of the Gate 5 correction loop
        if not (a.q and a.credits): raise SystemExit('--q "query" --credits 1 [--include domain ...]')
        import search; C.reset_step_counter()
        for r in search.tavily_search(a.q, a.include, step_cap=a.credits): print(r.get("url"), "::", (r.get("title") or "")[:90], "::", (r.get("content") or "")[:240].replace("\n", " "))
    elif s == "recover":
        if not a.run_id: raise SystemExit("--run-id <apify run id>")
        status, items, run = C.apify_recover(a.run_id); C.atomic_write(C.WORK / f"recovered_{run}.json", json.dumps(items)); print(status, len(items), "items ->", C.WORK / f"recovered_{run}.json")


if __name__ == "__main__":
    main()
