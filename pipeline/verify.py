"""Re-check each person's public profile line (current employer, title, location) and print the SOP 02 review list.
People whose profile link is published on the company's own site are not re-searched. Claude reads the list and writes the SOP 02 judgments."""
import re
import common as C
import gates, owners, search, web


def profile_ok_for(person, company):
    """The profile line names this company (token overlap on the normalised name), or the link sits on the company's own site."""
    if person.get("li_source") == "site_link": return True
    emp = set(C.tokens(C.norm_company(person.get("profile_employer", "")))) | set(C.tokens(C.norm_company(person.get("profile_line", ""))))
    cn = C.norm_company(company["Company_Name"])
    if emp & set(C.tokens(cn)): return True
    # the saved profile text itself: a CURRENT ("to present") position, or the headline, naming this company
    cur = present_employers(person.get("li_url", ""))
    flat = lambda x: re.sub(r"[^a-z0-9]", "", C.strip_accents(x).casefold())
    return any(flat(cn) and (flat(cn) in flat(x) or set(C.tokens(C.norm_company(x))) & set(C.tokens(cn))) for x in cur)


def profile_text(li_url):
    """Saved text of a profile, whatever scheme/host variant it was registered under."""
    base = re.sub(r"^https?://(www\.|ca\.)?", "", li_url or "")
    return next((t for t in (web.source_text(f"{pre}{base}") for pre in ("https://www.", "https://", "http://www.", "http://", "https://ca.")) if t), "")


def present_employers(li_url):
    """Employers named as current in the saved text of a profile ('... at X (Jan 2020 to present)', 'Headline: ... at X' / '... • X')."""
    text = profile_text(li_url)
    out = [m.group(1) for m in re.finditer(r"\bat ([^()\n]{2,60}?) \([^)]*to present\)", text)]
    h = re.search(r"Headline:\s*([^\n]+)", text)
    if h: out += [x for x in re.split(r"\s+at\s+|\s*[•|@]\s*", h.group(1))[1:]]
    return out


def run(round_name, credits=None, dry_run=False):
    rd = C.round_dir(round_name); rows = C.read_jsonl(rd / "people.jsonl")
    comps = {c["domain"]: c for c in C.read_jsonl(C.WORK / "companies.jsonl")}
    todo = [r for r in rows if r.get("li_url") and r.get("li_source") != "site_link" and not r.get("profile_line") and not r.get("verify_tried") and r["domain"] in comps]
    print(f"verify: {len(todo)} profiles need a snippet check ({len(todo)} Tavily credits); {len(rows)} people total")
    if dry_run: return
    if todo and not credits: raise SystemExit("paid step: pass --credits <n>")
    C.reset_step_counter()
    for r in todo:
        try: res = search.tavily_search(f'"{r["name"]}" {r["company_name"]}', ["linkedin.com"], step_cap=credits)
        except C.BudgetError as e: print(e); break
        r["verify_tried"] = True
        for x in res:
            if C.li_key(x.get("url", "")) == C.li_key(r["li_url"]):
                n, t, e = owners.parse_profile_title(x.get("title", ""))
                r.update({"profile_title": t, "profile_employer": e, "profile_line": x.get("title", ""), "profile_snippet": (x.get("content") or "")[:300]})
                if not r.get("title") and t: r["title"] = t                    # title read from the saved profile result when the site gave none
                break
    C.write_jsonl(rd / "people.jsonl", rows)
    write_review(round_name)


def write_review(round_name):
    rd = C.round_dir(round_name); rows = C.read_jsonl(rd / "people.jsonl")
    comps = {c["domain"]: c for c in C.read_jsonl(C.WORK / "companies.jsonl")}
    lines = ["# pid | company_id domain (priority / primary opportunity) | name | title on site -> classify | profile line | employer ok? | location | source | linkedin | email (basis, provider status) | context"]
    for r in rows:
        c = comps.get(r["domain"])
        if not c or r.get("sop02_done"): continue
        kind, tiers = gates.classify_title(r.get("title", ""))
        lines.append(" | ".join([r["pid"], f"{c['Company_ID']} {c['domain']} ({c['Priority_Category']} / {c['Primary_Commercial_Opportunity']})", r["name"],
                                 f"{r.get('title') or '?'} -> {kind}{tiers}", r.get("profile_line") or "no profile line", "employer matches" if profile_ok_for(r, c) else "EMPLOYER NOT CONFIRMED",
                                 r.get("location") or r.get("profile_snippet", "")[:80], r.get("source", ""), r.get("li_url") or "NO LINKEDIN", f"{r.get('email') or 'none'} ({r.get('email_basis', '')}, {r.get('email_provider_status', '')})",
                                 (r.get("ctx") or "")[:160]]))
    C.atomic_write(rd / "review_sop02.txt", "\n".join(lines) + "\n")
    print(f"review list: {len(lines) - 1} people -> {rd / 'review_sop02.txt'}")
