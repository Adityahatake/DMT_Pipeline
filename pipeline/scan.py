"""Free site scan: home page + up to seven useful internal pages per candidate. Produces DOSSIERS, not decisions:
Canada signals, concrete-evidence candidates by category, hype-only flags, and e-mails published on the site.
Keyword hits are only candidates: Claude reads every one and judges it (blogs, tool vendors and cookie notices also match)."""
import re
from concurrent.futures import ThreadPoolExecutor

import common as C
import gates, web

AI_WORDS = r"(?i)\b(?:ai|a\.i\.|artificial intelligence|machine learning|llm|automation|intelligence artificielle|apprentissage automatique)\b"


def evidence_patterns():
    return {k: v for k, v in C.cfg()["scan"]["evidence"].items() if re.match(r"p\d_", k)}


def scan_text(pages):
    """pages: [{'url','text'}] -> (canada signals, evidence hits by category, ai_word_count)."""
    can, ev, ai = [], {}, 0
    for p in pages:
        for kind, snip in gates.find_canada_signals(p["text"]): can.append({"kind": kind, "snippet": snip, "url": p["url"]})
        for cat, rx in evidence_patterns().items():
            for s in C.snippets(p["text"], rx, 100, 100, limit=3): ev.setdefault(cat, []).append({"snippet": s, "url": p["url"]})
        ai += len(re.findall(AI_WORDS, p["text"]))
    return can, ev, ai


def auto_reject(d):
    """Safe automatic rejects only (nothing here can ever approve a company)."""
    if not d["ok"]: return "R04-INACTIVE-ENTITY", "site unreachable or empty on both https:// and http://www."
    if d["canada"]["strength"] == "none" and not d["domain"].endswith(".ca"): return "R01-NON-CANADIAN", "no Canadian address, province, postal code or the word Canada on the scanned pages"
    if not d["evidence"]: return "R02-HYPE-ONLY", ("AI/automation words only, no concrete workflow, engineering or delivery pattern" if d["ai_words"] else "no AI, workflow or delivery signal on the scanned pages")
    return "", ""


def scan_one(c):
    dom = c["domain"]; h = web.home(dom)
    if not h["status"] or not h["text"]:
        d = {"domain": dom, "ok": 0, "pages": [], "canada": {"strength": "none", "signals": []}, "evidence": {}, "ai_words": 0, "emails": []}
        d["auto_code"], d["auto_reason"] = auto_reject(d); return d
    urls = web.pick_pages(h.get("final") or h["url"], h["links"])
    pages = [{"url": h["url"], "text": h["text"]}] + [{"url": p["url"], "text": p["text"]} for p in web.fetch_many(urls, threads=4) if p["status"]]
    can, ev, ai = scan_text(pages)
    emails = sorted({e for u in [h["url"]] + urls for e in web.get_page(u)["emails"] if C.domain_key(e.split("@")[1]).endswith(dom)})
    d = {"domain": dom, "ok": 1, "title": c.get("title", ""), "source": c.get("source", ""), "pages": [{"url": p["url"], "chars": len(p["text"])} for p in pages],
         "canada": {"strength": gates.canada_strength([(x["kind"], "") for x in can]), "signals": can[:8]}, "evidence": {k: v[:4] for k, v in ev.items()}, "ai_words": ai, "emails": emails[:6]}
    d["auto_code"], d["auto_reason"] = auto_reject(d)
    return d


def run(round_name, limit=None):
    rd = C.round_dir(round_name)
    cands = C.read_jsonl(rd / "candidates.jsonl")
    done = {r["domain"] for r in C.read_jsonl(rd / "scan.jsonl")}
    todo = [c for c in cands if c["domain"] not in done][:limit]
    print(f"scan: {len(cands)} candidates, {len(todo)} to scan")
    n = 0
    with ThreadPoolExecutor(C.cfg()["scan"]["threads"]) as ex:
        for d in ex.map(scan_one, todo):                       # each result is saved as it arrives, so a rerun resumes
            C.append_jsonl(rd / "scan.jsonl", [d]); n += 1
            if n % 25 == 0: print(f"  scanned {n}/{len(todo)}", flush=True)
    rows = C.read_jsonl(rd / "scan.jsonl")
    live = [r for r in rows if not r.get("auto_code")]
    print(f"scan done: {len(rows)} scanned, {sum(r['ok'] for r in rows)} reachable, {len(live)} with Canada + evidence hits (to read), {len(rows) - len(live)} auto-rejected")


def review01(round_name, out=None):
    """Write the reading list: one compact dossier per company that has no judgment yet."""
    rd = C.round_dir(round_name)
    judged = {j["domain"] for j in C.read_jsonl(rd / "sop01_judged.jsonl")}
    lines = []
    for r in C.read_jsonl(rd / "scan.jsonl"):
        if r.get("auto_code") or r["domain"] in judged: continue
        lines.append(f"=== {r['domain']} | {r.get('title', '')} | Canada: {r['canada']['strength']} | source: {r.get('source', '')}")
        for s in r["canada"]["signals"][:4]: lines.append(f"  CANADA[{s['kind']}] {s['url']} :: {s['snippet']}")
        for cat, hits in r["evidence"].items():
            for h in hits[:2]: lines.append(f"  EVIDENCE[{cat}] {h['url']} :: {h['snippet']}")
        if r["emails"]: lines.append("  emails on site: " + ", ".join(r["emails"]))
    path = out or rd / "review_sop01.txt"
    C.atomic_write(path, "\n".join(lines) + "\n")
    print(f"review list: {sum(1 for l in lines if l.startswith('==='))} companies -> {path}")
    return path
