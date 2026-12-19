"""Find decision-makers for PASS_TO_SOP02 companies, cheapest source first (SOP 02 s3):
site (free) -> tavily (1 credit per named person) -> google (Apify, ~$0.005/query) -> leads (Apify, ~$0.003/lead).
Every LinkedIn URL is copied from a saved page link or result. Nothing is typed by hand, and no e-mail address is ever guessed."""
import re

import common as C
import gates, search, web

NAME = r"[A-ZÀ-ÖØ-Þ][a-zß-öø-ÿ'’\-]{1,20}(?:\s+(?:[A-Z]\.|(?:de|van|von|di|le|la|du|des)\s)?[A-ZÀ-ÖØ-Þ][a-zß-öø-ÿ'’\-]{1,20}){1,2}"
STOP = {"our", "the", "meet", "team", "contact", "about", "chief", "head", "vice", "managing", "executive", "learn", "read", "more", "services", "solutions", "inc", "ltd",
        "director", "senior", "product", "founder", "officer", "president", "partner", "owner", "leadership", "company", "canada", "toronto", "montreal", "vancouver", "calgary", "ottawa"}


def title_rx():
    t = C.cfg()["tiers"]
    syn = {a for v in C.cfg()["roles"]["synonyms"].values() for a in v if len(a) > 2}                  # same-title synonyms incl. French
    alts = sorted({d for v in t.values() for d in v["designations"]} | syn | {"President", "Owner", "Managing Director", "Partner", "Principal", "General Manager", "Président", "Propriétaire"}, key=len, reverse=True)
    one = "(?:" + "|".join(re.escape(a).replace(r"\ ", r"\s+") for a in alts) + ")"
    return rf"(?i:{one}(?:\s*(?:&|and|/)\s*{one})?)"


def _bad_name(n):
    return any(w.casefold().strip(".") in STOP for w in n.split())


def clean_name(n):
    """Trim heading words stuck to a name ('Leadership Jane Doe' -> 'Jane Doe'); None when nothing name-like is left."""
    t = n.split()
    while t and t[0].casefold().strip(".") in STOP: t.pop(0)
    while t and t[-1].casefold().strip(".") in STOP: t.pop()
    out = " ".join(t)
    return out if len(t) >= 2 and not _bad_name(out) and len(out) <= 40 else None


def extract_people(text):
    """Name/title pairs from flattened page text ('Jane Doe, CEO' or 'CEO - Jane Doe'). Hits are candidates; Claude checks them."""
    T = title_rx(); out = {}
    for rx, order in ((rf"(?P<n>{NAME})\s*[,\-–—|•·:(]*\s*(?:is\s+(?:the\s+)?)?(?P<t>{T})\b", "nt"), (rf"(?P<t>{T})\s*[,\-–—|•·:)]*\s*(?P<n>{NAME})", "tn")):
        for m in re.finditer(rx, text or ""):
            n, t = clean_name(m.group("n").strip()), re.sub(r"\s+", " ", m.group("t")).strip()
            if not n: continue
            out.setdefault(C.person_key(n), {"name": n, "title": t, "ctx": text[max(0, m.start() - 50):m.end() + 60]})
    return list(out.values())


def slug_matches(slug, name):
    sw = [w for w in re.split(r"[-_]", slug) if w and not re.fullmatch(r"[0-9a-f]{5,}|\d+", w)]
    nt = C.tokens(name)
    return len(nt) >= 2 and nt[-1] in sw and (nt[0] in sw or any(w.startswith(nt[0][0]) and w.endswith(nt[-1]) for w in sw))


def email_for(name, emails, dom):
    nt = C.tokens(name)
    for e in emails:
        local, d = e.split("@"); lt = C.qnorm(local.replace(".", " ").replace("_", " ").replace("-", " "))
        if C.domain_key(d).endswith(dom) and len(nt) >= 2 and (nt[-1] in lt.split() or lt.replace(" ", "") in (nt[0] + nt[-1], nt[0][0] + nt[-1], nt[0])): return e
    return ""


def site_people(company):
    dom = company["domain"]; h = web.home(dom)
    if not h["status"]: return []
    urls = [h["url"]] + web.pick_pages(h.get("final") or h["url"], h["links"], 7)
    pages = [web.get_page(u) for u in urls]
    emails = sorted({e for p in pages for e in p["emails"]})
    found = {}
    for p in pages:
        for x in extract_people(p["text"]): found.setdefault(C.person_key(x["name"]), {**x, "source_url": p["url"]})
    links = {u: t for p in pages for u, t in p["links"].items() if C.li_key(u)}
    for u, anchor in links.items():                                           # profile links published on the company's own site
        slug = C.li_key(u)
        hit = next((f for f in found.values() if slug_matches(slug, f["name"])), None)
        if hit: hit.setdefault("li_url", u); hit["li_source"] = "site_link"
        elif re.fullmatch(NAME, anchor or "") and not _bad_name(anchor) and slug_matches(slug, anchor):
            found.setdefault(C.person_key(anchor), {"name": anchor, "title": "", "ctx": "profile link on company page", "source_url": next(iter(urls)), "li_url": u, "li_source": "site_link"})
    out = []
    for f in sorted(found.values(), key=lambda f: (not f.get("li_url"), gates.classify_title(f["title"])[0] != "tier"))[:4]:
        out.append({**f, "domain": dom, "company_id": company["Company_ID"], "company_name": company["Company_Name"], "source": "site", "site_named": True,
                    "email": email_for(f["name"], emails, dom), "email_basis": "site" if email_for(f["name"], emails, dom) else ""})
    return out


def parse_profile_title(t):
    """'Jane Doe - Chief Executive Officer - Acme | LinkedIn' -> (name, title, employer)."""
    parts = [p.strip() for p in re.sub(r"\s*[|·]\s*LinkedIn.*$", "", t or "", flags=re.I).split(" - ")]
    if len(parts) >= 3: return parts[0], parts[1], parts[-1]
    if len(parts) == 2:
        m = re.match(r"(?i)^(.{2,60}?)\s+(?:@|at)\s+(.+)$", parts[1])          # 'Jane Doe - Founder @ Acme'
        return (parts[0], m.group(1).strip(), m.group(2).strip()) if m else (parts[0], "", parts[1])
    return (parts[0] if parts else ""), "", ""


def _mk(company, **kw):
    return {"domain": company["domain"], "company_id": company["Company_ID"], "company_name": company["Company_Name"], "site_named": False, **kw}


def tavily_profile(person, company, step_cap):
    res = search.tavily_search(f'"{person["name"]}" {company["Company_Name"]} linkedin', ["linkedin.com"], step_cap=step_cap)
    for r in res:
        if C.li_key(r.get("url", "")) and slug_matches(C.li_key(r["url"]), person["name"]):
            n, t, e = parse_profile_title(r.get("title", ""))
            return {"li_url": r["url"], "li_source": "tavily", "profile_title": t, "profile_employer": e, "profile_line": r.get("title", ""), "profile_snippet": (r.get("content") or "")[:300]}
    return {}


def google_people(rows, companies, cap):
    qs, qmap = [], {}
    for c in companies:
        named = [p for p in rows if p["domain"] == c["domain"] and not p.get("li_url") and p.get("name")]
        for p in named[:2]: q = f'"{p["name"]}" {c["Company_Name"]} site:linkedin.com/in'; qs.append(q); qmap[q] = (c, p)
        if not [p for p in rows if p["domain"] == c["domain"]]:
            q = f'"{c["Company_Name"]}" (founder OR CEO OR CTO OR "head of") site:linkedin.com/in'; qs.append(q); qmap[q] = (c, None)
    if not qs: return []
    print(f"google: {len(qs)} queries, max ${search.google_cost(len(qs))}")
    status, items, run = search.google_search(qs, cap); out = []
    for it in items:
        c, p = qmap.get(it["query"], (None, None))
        if not c or not C.li_key(it["url"]): continue
        n, t, e = parse_profile_title(it["title"])
        if p and not slug_matches(C.li_key(it["url"]), p["name"]): continue
        if not p and not (set(C.tokens(C.norm_company(e))) & set(C.tokens(C.norm_company(c["Company_Name"])))): continue     # employer must resemble this company
        out.append(_mk(c, name=(p or {}).get("name") or n, title=(p or {}).get("title") or t, source="google", li_url=it["url"], li_source="google", profile_title=t,
                       profile_employer=e, profile_line=it["title"], profile_snippet=(it["text"] or "")[:300], pid_hint=(p or {}).get("pid", "")))
    return out


def leads_people(companies, cap):
    titles = sorted({d for v in C.cfg()["tiers"].values() for d in v["designations"]})
    max_result = min(len(companies) * 3, int(cap / C.cfg()["owners"]["leads_usd_per_lead"]))
    print(f"leads: {len(companies)} domains, up to {max_result} leads, max ${search.leads_cost(max_result)}")
    status, items, run = search.leads_find([c["domain"] for c in companies], titles, max_result, cap)
    by = {c["domain"]: c for c in companies}; out = []
    for it in items:
        L = search.norm_lead(it); dom = L["domain"] or C.domain_key(L["email"].split("@")[-1])
        c = by.get(dom)
        if not c or not L["name"]: continue
        out.append(_mk(c, name=L["name"], title=L["title"], source="leads", li_url=L["li_url"] if C.li_key(L["li_url"]) else "", li_source="leads" if C.li_key(L["li_url"]) else "",
                       email=L["email"], email_basis="lead_data" if L["email"] else "", email_provider_status=L["email_status"], location=", ".join(x for x in (L["city"], L["country"]) if x)))
    return out


def eligible(round_name, domains=None):
    contacts = {c["domain"] for c in C.read_jsonl(C.WORK / "contacts.jsonl")}
    return [c for c in C.read_jsonl(C.WORK / "companies.jsonl") if c["domain"] not in contacts and (not domains or c["domain"] in domains)]


def run(round_name, stage, cap=None, credits=None, dry_run=False, domains=None, limit=None):
    rd = C.round_dir(round_name); f = rd / "people.jsonl"
    comps = eligible(round_name, domains)[:limit]; rows = C.read_jsonl(f)
    pid = lambda r: C.get_id("person", f"{r['domain']}|{C.person_key(r['name'])}", "P")
    print(f"owners[{stage}]: {len(comps)} companies without a decision-maker yet; {len(rows)} people on file this round")
    new = []
    if stage == "site":
        done = {r["domain"] for r in rows if r["source"] == "site"}
        for c in comps:
            if c["domain"] not in done: new += site_people(c)
    elif stage == "tavily":
        todo = [(r, next(c for c in comps if c["domain"] == r["domain"])) for r in rows if not r.get("li_url") and not r.get("tavily_tried") and any(c["domain"] == r["domain"] for c in comps)]
        print(f"  {len(todo)} named people without a profile: {len(todo)} credits")
        if dry_run: return
        if not credits: raise SystemExit("paid step: pass --credits <n>")
        C.reset_step_counter()
        for r, c in todo:
            try: r.update(tavily_profile(r, c, credits))
            except C.BudgetError as e: print(e); break
            r["tavily_tried"] = True
    elif stage in ("google", "leads"):
        if dry_run:
            print(f"  would query up to {len(comps)} companies; max cost ${search.google_cost(len(comps) * 2) if stage == 'google' else search.leads_cost(len(comps) * 3)}"); return
        if not cap: raise SystemExit("paid step: pass --cap <usd>")
        if stage == "google": new = google_people(rows, comps, cap)
        else: new = leads_people(comps, cap)
    else: raise SystemExit("stage must be site|tavily|google|leads")
    byk = {(r["domain"], C.person_key(r["name"])): r for r in rows}
    for n in new:
        k = (n["domain"], C.person_key(n["name"]))
        if k in byk: byk[k].update({a: b for a, b in n.items() if b and not byk[k].get(a)})        # enrich, never overwrite
        else: byk[k] = n
    for r in byk.values(): r["pid"] = r.get("pid") or pid(r)
    C.write_jsonl(f, list(byk.values()))
    print(f"  people now on file: {len(byk)} ({sum(1 for r in byk.values() if r.get('li_url'))} with a LinkedIn URL, {sum(1 for r in byk.values() if r.get('email'))} with an e-mail)")
