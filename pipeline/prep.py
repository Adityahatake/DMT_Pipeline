"""Review helper: turns each scanned site into ONE compact line of exact, saved quotes (address, concrete workflow sentence, site-named leader),
so the judge (Claude) reads a few lines per company instead of whole dossiers. Nothing here is a judgment: it only copies text that exists in saved pages.
`draft` then builds the judgment JSON files for the companies/people the judge picked (the judge supplies priority, opportunity and the pick)."""
import json
import re
import common as C
import gates
import owners
import web

SKIP_TITLE = re.compile(r"(?i)\b(best|top\s*\d+|top\s+\w+\s+(companies|firms|agencies)|directory|directories|reviews?|ranked|list of|shortlist|alternatives|vs\.?|wellfound|clutch|sortlist|freelanc|jobs?|careers?)\b")
SKIP_DOM = re.compile(r"(?i)(clutch|sortlist|builtin|wellfound|freelancer|goodfirms|upwork|linkedin|indeed|glassdoor|facebook|medium\.com|crunchbase|g2\.com|alignable|designrush|themanifest|topdevelopers|reddit|youtube|wikipedia|\.edu|uwaterloo|mcmaster|utoronto|\.gc\.ca|canada\.ca|eventbrite|zoominfo|rocketreach)")
NAME = r"([A-Z][A-Za-zÀ-ÿ'’\-]+(?:\s+(?:de|van|von|di|le|la|du|da)?\s?[A-Za-zÀ-ÿ'’\-]{2,}){1,2})"
TITLE = r"(Co-?[Ff]ounder(?:\s*(?:&|and)\s*(?:CEO|President|CTO|COO))?|Founder(?:\s*(?:&|and)\s*(?:CEO|President|CTO|COO|Principal Architect|Lead Developer))?|Chief Executive Officer|CEO(?:\s*(?:&|and)\s*(?:Co-?[Ff]ounder|Founder))?|Chief Technology Officer|CTO|Chief Operating Officer|COO|Chief AI Officer)"
VERB = re.compile(r"(?i)\b(we|our|i)\b.{0,80}\b(build|built|develop|deliver|design|deploy|implement|integrat|automate|engineer|ship|run)\w*")
ACT = re.compile(r"(?i)\b(ai|agent|agents|automation|automate|llm|machine learning|workflow|workflows|rag|copilot|chatbot)\b")
BAD_NAME = re.compile(r"(?i)\b(read|learn|more|about|contact|team|our|the|and|meet|view|book|get|your|client|clients|story|news|blog|case|study|services|home|us|company|testimonial)\b")


def _pages(r):
    for p in r["pages"]:
        try: yield p["url"], web.get_page(p["url"])["text"]
        except Exception: continue


def known():
    s = {c["domain"] for c in C.read_jsonl(C.WORK / "companies.jsonl")}
    for f in (C.WORK / "rounds").glob("*/sop01_judged.jsonl"): s |= {j.get("domain") for j in C.read_jsonl(f)}
    return s


def address(texts):
    """Postal-code address first; else a ', ON'-style province-abbreviation address (a street number must be in the quote). Always exact saved text."""
    rx = re.compile(C.cfg()["geo"]["postal_regex"])
    for u, t in texts:
        for m in rx.finditer(t):
            a = t[max(0, m.start() - 60):m.end()]; a = a[a.find(" ") + 1:] if a[:1].isalnum() and not a[:1].isdigit() else a
            a = re.sub(r"\s+", " ", a).strip()
            if re.search(r"\d", a[:20]) or "," in a: return {"url": u, "quote": a}
    for u, t in texts:
        for kind, q in gates.find_canada_signals(t):
            if kind == "province_abbr":
                q = re.sub(r"\s+", " ", q).strip()
                if re.search(r"\d{2,}", q): return {"url": u, "quote": q}
    return None


def workflow(texts, strict=True):
    """A concrete 'we build/deliver ...' sentence with an AI/automation word. strict=False also takes a service sentence with workflow-substance words."""
    wt = re.compile(C.cfg()["scan"]["evidence"]["workflow_terms"]) if not strict else None
    for u, t in texts:
        for s_ in re.split(r"(?<=[.!?])\s+", t):
            s_ = s_.strip()
            if not (70 <= len(s_) <= 230) or re.search(r"(?i)clients? say|testimonial|[“”\"]", s_) or not ACT.search(s_): continue
            if VERB.search(s_) or (wt is not None and wt.search(s_) and re.search(r"(?i)\b(we|our|help|provide|offer|specializ|deliver|solutions?)\w*", s_)): return {"url": u, "quote": s_}
    return None


JUNK_LEAD = re.compile(r"^(?i:image|legal|linkedin|bio|meet|our|team|photo|about|contact|email|phone|mr|mrs|ms|dr)\s+")


def clean_name(nm):
    nm = re.sub(r"\s+", " ", nm).strip()
    for _ in range(3):
        n2 = JUNK_LEAD.sub("", nm) if not re.match(r"^dr\.?\s", nm, re.I) else nm
        if len(n2.split()[0]) == 2 and n2.split()[0].isupper(): n2 = n2.split(" ", 1)[1] if len(n2.split()) > 2 else n2
        if n2 == nm: break
        nm = n2
    t = nm.split()
    if len(t) == 3 and t[0].lower() == t[2].lower(): nm = " ".join(t[:2])        # 'Cooper Simson Cooper'
    if len(t) == 3 and t[0].lower() == t[1].lower(): nm = " ".join(t[1:])
    return nm


def leaders(texts, company):  # company = domain
    out, seen = [], set()
    for u, t in texts:
        for m in re.finditer(NAME + r"[,\s·|–-]{1,4}" + TITLE + r"(?![A-Za-z])", t):
            nm = clean_name(m.group(1))
            if BAD_NAME.search(nm) or len(nm.split()) < 2 or nm.lower() in seen: continue
            q = re.sub(r"\s+", " ", t[m.start():m.end() + 40]).strip(); q = q[:q.rfind(" ")] if len(q) > len(m.group(0)) + 8 else q
            title = re.sub(r"\s+", " ", m.group(2)).strip()
            if gates.classify_title(title)[0] != "tier": continue
            tail = t[m.end():m.end() + 45]; stem = re.sub(r"[^a-z0-9]", "", company.split(".")[0].lower())
            tm = re.match(r"\s*[,|–-]\s*([A-Za-z][\w&'’. ]{2,30})", tail)
            if tm and stem[:5] not in re.sub(r"[^a-z0-9]", "", tm.group(1).lower()): continue          # 'CEO, Other Inc.' = a client testimonial
            seen.add(nm.lower()); out.append({"name": nm, "title": title, "url": u, "quote": q, "ctx": re.sub(r"\s+", " ", t[max(0, m.start() - 70):m.end() + 70])})
        for m in re.finditer(NAME + r",?\s+(?:is|was|has been)\s+(?:the\s+|our\s+|a\s+)?(?:co-?)?(?:founder|owner|ceo|president)\b", t):          # 'Jane Doe is the founder'
            nm = clean_name(m.group(1))
            if BAD_NAME.search(nm) or len(nm.split()) < 2 or nm.lower() in seen: continue
            seen.add(nm.lower()); out.append({"name": nm, "title": "Founder" if "found" in m.group(0).lower() else "President" if "president" in m.group(0).lower() else "Chief Executive Officer", "url": u, "quote": re.sub(r"\s+", " ", m.group(0)).strip(), "ctx": re.sub(r"\s+", " ", t[max(0, m.start() - 70):m.end() + 70])})
        for m in re.finditer(r"\b(?:Founder|Co-?[Ff]ounder|CEO|President)(?:\s+and\s+CEO)?,?\s+" + NAME + r"(?=[\s.,]|$)", t):                   # 'Founder Jane Doe'
            nm = clean_name(m.group(1))
            if BAD_NAME.search(nm) or len(nm.split()) < 2 or nm.lower() in seen: continue
            seen.add(nm.lower()); out.append({"name": nm, "title": "Founder", "url": u, "quote": re.sub(r"\s+", " ", m.group(0)).strip(), "ctx": re.sub(r"\s+", " ", t[max(0, m.start() - 70):m.end() + 70])})
        for m in re.finditer(r"(?i)\b(?:founded|run|led|owned|started)\s+by\s+" + NAME, t):
            nm = clean_name(m.group(1))
            if BAD_NAME.search(nm) or len(nm.split()) < 2 or nm.lower() in seen: continue
            seen.add(nm.lower()); out.append({"name": nm, "title": "Founder", "url": u, "quote": re.sub(r"\s+", " ", m.group(0)).strip(), "ctx": re.sub(r"\s+", " ", t[max(0, m.start() - 70):m.end() + 70])})
    return out[:3]


def run(round_name, limit=140):
    rd = C.round_dir(round_name); kn = known(); rows = []
    for r in C.read_jsonl(rd / "scan.jsonl"):
        if r.get("auto_code") or r["canada"]["strength"] != "strong" or r["domain"] in kn or SKIP_DOM.search(r["domain"]) or SKIP_TITLE.search(r.get("title") or ""): continue
        tx = list(_pages(r)); a, w, L = address(tx), workflow(tx), leaders(tx, r["domain"]); strict = bool(w)
        if a and not w: w = workflow(tx, strict=False)
        if a and w: rows.append({"domain": r["domain"], "title": (r.get("title") or "")[:70], "addr": a, "wf": w, "people": L, "score": (3 if strict else 0) + 2 * min(len(L), 2) + min(r.get("ai_words", 0), 20) / 5, "strict": strict})
    rows.sort(key=lambda x: -x["score"]); rows = rows[:limit]                         # best first; the judge reads the top of the list
    C.write_jsonl(rd / "prep.jsonl", rows)
    out = [f"# {len(rows)} companies, best first ({sum(1 for x in rows if x['people'])} with a site-named leader)"]
    for i, x in enumerate(rows):
        out.append(f"[{i}] {x['domain']} | {x['title']}{'' if x['strict'] else ' (service sentence)'}\n  ADDR: {x['addr']['quote']}\n  WF: {x['wf']['quote'][:200]}")
        for k, p in enumerate(x["people"]): out.append(f"  P{k}: {p['name']} / {p['title']} <- \"...{p['ctx']}...\"")
    (rd / "prep.txt").write_text("\n".join(out), encoding="utf-8")
    print(f"prep: {len(rows)} companies -> {rd / 'prep.txt'}")


def brand(x):
    stem = re.sub(r"[^a-z0-9]", "", x["domain"].split(".")[0].lower())
    for seg in re.split(r"\s+[|\-–—]\s+|:\s", x["title"]):
        if stem[:5] and stem[:5] in re.sub(r"[^a-z0-9]", "", seg.lower()) and len(seg) < 40: return seg.strip()
    return x["domain"].split(".")[0].capitalize()


def draft(round_name, decisions):
    """decisions: list of 'index,priority,opp,person_index,city,province'; opp I=Implementation T=Technology D=Distribution."""
    rd = C.round_dir(round_name); prep = C.read_jsonl(rd / "prep.jsonl"); opp = {"I": "AI Implementation Partnership", "T": "Technology Integration Partnership", "D": "Distribution / Channel Partnership"}
    j01, people = [], C.read_jsonl(rd / "people.jsonl"); comps = {c["domain"]: c for c in C.read_jsonl(C.WORK / "companies.jsonl")}
    picks = []
    for d in decisions:
        i, pr, o, k, city, prov = [x.strip() for x in d.split(",")]; x = prep[int(i)]; p = x["people"][int(k)] if k != "-" else None
        j01.append({"domain": x["domain"], "decision": "PASS_TO_SOP02", "company_name": brand(x), "canonical_url": "https://" + x["domain"], "city": city, "province": prov,
                    "size_note": "Headcount not verified on scanned pages [no figure verified].", "priority": pr, "workflow_summary": x["wf"]["quote"], "primary_opportunity": opp[o], "open_questions": [], "contradictions": [],
                    "claims": [{"id": "c1", "tag": "VERIFIED", "kind": "canada", "text": f"Canadian office: {city}, {prov}", "url": x["addr"]["url"], "quote": x["addr"]["quote"]},
                               {"id": "c2", "tag": "VERIFIED", "kind": "workflow", "text": "Concrete delivery capability stated on its own site", "url": x["wf"]["url"], "quote": x["wf"]["quote"]},
                               {"id": "c3", "tag": "REASONABLE INFERENCE", "kind": "opportunity", "text": "Client-facing AI/automation delivery needs governed execution, review loops and independent QC, so this partnership type is plausible.", "basis": ["c1", "c2"]}],
                    "gate_basis": {"canada": ["c1"], "workflow": ["c2"], "opportunity": ["c2", "c3"]}})
        if p: picks.append((x, p))
    (rd / "j01.json").write_text(json.dumps(j01, ensure_ascii=False, indent=1), encoding="utf-8")
    (rd / "picks.json").write_text(json.dumps([{"domain": x["domain"], "person": p, "wf": x["wf"]} for x, p in picks], ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"drafted {len(j01)} company judgments -> {rd / 'j01.json'}")


def add_people(round_name):
    """After sop01: add the picked, site-named leaders for companies that passed. Titles/names are exactly as on the site."""
    rd = C.round_dir(round_name); picks = json.loads((rd / "picks.json").read_text(encoding="utf-8")); comps = {c["domain"]: c for c in C.read_jsonl(C.WORK / "companies.jsonl")}
    rows = C.read_jsonl(rd / "people.jsonl"); have = {(r["domain"], r["name"]) for r in rows}; n = 0
    for pk in picks:
        c = comps.get(pk["domain"]); p = pk["person"]
        if not c or (pk["domain"], p["name"]) in have: continue
        rows.append(owners._mk(c, name=p["name"], title=p["title"], source="site", site_named=True, source_url=p["url"], pid=C.get_id("person", f"{pk['domain']}|{C.person_key(p['name'])}", "P"))); n += 1
    C.write_jsonl(rd / "people.jsonl", rows); print(f"added {n} site-named people")


def _all_json(name, key=None):
    """Merge a per-round JSON file across every round (a company judged in r3 can get its person in r9). Later rounds win."""
    out = {} if key else {}
    for rd in sorted((C.WORK / "rounds").glob("*"), key=lambda p: (len(p.name), p.name)):
        f = rd / name
        if not f.exists(): continue
        try: d = json.loads(f.read_text(encoding="utf-8"))
        except ValueError: continue
        if key:
            for x in d: out[x[key]] = x
        else:
            for k, v in d.items():
                if k not in out or len(v) >= len(out[k]): out[k] = v
    return out


def merge_people(round_name):
    """Copy every person on file in any round into this round's people.jsonl (one record per person id, the one with a LinkedIn URL wins)."""
    rd = C.round_dir(round_name); by = {}
    for f in sorted((C.WORK / "rounds").glob("*/people.jsonl")):
        for r in C.read_jsonl(f):
            if r["pid"] not in by or (r.get("li_url") and not by[r["pid"]].get("li_url")): by[r["pid"]] = r
    C.write_jsonl(rd / "people.jsonl", list(by.values())); print(f"merge: {len(by)} people from all rounds -> {rd / 'people.jsonl'}")


def draft_j02(round_name):
    rd = C.round_dir(round_name); comps = {c["domain"]: c for c in C.read_jsonl(C.WORK / "companies.jsonl")}; out = []
    j01 = _all_json("j01.json", "domain"); corro = _all_json("corro.json")
    picks = _all_json("picks.json", "domain")
    for r in best_people(round_name):
        c = comps.get(r["domain"]); jc = j01.get(r["domain"])
        if not c or not jc: continue
        wf = next(x for x in jc["claims"] if x["id"] == "c2"); kind, tiers = gates.classify_title(r["title"]); emp = []
        pk = picks.get(r["domain"])
        if r["source"] == "site" and r.get("source_url") and pk and pk["person"]["name"] == r["name"]:
            emp = [{"id": "e1", "tag": "VERIFIED", "kind": "employment", "text": "Company site names the person in this role", "url": pk["person"]["url"], "quote": pk["person"]["quote"]}]
        else:
            cs = corro.get(r["pid"], [])
            if len(cs) < 2: print(f"  skip {r['name']} @ {r['domain']}: only {len(cs)} corroborating source(s)"); continue
            emp = [{"id": f"e{i + 1}", "tag": "VERIFIED", "kind": "employment", "text": "Saved source naming the person in this role at the company", "url": x["url"], "quote": x["quote"]} for i, x in enumerate(cs[:2])]
        out.append({"person_id": r["pid"], "decision": "PASS_TO_SOP03", "tier": tiers[0], "owned_workflow": f"{c['Company_Name']}: {wf['quote'][:140]}", "alignment": f"{c['Priority_Category']} / {c['Primary_Commercial_Opportunity']}",
                    "dtm_mechanism": "Governed execution, review loops and independent QC around the firm's client AI/automation delivery", "authority": f"{r['title']} per saved sources",
                    "claims": emp + [{"id": "s1", "tag": "VERIFIED", "kind": "scope", "text": "Concrete delivery capability on the company site", "url": wf["url"], "quote": wf["quote"]},
                               {"id": "s2", "tag": "REASONABLE INFERENCE", "kind": "scope", "text": f"As {r['title']} this person owns the delivery method that governed execution would sit behind.", "basis": [emp[0]["id"], "s1"]}],
                    "gate_basis": {"employment": [e["id"] for e in emp], "scope": ["s1", "s2"], "activity": []}, "linkedin_activity": "UNVERIFIED_ACTIVITY", "activity_note": "", "email_use": bool(r.get("email")),
                    "dual_track": False, "dual_track_reason": "", "open_questions": [], "correction_done": False})
    (rd / "j02.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8"); print(f"drafted {len(out)} person judgments -> {rd / 'j02.json'}")


TITLE_RX = re.compile(r"(?i)\b(founder|co-?founder|ceo|chief executive|cto|chief technology|coo|chief operating|chief ai|president|owner)\b")
RANK = ["chief executive", "ceo", "founder", "co-founder", "cofounder", "president", "owner", "chief technology", "cto", "chief operating", "coo", "chief ai"]


def _rank(title):
    t = title.lower()
    return next((i for i, k in enumerate(RANK) if k in t), 99)


def best_people(round_name):
    """One person per eligible company: a site-named pick first, else the best-ranked Canadian lead-finder person with a listed tier title."""
    rd = C.round_dir(round_name); rows = C.read_jsonl(rd / "people.jsonl"); comps = {c["domain"]: c for c in C.read_jsonl(C.WORK / "companies.jsonl")}
    contacts = {c["domain"] for c in C.read_jsonl(C.WORK / "contacts.jsonl")}; by = {}
    for r in rows:
        if r["domain"] in contacts or r["domain"] not in comps: continue
        if gates.classify_title(r.get("title", ""))[0] != "tier": continue
        if r["source"] == "leads" and "canada" not in (r.get("location") or "").lower(): continue
        key = (0 if r["source"] == "site" and r.get("site_named") and r.get("source_url") and r.get("li_url") else 1, 0 if r.get("li_url") else 1, _rank(r["title"]))
        if r["domain"] not in by or key < by[r["domain"]][0]: by[r["domain"]] = (key, r)
    return [v[1] for v in by.values()]


def corroborate(round_name, credits):
    """For picked people without a company-site quote: ONE Tavily search each, then copy exact windows (name + company + title word) from saved results."""
    import search
    rd = C.round_dir(round_name); f = rd / "corro.json"
    out = _all_json("corro.json")                                  # never pay twice for a person already searched in any round
    C.reset_step_counter(); comps = {c["domain"]: c for c in C.read_jsonl(C.WORK / "companies.jsonl")}
    todo = [r for r in best_people(round_name) if not (r["source"] == "site" and r.get("source_url")) and r["pid"] not in out and r["pid"] not in {c["pid"] for c in C.read_jsonl(C.WORK / "contacts.jsonl") if "pid" in c} and r["domain"] not in {c["domain"] for c in C.read_jsonl(C.WORK / "contacts.jsonl") if "domain" in c}]
    from concurrent.futures import ThreadPoolExecutor

    def srch(r):
        c = comps[r["domain"]]
        try: return r, search.tavily_search(f'"{r["name"]}" {c["Company_Name"]} {r["title"].split("&")[0].strip()}', step_cap=credits), None
        except Exception as e: return r, None, e
    with ThreadPoolExecutor(8) as ex: found = list(ex.map(srch, todo))                    # 8 searches at a time (credit ledger is locked)
    for r, res, err in found:
        if err is not None: print(" ", r["name"], err); continue
        c = comps[r["domain"]]; nm = C.tokens(r["name"]); ctok = (C.tokens(C.norm_company(c["Company_Name"])) or [r["domain"].split(".")[0]])[0]
        cl = []
        for x in res:
            t = web.source_text(x.get("url", "")) or ""
            for m in re.finditer(re.escape(r["name"].split()[-1]), t):
                w = re.sub(r"\s+", " ", t[max(0, m.start() - len(r["name"].split()[0]) - 2):m.start() + 150]).strip()
                low = C.qnorm(w)
                if nm[0] in low and ctok in low.replace(" ", "") + low and TITLE_RX.search(w) and not any(c2["url"] == x["url"] for c2 in cl):
                    cl.append({"url": x["url"], "quote": w}); break
        out[r["pid"]] = cl; print(f"  {r['pid']} {r['name']} @ {r['domain']}: {len(cl)} corroborating source(s)")
    f.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")


def find_people(round_name, credits):
    """For passed companies still without a usable leader: ONE LinkedIn-restricted Tavily search each. A result becomes a person only if its saved text shows
    a listed-tier 'Current role' AND a current ('to present') position or headline naming this company. Nothing is guessed."""
    import search, verify
    rd = C.round_dir(round_name); f = rd / "people.jsonl"; rows = C.read_jsonl(f); comps = C.read_jsonl(C.WORK / "companies.jsonl")
    contacts = {c["domain"] for c in C.read_jsonl(C.WORK / "contacts.jsonl")}; have = {p["domain"] for p in best_people(round_name)}
    tried = json.loads((rd / "fp_tried.json").read_text(encoding="utf-8")) if (rd / "fp_tried.json").exists() else []
    j01 = {j["domain"] for j in json.loads((rd / "j01.json").read_text(encoding="utf-8"))} if (rd / "j01.json").exists() else set()
    todo = [c for c in comps if c["domain"] in j01 and c["domain"] not in contacts and c["domain"] not in have and c["domain"] not in tried]
    print(f"find_people: {len(todo)} companies without a leader ({len(todo)} credits)"); C.reset_step_counter(); n = 0
    for c in todo:
        try: res = search.tavily_search(f'Founder and CEO at {c["Company_Name"]} {c.get("City", "")} {c.get("Province", "")}', ["linkedin.com"], step_cap=credits)
        except C.BudgetError as e: print(e); break
        tried.append(c["domain"])
        for x in res:
            u = x.get("url", ""); t = web.source_text(u) or ""
            nm = re.search(r"^#\s*([^\n#]{3,60})", t, re.M); role = re.search(r"Current role:\s*([^\n]+)", t); loc = re.search(r"Location:\s*([^\n]+)", t)
            if not (C.is_personal_li(u) and nm and role): continue
            if gates.classify_title(role.group(1))[0] != "tier": continue
            cur = verify.present_employers(u) or []; flat = lambda s_: re.sub(r"[^a-z0-9]", "", C.strip_accents(s_).casefold())
            stem = flat(C.norm_company(c["Company_Name"])) or flat(c["domain"].split(".")[0])
            if not any(stem and stem[:6] in flat(e) for e in cur + re.findall(r"Headline:\s*([^\n]+)", t)): continue
            if loc and "canada" not in loc.group(1).lower(): continue
            name = nm.group(1).strip()
            if any(r["domain"] == c["domain"] and C.same_person(r["name"], name) for r in rows): continue
            rows.append(owners._mk(c, name=name, title=role.group(1).strip(), source="tavily", li_url=u, li_source="tavily", email="", email_basis="", email_provider_status="",
                                   location=loc.group(1).strip() if loc else "", pid=C.get_id("person", f"{c['domain']}|{C.person_key(name)}", "P"), profile_line=f"{name} - {role.group(1).strip()}", verify_tried=True)); n += 1
            print(f"  {c['domain']}: {name} / {role.group(1).strip()}"); break
    C.write_jsonl(f, rows); (rd / "fp_tried.json").write_text(json.dumps(tried), encoding="utf-8"); print(f"find_people: +{n} people")


SNAME = r"\b([A-Z][a-zà-ÿ'’\-]{1,14}(?:\s[A-Z][a-zà-ÿ'’\-]{1,14}){1,2})"
STOPN = re.compile(r"(?i)\b(add|phone|number|employees|email|ceo|founder|president|owner|company|media|software|partners|group|inc|ltd|llc|analytic|digital|tech|systems|solutions|consulting|services|web|linkedin|profile|contact|info|is|was|the|of)\b")


def find_names(round_name, credits):
    """Different method: an unrestricted web search per company for who leads it. A person is added only when saved text puts a listed-tier title and the
    company name within one sentence of a personal name (never from a testimonial pattern 'Title, OtherCo'). LinkedIn is attached later by `owners --stage tavily`."""
    import search
    from concurrent.futures import ThreadPoolExecutor
    rd = C.round_dir(round_name); f = rd / "people.jsonl"; rows = C.read_jsonl(f); comps = C.read_jsonl(C.WORK / "companies.jsonl")
    contacts = {c["domain"] for c in C.read_jsonl(C.WORK / "contacts.jsonl")}; have = {p["domain"] for p in best_people(round_name)}
    tried = json.loads((rd / "fn_tried.json").read_text(encoding="utf-8")) if (rd / "fn_tried.json").exists() else []
    j01 = {j["domain"] for j in json.loads((rd / "j01.json").read_text(encoding="utf-8"))} if (rd / "j01.json").exists() else set()
    todo = [c for c in comps if c["domain"] in j01 and c["domain"] not in contacts and c["domain"] not in have and c["domain"] not in tried]
    print(f"find_names: {len(todo)} companies ({len(todo)} credits)"); C.reset_step_counter()

    def one(c):
        try: return c, search.tavily_search(f'"{c["Company_Name"]}" founder OR CEO OR president {c.get("City", "")}', step_cap=credits), None
        except Exception as e: return c, None, e
    with ThreadPoolExecutor(8) as ex: out = list(ex.map(one, todo))
    n = 0; flat = lambda s_: re.sub(r"[^a-z0-9]", "", C.strip_accents(s_).casefold())
    for c, res, err in out:
        if err is not None: print(" ", c["domain"], err); continue
        tried.append(c["domain"]); stem = flat(C.norm_company(c["Company_Name"])) or flat(c["domain"].split(".")[0]); found = None
        for x in res:
            u = x.get("url", ""); t = re.sub(r"\s+", " ", web.source_text(u) or "")
            if C.is_personal_li(u) or not stem: continue
            for m in re.finditer(SNAME + r"[,\s]+(?:[-–—|:]\s*)?(?:the\s+)?(Co-?[Ff]ounder(?: (?:and|&) CEO)?|Founder(?: (?:and|&) (?:CEO|President))?|CEO|Chief Executive Officer|President|Owner|CTO)\b(?! of (?!" + re.escape(c["Company_Name"].split()[0]) + r"))", t):
                nm = m.group(1).strip(); w = t[max(0, m.start() - 120):m.end() + 120]
                if BAD_NAME.search(nm) or STOPN.search(nm) or len(nm.split()) < 2 or stem[:6] not in flat(w) or any(flat(tk) in stem or stem in flat(tk) for tk in nm.split()): continue
                found = (nm, m.group(2), u, re.sub(r"\s+", " ", t[m.start():m.end() + 40]).strip()); break
            if found: break
        if not found: continue
        nm, title, u, q = found
        if any(r["domain"] == c["domain"] and C.same_person(r["name"], nm) for r in rows): continue
        rows.append(owners._mk(c, name=nm, title=title, source="web", li_url="", li_source="", email="", email_basis="", email_provider_status="", location="",
                               pid=C.get_id("person", f"{c['domain']}|{C.person_key(nm)}", "P"), profile_line=q, verify_tried=False, web_url=u)); n += 1
        print(f"  {c['domain']}: {nm} / {title}  <- {u[:60]}")
    C.write_jsonl(f, rows); (rd / "fn_tried.json").write_text(json.dumps(tried), encoding="utf-8"); print(f"find_names: +{n} people")
