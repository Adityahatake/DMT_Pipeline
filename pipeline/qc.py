"""SOP 03: independent validation. Nothing is approved because SOP 01/02 told a persuasive story: this step RE-READS primary sources
(fresh fetches, a fresh search only inside the single bounded correction cycle), assigns the five dimensions, applies the channel matrix,
and writes APPROVED_FINAL / REJECT_FINAL (code) / ESCALATE_HUMAN_QC. Free checks run first; a search credit is spent only to correct a defect."""
import json, re

import common as C
import gates, owners, search, verify, web

FINAL = lambda: C.WORK / "final.jsonl"


# ---------------- email: syntax + MX (DNS-over-HTTPS, free). Mailbox probing is NOT done (see docs/RULES.md open questions). ----------------
def mx_ok(domain):
    f = C.WORK / "cache" / "mx.json"
    cache = json.loads(f.read_text()) if f.exists() else {}
    if domain not in cache:
        for url in (f"https://dns.google/resolve?name={domain}&type=MX", f"https://cloudflare-dns.com/dns-query?name={domain}&type=MX"):
            try:
                r = C.http("GET", url, {"accept": "application/dns-json"}, timeout=20)
                cache[domain] = any(a.get("type") == 15 for a in (r.get("Answer") or [])); break
            except Exception: continue
        else: return None                                                # unknown: never marks an address invalid on a network error
        C.atomic_write(f, json.dumps(cache))
    return cache[domain]


def email_audit(contact, company, fresh_pages):
    em, defects = (contact.get("Candidate_Work_Email") or "").strip().lower(), []
    if not em or gates.email_candidate(em, company["domain"]) != "EMAIL_CANDIDATE_FOUND":
        if em: defects.append("DEFECT_EMAIL_UNVERIFIED_OR_BOUNCE: address is not on the company's corporate domain or is freemail")
        return "EMAIL_INVALID_OR_MISSING", "", False, defects
    mx = mx_ok(em.split("@")[1])
    if mx is False: return "EMAIL_INVALID_OR_MISSING", "", False, ["DEFECT_EMAIL_UNVERIFIED_OR_BOUNCE: domain has no MX record"]
    if mx is None: defects.append("note: MX lookup failed (network); address kept as unverified")
    published = contact.get("email_basis") == "site" and any(em in " ".join(p.get("emails", [])) for p in fresh_pages)
    valid = str(contact.get("email_provider_status", "")).lower() in C.cfg()["owners"]["leads_email_valid_values"] and mx is True
    return ("EMAIL_VERIFIED_VALID" if valid else "EMAIL_CATCHALL_OR_UNVERIFIED"), em, published, defects


# ---------------- company audit (Gate 2) ----------------
def company_audit(company, correction):
    defects, urls = [], {C.domain_key(company["Canonical_Website_URL"]): "https://" + C.domain_key(company["Canonical_Website_URL"])}
    claims = {c["id"]: c for c in company["claims"]}
    cited = {claims[i]["url"] for g in ("canada", "workflow") for i in company["gate_basis"].get(g, []) if i in claims and claims[i].get("url")}
    pages = {u: web.get_page(u, fresh=True) for u in list(urls.values()) + sorted(cited)}
    if correction:                                                       # one bounded correction: also read contact/about pages fresh
        home = next(iter(pages.values()))
        for u in web.pick_pages(home.get("final") or home["url"], home["links"], 4): pages[u] = web.get_page(u, fresh=True)
    can_claim = [claims[i] for i in company["gate_basis"].get("canada", []) if i in claims and claims[i].get("tag") == "VERIFIED"]
    canada = any(gates.find_canada_signals(c.get("quote", "")) and C.quote_in(c["quote"], pages.get(c["url"], {}).get("text", "")) for c in can_claim) or \
        any(gates.canada_strength(gates.find_canada_signals(p["text"])) == "strong" for p in pages.values())
    if not canada: defects.append("DEFECT_CANADA_UNCLEAR: fresh read of the company site shows no Canadian address or the Canada quote has gone")
    wf = [claims[i] for i in company["gate_basis"].get("workflow", []) if i in claims and claims[i].get("tag") == "VERIFIED"]
    wf_ok = bool(wf) and all(C.quote_in(c["quote"], pages.get(c["url"], {}).get("text", "")) for c in wf)
    if not wf_ok: defects.append("DEFECT_HYPE_OVERREACH: workflow/delivery quote not found on a fresh read of its page")
    return canada, wf_ok, defects, list(pages.values())


# ---------------- employment + LinkedIn audit (Gate 3/4) ----------------
def _title_words(title): return [w for w in gates._canon_title(title).split() if len(w) > 2 and w not in ("head", "director")] or gates._canon_title(title).split()


def employment_audit(contact, company, person, allow_search, step_cap):
    nm = C.tokens(contact["Full_Name"]); defects = []
    emp = [c for c in contact["claims"] if c.get("kind") == "employment" and c.get("tag") == "VERIFIED" and C.domain_key(c.get("url", "")) == company["domain"]]
    for c in emp:
        text = web.get_page(c["url"], fresh=True)["text"]; q = C.qnorm(text)
        for m in re.finditer(rf"\b{re.escape(nm[0])}\b.{{0,40}}\b{re.escape(nm[-1])}\b", q):
            ctx = q[max(0, m.start() - 200):m.end() + 200]
            title = contact["Exact_Current_Designation"]
            aliases = {"chief executive officer": "ceo", "chief technology officer": "cto", "chief operating officer": "coo"}
            alias = aliases.get(gates._canon_title(title))
            if any(w in ctx for w in _title_words(title)) or (alias and re.search(r"\b" + alias + r"\b", ctx)):
                return "EMP_VERIFIED", "company site (fresh read)", defects
    if not allow_search: return "EMP_DISCREPANCY", "", ["DEFECT_EMPLOYMENT_MISMATCH: company site does not confirm name+title; correction lookup pending"]
    res = search.tavily_search(f'"{contact["Full_Name"]}" {company["Company_Name"]}', ["linkedin.com"], step_cap=step_cap)
    if not any(C.li_key(r.get("url", "")) and C.li_key(r["url"]) == C.li_key(contact.get("LinkedIn_URL", "")) for r in res):          # the same bounded lookup, a second wording
        try: res = res + search.tavily_search(f'{contact["Full_Name"]} {contact["Exact_Current_Designation"]} {company["Company_Name"]}', ["linkedin.com"], step_cap=step_cap)
        except C.BudgetError: pass
    for r in res:
        if C.li_key(r.get("url", "")) and C.li_key(r["url"]) == C.li_key(contact.get("LinkedIn_URL", "")):
            n, t, e = owners.parse_profile_title(r.get("title", "")); blob = f"{r.get('title', '')} {r.get('content', '')}"
            ct = set(C.tokens(C.norm_company(company["Company_Name"])))
            if re.search(r"(?i)\b(?:former|formerly|ex-|previously)\b[^.]{0,50}", blob) and ct & set(C.tokens(blob.split("ormer")[-1][:60])): return "EMP_INVALID", "profile says former employee", ["DEFECT_EMPLOYMENT_MISMATCH: profile suggests the person has left"]
            if ct & (set(C.tokens(C.norm_company(e))) | set(C.tokens(blob.casefold()))): return "EMP_VERIFIED", "cross-referenced LinkedIn result (fresh search)", defects
            return "EMP_DISCREPANCY", "", ["DEFECT_EMPLOYMENT_MISMATCH: LinkedIn result shows a different employer"]
    return "EMP_DISCREPANCY", "", ["DEFECT_EMPLOYMENT_MISMATCH: no independent confirmation found"]


def linkedin_audit(contact, person, company, emp_ok):
    url = contact.get("LinkedIn_URL", ""); defects = []
    if not C.is_personal_li(url) or contact.get("LinkedIn_Eligibility") != "LINKEDIN_ELIGIBLE": return "LI_NOT_ELIGIBLE", "", defects
    resolves = False
    if contact.get("li_source") == "site_link" and person.get("source_url"):
        resolves = any(C.li_key(u) == C.li_key(url) for u in web.get_page(person["source_url"], fresh=True)["links"])
    else:
        nm = C.tokens(person["name"]); txt = C.qnorm(verify.profile_text(url)).split()
        resolves = bool(emp_ok and verify.profile_ok_for(person, company) and nm and nm[0] in txt and nm[-1] in txt)   # saved profile text names this person and this company
    if not resolves: return "LI_NOT_ELIGIBLE", "", ["DEFECT_LINKEDIN_URL_OR_ACTIVITY: URL not shown to resolve to this person at this company"]
    act = contact.get("LinkedIn_6M_Activity_Status")
    seen = [c for c in contact["claims"] if c.get("kind") == "activity" and c.get("tag") == "VERIFIED" and web.quote_verified(c.get("url"), c.get("quote"))]
    return ("LI_APPROVED_ACTIVE_6M" if act == "CONFIRMED_ACTIVE_6M" and seen else "LI_APPROVED_UNVERIFIED_ACTIVITY"), act if seen else "UNVERIFIED_ACTIVITY", defects


# ---------------- one record ----------------
def thesis(company, contact):
    return (f"{company['Core_Business_and_Workflow_Summary']} DTM mechanism: {contact['dtm_mechanism']}. "
            f"{contact['Full_Name']} ({contact['Exact_Current_Designation']}) owns: {contact['owned_workflow']}; authority: {contact['authority']}. "
            f"Primary opportunity: {company['Primary_Commercial_Opportunity']}. Sources: {company['Source_URLs']}")


def audit(contact, company, person, correction, credits):
    defects = []
    canada, wf_ok, d, pages = company_audit(company, correction); defects += d
    emp, emp_basis, d = employment_audit(contact, company, person, correction and credits, credits if correction else None); defects += d
    li, act, d = linkedin_audit(contact, person, company, emp == "EMP_VERIFIED"); defects += d
    em_status, em, published, d = email_audit(contact, company, pages); defects += d
    labels = gates.audit_claims(company["claims"], company["gate_basis"]) + gates.audit_claims(contact["claims"], contact["gate_basis"])
    defects += labels
    relevance = "RELEVANCE_CONFIRMED" if canada and wf_ok and not labels and company.get("Primary_Commercial_Opportunity") else "RELEVANCE_WEAK_OR_UNSUPPORTED"
    return {"canada": canada, "wf_ok": wf_ok, "emp": emp, "emp_basis": emp_basis, "li": li, "act": act, "email": em_status, "email_value": em, "published": published,
            "relevance": relevance, "labels": labels, "defects": defects}


def qc_one(contact, company, person, credits):
    a = audit(contact, company, person, False, 0)
    fixable = [d for d in a["defects"] if not d.startswith("note:") and not d.startswith("DEFECT_EPISTEMIC")]
    corrected = False
    if fixable and (credits or 0) > 0:
        a = audit(contact, company, person, True, credits); corrected = True            # Gate 5: exactly one bounded correction cycle
    if not a["canada"]: disp, code = "REJECT_FINAL", "R03-FAILED-CANADA-OR-HYPE"
    elif a["labels"]: disp, code = "REJECT_FINAL", "R03-RELEVANCE-UNSUPPORTED"
    else:
        disp, code = gates.final_disposition(a["emp"], a["relevance"], a["li"], a["email"], a["published"])
        if disp == "ESCALATE_HUMAN_QC" and not a["wf_ok"]: code = "workflow quote not re-confirmed on a fresh read"
    ok = disp == "APPROVED_FINAL"
    row = {"Final_Record_ID": C.get_id("final", contact["Contact_ID"], C.cfg()["project"]["final_id_prefix"]) if ok else "", "Company_ID": company["Company_ID"], "Contact_ID": contact["Contact_ID"],
           "Company_Name": company["Company_Name"], "Canonical_Website_URL": company["Canonical_Website_URL"], "Canadian_Location_Verified": company["Canadian_Location_Evidence"],
           "Priority_Category": company["Priority_Category"], "Primary_Commercial_Opportunity": company["Primary_Commercial_Opportunity"], "Secondary_Commercial_Opportunity": company.get("Secondary_Commercial_Opportunity", ""),
           "Decision_Maker_Full_Name": contact["Full_Name"], "Verified_Current_Designation": contact["Exact_Current_Designation"], "Decision_Maker_Tier": contact["Decision_Maker_Tier"],
           "Verified_Commercial_Thesis": thesis(company, contact), "Employment_Validation_Status": a["emp"],
           "LinkedIn_URL": contact.get("LinkedIn_URL", "") if a["li"] != "LI_NOT_ELIGIBLE" else "", "LinkedIn_6M_Activity_Status": a["act"] if a["li"] != "LI_NOT_ELIGIBLE" else "",
           "LinkedIn_Channel_Status": a["li"], "Verified_Work_Email": a["email_value"], "Email_Channel_Status": a["email"],
           "Commercial_Relevance_Status": a["relevance"], "SOP03_Final_Disposition": disp}
    row.update({"_code": code if not ok else "", "_note": code if ok else "", "_defects": " | ".join(a["defects"]), "_corrected": corrected, "_email_basis": contact.get("email_basis", ""),
                "_email_published": a["published"], "_domain": company["domain"], "_dual_track": contact.get("dual_track", False), "_emp_basis": a["emp_basis"]})
    return row


def select_person(contact, candidates):
    """Use the saved person record that supports this contact's employment and channel evidence."""
    employment_urls = {x.get("url", "").rstrip("/") for x in contact.get("claims", []) if x.get("kind") == "employment"}
    return max(candidates, key=lambda p: (bool(p.get("source_url")) and p["source_url"].rstrip("/") in employment_urls,
                                          p.get("li_source") == contact.get("li_source"),
                                          bool(p.get("li_url")) and C.li_key(p["li_url"]) == C.li_key(contact.get("LinkedIn_URL", "")),
                                          bool(p.get("profile_line"))), default=None)


def run(round_name, credits=None, dry_run=False, redo=False, escalated=False):
    contacts = C.read_jsonl(C.WORK / "contacts.jsonl"); comps = {c["domain"]: c for c in C.read_jsonl(C.WORK / "companies.jsonl")}
    people = {}
    for f in (C.WORK / "rounds").glob("*/people.jsonl"):
        for person in C.read_jsonl(f):
            people.setdefault(person["pid"], []).append(person)
    final = {r["Contact_ID"]: r for r in C.read_jsonl(FINAL())}
    todo = [c for c in contacts if redo or c["Contact_ID"] not in final or (escalated and final[c["Contact_ID"]]["SOP03_Final_Disposition"] == "ESCALATE_HUMAN_QC")]
    print(f"qc: {len(todo)} contacts to audit independently; up to {credits or 0} Tavily credits for ONE bounded correction cycle")
    if dry_run: return
    C.reset_step_counter(); counts = {}
    for c in todo:
        comp = comps.get(c["domain"])
        person = select_person(c, people.get(c["pid"], []))
        if not comp or not person or comp.get("SOP01_Gate_Status") != gates.PASS01:
            r = {"Contact_ID": c["Contact_ID"], "SOP03_Final_Disposition": "ESCALATE_HUMAN_QC", "_code": "DEFECT_INCOMPLETE_LINEAGE", "_defects": "upstream record missing"}
        else:
            try: r = qc_one(c, comp, person, credits)
            except C.BudgetError as e: print(e); break
        final[c["Contact_ID"]] = r; counts[r["SOP03_Final_Disposition"]] = counts.get(r["SOP03_Final_Disposition"], 0) + 1
        print(f"  {c['Contact_ID']} {c['Full_Name']} @ {c['domain']}: {r['SOP03_Final_Disposition']} {r.get('_code') or r.get('_note', '')}", flush=True)
    C.write_jsonl(FINAL(), list(final.values()))
    print("SOP 03:", counts, "| totals:", {k: sum(1 for r in final.values() if r["SOP03_Final_Disposition"] == k) for k in C.cfg()["status"]["disposition"]})
