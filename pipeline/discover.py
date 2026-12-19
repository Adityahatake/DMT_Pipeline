import os
"""Find Canadian candidate companies (SOP 01 input: 'raw Canadian company leads').
1. Google Maps through Apify (paid, ceiling per run)   2. Tavily service-phrase searches (1 credit each).
Known domains (sheet, held file, earlier rounds, social/directories) are skipped before anything is spent."""
import glob

import common as C
import search


def known_domains(include_sheet=True):
    """Every domain already judged, held, or on the DMT sheet tab, plus social networks and directories."""
    known = {C.domain_key(d) for d in C.cfg()["matching"]["skip_domains"]}
    for f in glob.glob(str(C.WORK / "rounds" / "*" / "candidates.jsonl")):
        known |= {r["domain"] for r in C.read_jsonl(f)}
    for r in C.read_csv(C.WORK / "held.csv"): known.add(C.domain_key(r.get("Canonical_Website_URL", "")))
    for f in glob.glob(str(C.WORK / "appended" / "*.csv")):
        for r in C.read_csv(f): known.add(C.domain_key(r.get("Canonical_Website_URL", "")))
    if include_sheet and C.env("GOOGLE_SHEET_ID") and C.env("GOOGLE_APPLICATION_CREDENTIALS"):
        try:
            tok = C.sheets_token()
            for tab in C.cfg()["sheet"]["dedupe_tabs"]:
                if tab in C.tab_titles(tok):
                    known |= {C.domain_key(r.get("Canonical_Website_URL", "")) for r in C.read_column_range(tab, tok)[1]}
        except Exception as e: print("WARNING: could not read the sheet for duplicates:", type(e).__name__, "- only local files were used")
    known.discard("")
    return known


def is_skipped(domain, known):
    return not domain or any(domain == k or domain.endswith("." + k) for k in known)


def maps_queries(cities=None, terms=None):
    d = C.cfg()["discover"]; out = []
    for c in (cities or d["cities"]):
        out += [t.format(city=c) for t in (terms or d["maps_terms"])]
        if not terms and c in d["french_cities"]: out += [t.format(city=c) for t in d["maps_terms_fr"]]      # French trade terms only where French is the working language
    return out


def tavily_queries(cities=None):
    d = C.cfg()["discover"]; out = []
    only = [x for x in os.environ.get("DMT_TQ_ONLY", "").split("|") if x]          # optional: run only templates containing one of these substrings
    for q in d["tavily_queries"]:
        if only and not any(x in q for x in only): continue
        out += [q.format(city=c) for c in (cities or d["cities"])] if "{city}" in q else [q]
    return out


def candidates_from_maps(items, known):
    out = {}
    for it in items:
        if str(it.get("countryCode", "")).upper() != "CA": continue               # Canada only (SOP 01 s3), no exceptions
        w = it.get("website") or ""
        dom = C.domain_key(w)
        if not dom or is_skipped(dom, known) or dom in out: continue
        out[dom] = {"domain": dom, "title": it.get("title", ""), "website": w, "city": it.get("city", ""), "state": it.get("state", ""),
                    "category": it.get("categoryName", ""), "country_code": "CA", "source": "maps"}
    return list(out.values())


def candidates_from_tavily(results, known, query):
    out = {}
    for r in results:
        dom = C.domain_key(r.get("url", ""))
        if is_skipped(dom, known) or dom in out: continue
        out[dom] = {"domain": dom, "title": r.get("title", ""), "website": "https://" + dom, "source": "tavily", "query": query, "snippet": (r.get("content") or "")[:300]}
    return list(out.values())


def plan(cities, terms, use_maps, use_tavily, max_queries=None):
    mq = maps_queries(cities, terms)[:max_queries] if use_maps else []
    tq = tavily_queries(cities)[:max_queries] if use_tavily else []
    return {"maps_queries": mq, "tavily_queries": tq, "maps_max_usd": search.maps_cost(len(mq)), "tavily_credits": len(tq)}


def run(round_name, cap, credits, dry_run=False, cities=None, terms=None, use_maps=True, use_tavily=True, max_queries=None):
    p = plan(cities, terms, use_maps, use_tavily, max_queries)
    print(f"planned: {len(p['maps_queries'])} Maps queries (max ${p['maps_max_usd']}), {p['tavily_credits']} Tavily queries ({p['tavily_credits']} credits)")
    print(f"balance: Apify room ${C.apify_room()} of cap ${C.apify_cap()}; Tavily used {C.tavily_used()} of cap {C.tavily_cap()}")
    if dry_run:
        for q in p["maps_queries"][:15] + p["tavily_queries"][:15]: print("  ", q)
        return []
    if (use_maps and not cap) or (use_tavily and not credits): raise SystemExit("paid step: pass --cap <usd> for Maps and --credits <n> for Tavily (use --no-maps / --no-tavily to skip one)")
    rd = C.round_dir(round_name); known = known_domains(); found = {}
    C.reset_step_counter()
    if use_maps and p["maps_queries"]:
        before = C.spent_total(); qs = p["maps_queries"]
        for i in range(0, len(qs), 10):
            room = cap - (C.spent_total() - before)
            est = search.maps_cost(len(qs[i:i + 10]))
            if room < 0.05: print("Maps step cap reached"); break
            try: status, items, run_id = search.maps_search(qs[i:i + 10], min(room, est * 1.5))
            except Exception as e: print(f"maps batch {i // 10} failed ({type(e).__name__}: {e}); results so far are kept. Recover a paid run with: run.py recover --run-id <id>"); break
            for c in candidates_from_maps(items, known | set(found)): found[c["domain"]] = c
            old = {r["domain"] for r in C.read_jsonl(rd / "candidates.jsonl")}
            C.append_jsonl(rd / "candidates.jsonl", [c for c in found.values() if c["domain"] not in old])          # saved after every batch
            print(f"maps batch {i // 10}: {status}, {len(items)} places, {len(found)} new domains so far (run {run_id})", flush=True)
    if use_tavily:
        from concurrent.futures import ThreadPoolExecutor
        dry, qs, stop = 0, p["tavily_queries"], False

        def one(q):
            try: return q, search.tavily_search(q, step_cap=credits), None
            except C.BudgetError as e: return q, None, e
            except Exception as e: return q, None, e
        with ThreadPoolExecutor(10) as ex:                                   # 10 searches at a time; the credit ledger is locked, so the cap still holds
            for i in range(0, len(qs), 10):
                for q, res, err in ex.map(one, qs[i:i + 10]):
                    if err is not None:
                        if isinstance(err, C.BudgetError): print(err); stop = True
                        continue
                    new = candidates_from_tavily(res, known | set(found), q)
                    for c in new: found[c["domain"]] = c
                    dry = 0 if new else dry + 1
                if stop: break
                if dry >= C.cfg()["discover"]["stop_after_no_new"]: print("stopping Tavily: no new domain in", dry, "queries in a row"); break
    old = {r["domain"] for r in C.read_jsonl(rd / "candidates.jsonl")}
    C.append_jsonl(rd / "candidates.jsonl", [c for c in found.values() if c["domain"] not in old])
    print(f"discover: {len(found)} new candidate domains -> {rd / 'candidates.jsonl'}; Apify spent ${C.spent_total()}, Tavily used {C.tavily_used()}")
    return list(found.values())
