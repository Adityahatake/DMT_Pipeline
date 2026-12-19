"""SOP gate logic shared by every step. A judgment (written by Claude after reading evidence) may only be DOWNGRADED here:
a script never upgrades REJECT/ESCALATE to a pass. Every [VERIFIED] statement is checked against text we actually saved."""
import re

import common as C
import web

PASS01, PASS02 = "PASS_TO_SOP02", "PASS_TO_SOP03"


def _s(): return C.cfg()


# ------------------------------------------------------------------ Canada signals (hints for scan; gates demand a verified claim)
def find_canada_signals(text):
    g = _s()["geo"]; text = text or ""; out = []
    abbr = "|".join(sorted({a.upper() for v in g["provinces"].values() for a in v if len(a) == 2}))
    for m in re.finditer(C.cfg()["geo"]["postal_regex"], text):
        out.append(("postal", text[max(0, m.start() - 70):m.end() + 40]))
    for m in re.finditer(rf",\s*(?:{abbr})\b\.?[\s,]*(?:Canada)?", text):                       # ", ON " style address (upper-case only)
        out.append(("province_abbr", text[max(0, m.start() - 60):m.end() + 40]))
    names = [n for n in g["provinces"]] + [a for v in g["provinces"].values() for a in v if len(a) > 3]
    rx = r"\b(?:" + "|".join(re.escape(n) for n in sorted(set(names), key=len, reverse=True)) + r")\b"
    for m in re.finditer(rx, text, re.I): out.append(("province", text[max(0, m.start() - 60):m.end() + 40]))
    for m in re.finditer(r"\b" + re.escape(g["country_label"]) + r"\b", text): out.append(("canada_word", text[max(0, m.start() - 60):m.end() + 40]))
    return out


def canada_strength(signals):
    kinds = {k for k, _ in signals}
    return "strong" if kinds & {"postal", "province_abbr"} else ("weak" if kinds else "none")


def province_ok(name):
    return C.strip_accents(name or "").casefold() in {C.strip_accents(k).casefold() for k in _s()["geo"]["provinces"]}


# ------------------------------------------------------------------ epistemic labels (SOP 01 s7.1, SOP 02 s3.1, SOP 03 s4)
def audit_claims(claims, gate_basis=None):
    """Return a list of 'DEFECT_...: detail' strings. Empty list = clean."""
    ep = _s()["epistemic"]; defects = []; byid = {}
    for c in claims or []:
        if c.get("id") in byid: defects.append(f"DEFECT_EPISTEMIC_MISLABEL: duplicate claim id {c.get('id')}")
        byid[c.get("id")] = c
    for c in claims or []:
        cid, tag = c.get("id"), c.get("tag")
        if tag not in ep["tags"]: defects.append(f"DEFECT_EPISTEMIC_MISLABEL: {cid} has unknown tag {tag!r}"); continue
        if not (c.get("text") or "").strip(): defects.append(f"DEFECT_EPISTEMIC_MISLABEL: {cid} has no text")
        if tag == "VERIFIED":
            if not c.get("url") or not c.get("quote"): defects.append(f"DEFECT_EPISTEMIC_MISLABEL: {cid} is [VERIFIED] but has no url+quote")
            elif not web.quote_verified(c["url"], c["quote"]): defects.append(f"DEFECT_EPISTEMIC_MISLABEL: {cid} quote not found in saved text of {c['url']} (fabricated or mis-copied citation)")
        elif tag == "REASONABLE INFERENCE":
            basis = c.get("basis") or []
            ok = [b for b in basis if b in byid and byid[b].get("tag") == "VERIFIED"]
            if len(set(ok)) < ep["min_inference_basis"]: defects.append(f"DEFECT_EPISTEMIC_MISLABEL: {cid} inference needs >= {ep['min_inference_basis']} [VERIFIED] basis claims, has {len(set(ok))}")
    for gate, ids in (gate_basis or {}).items():
        for i in ids:
            if i not in byid: defects.append(f"DEFECT_EPISTEMIC_MISLABEL: gate_basis[{gate}] cites unknown claim {i}")
            elif byid[i].get("tag") == "UNSUPPORTED ASSUMPTION": defects.append(f"DEFECT_EPISTEMIC_MISLABEL: gate_basis[{gate}] relies on UNSUPPORTED ASSUMPTION {i}")
    return defects


def basis_claims(j, gate, tag=None, kind=None):
    byid = {c.get("id"): c for c in j.get("claims") or []}
    out = [byid[i] for i in (j.get("gate_basis") or {}).get(gate, []) if i in byid]
    return [c for c in out if (tag is None or c.get("tag") == tag) and (kind is None or c.get("kind") == kind)]


def brief(j):
    """DTM_Commercial_Relevance_Brief / Responsibility brief: keeps the three tags visibly separate."""
    def part(tag): return " | ".join(f"{c['text']} ({c.get('url', '')})" if tag == "VERIFIED" else c["text"] for c in j.get("claims") or [] if c.get("tag") == tag)
    q = " | ".join(j.get("open_questions") or [])
    return f"[VERIFIED] {part('VERIFIED')} || [REASONABLE INFERENCE] {part('REASONABLE INFERENCE')} || OPEN QUESTIONS FOR NEXT SOP: {q or 'none'}"


def _result(decision, code="", reason="", defects=None, gates=None):
    return {"decision": decision, "reject_code": code, "reason": reason, "defects": defects or [], "gates": gates or {}}


# ------------------------------------------------------------------ SOP 01
def sop01_evaluate(j):
    """Gates 1-6 on one company judgment. Returns {decision: PASS_TO_SOP02|REJECT|ESCALATE|NEEDS_CORRECTION, ...}."""
    s = _s(); gates = {}; defects = []
    jd = j.get("decision", "")
    if jd == "REJECT":
        ok = j.get("reject_code") in s["codes"]["sop01_reject"] and (j.get("reason") or "").strip()
        return _result("REJECT", j.get("reject_code", ""), j.get("reason", ""), [] if ok else ["DEFECT_INCOMPLETE_LINEAGE: reject needs a valid SOP 01 code and a reason"], {"judgment": "REJECT"})
    # Gate 1: inputs + verified Canada
    miss = [k for k in ("company_name", "canonical_url", "province") if not (j.get(k) or "").strip()]
    d1 = [f"DEFECT_INCOMPLETE_LINEAGE: missing {k}" for k in miss]
    if not miss and C.domain_key(j["canonical_url"]) != C.domain_key(j.get("domain", "")): d1.append("DEFECT_CANADA_UNCLEAR: canonical_url does not match the scanned domain")
    if not province_ok(j.get("province")): d1.append("DEFECT_CANADA_UNCLEAR: province is not a Canadian province/territory")
    cand = basis_claims(j, "canada", "VERIFIED")
    good = [c for c in cand if web.quote_verified(c.get("url"), c.get("quote")) and find_canada_signals(c.get("quote", ""))]
    if not good: d1.append("DEFECT_CANADA_UNCLEAR: no [VERIFIED] Canada claim whose saved quote shows a Canadian address/province/postal code")
    gates["g1"] = "PASS" if not d1 else "FAIL"; defects += d1
    # Gate 2: sources + contradictions
    d2 = audit_claims(j.get("claims"), j.get("gate_basis"))
    if j.get("contradictions"): d2.append("DEFECT_CANADA_UNCLEAR: contradictory claims across sources: " + "; ".join(j["contradictions"]))
    gates["g2"] = "PASS" if not d2 else "FAIL"; defects += d2
    # Gate 3: category + anti-hype
    d3 = []
    if j.get("priority") not in s["categories"]: d3.append("DEFECT_HYPE_OVERREACH: priority must be P1..P5")
    wf = basis_claims(j, "workflow", "VERIFIED")
    if not wf: d3.append("DEFECT_HYPE_OVERREACH: no [VERIFIED] workflow/capability proof point")
    elif not any(re.search(s["scan"]["evidence"]["workflow_terms"], c.get("quote", "")) for c in wf): d3.append("DEFECT_HYPE_OVERREACH: workflow quotes show no concrete workflow/delivery wording (buzzwords only)")
    gates["g3"] = "PASS" if not d3 else "FAIL"; defects += d3
    # Gate 4: opportunity
    d4 = []
    types = s["opportunities"]["types"]
    if j.get("primary_opportunity") not in types: d4.append("DEFECT_HYPE_OVERREACH: primary_opportunity is not one of the six SOP types")
    if j.get("secondary_opportunity") and j["secondary_opportunity"] not in types: d4.append("DEFECT_HYPE_OVERREACH: secondary_opportunity is not one of the six SOP types")
    ob = basis_claims(j, "opportunity")
    if not any(c.get("tag") == "VERIFIED" for c in ob) or not any(c.get("tag") == "REASONABLE INFERENCE" for c in ob): d4.append("DEFECT_HYPE_OVERREACH: opportunity needs [VERIFIED] facts + an explicit [REASONABLE INFERENCE]")
    gates["g4"] = "PASS" if not d4 else "FAIL"; defects += d4
    # Gate 5: one bounded correction loop
    if j.get("open_questions") and not j.get("correction_done"):
        gates["g5"] = "NEEDS_CORRECTION"
        return _result("NEEDS_CORRECTION", "", "open gaps: run ONE targeted search, then set correction_done=true and re-judge", defects, gates)
    gates["g5"] = "PASS" if not j.get("open_questions") else "GAPS_REMAIN"
    # Gate 6: independent final audit (schema + labels)
    d6 = [f"DEFECT_INCOMPLETE_LINEAGE: missing {k}" for k in ("size_note", "workflow_summary") if not (j.get(k) or "").strip()]
    if not j.get("city"): d6.append("DEFECT_INCOMPLETE_LINEAGE: missing city")
    srcs = sorted({c["url"] for c in j.get("claims") or [] if c.get("url")})
    if not srcs: d6.append("DEFECT_INCOMPLETE_LINEAGE: no source URLs")
    gates["g6"] = "PASS" if not d6 else "FAIL"; defects += d6
    if j.get("open_questions") and jd == "PASS_TO_SOP02": defects.append("gap remains after the correction loop: needs a human decision")
    if defects or jd != PASS01:
        return _result("ESCALATE", "", (j.get("reason") or "") or "; ".join(defects[:3]), defects, gates)
    return _result(PASS01, "", "", [], gates) | {"sources": srcs, "brief": brief(j)}


# ------------------------------------------------------------------ SOP 02
def _canon_title(s):
    t = C.qnorm(s)
    for key, aliases in _s()["roles"]["synonyms"].items():
        for a in aliases: t = re.sub(rf"\b{re.escape(C.qnorm(a))}\b", C.qnorm(key), t)
    return " ".join(w for w in t.split() if w not in ("of", "the", "and", "for"))


def match_tiers(title):
    """All tier keys whose SOP designation list contains the title (title may carry extra words, e.g. 'Founder & CEO')."""
    t = f" {_canon_title(title)} "; out = []
    if re.search(r"\b(?:product|account|process|business|data|project|brand|system|service|content) owner\b|\bvp\b|\bvice\b|\bassociate\b|\bassistant\b", t): 
        t = re.sub(r"\b(?:president|owner)\b", " ", t)   # 'Product Owner', 'VP ... President of Sales' are not the senior owner/president designations
    for key, tier in _s()["tiers"].items():
        if any(f" {_canon_title(d)} " in t for d in tier["designations"]): out.append(key)
    return out


def classify_title(title):
    """('tier', [keys]) | ('unlisted_senior', []) | ('wrong_role', [])."""
    m = match_tiers(title)
    if m: return "tier", m
    r = _s()["roles"]
    if re.search(r["wrong_role"], title or ""): return "wrong_role", []
    if re.search(r["senior_unlisted"], title or ""): return "unlisted_senior", []
    return "wrong_role", []


def email_candidate(email, company_domain):
    e = (email or "").strip().lower()
    if not re.fullmatch(r"[a-z0-9._%+\-]+@[a-z0-9.\-]+\.[a-z]{2,}", e): return "EMAIL_UNAVAILABLE"
    d = e.split("@")[1]; cd = C.domain_key(company_domain)
    if d in _s()["status"]["freemail"]: return "EMAIL_UNAVAILABLE"
    return "EMAIL_CANDIDATE_FOUND" if d == cd or d.endswith("." + cd) or cd.endswith("." + d) else "EMAIL_UNAVAILABLE"


def linkedin_eligibility(url, activity):
    st = _s()["status"]
    if not C.is_personal_li(url) or activity == "CONFIRMED_INACTIVE_OR_STALE" or activity not in st["li_activity"]: return "LINKEDIN_INELIGIBLE"
    return "LINKEDIN_ELIGIBLE"


def sop02_evaluate(j, person, company, taken):
    """person: people.jsonl record; company: companies.jsonl record (PASS_TO_SOP02); taken: already-passed contacts of this company."""
    s = _s(); gates = {}; defects = []
    jd = j.get("decision", "")
    if jd == "REJECT":
        ok = j.get("reject_code") in s["codes"]["sop02_reject"] and (j.get("reason") or "").strip()
        return _result("REJECT", j.get("reject_code", ""), j.get("reason", ""), [] if ok else ["DEFECT_INCOMPLETE_LINEAGE: reject needs a valid SOP 02 code and a reason"], {"judgment": "REJECT"})
    # Gate 1: upstream integrity + designation alignment
    if company.get("SOP01_Gate_Status") != PASS01: return _result("REJECT", "R02-WRONG-ROLE", "parent company is not PASS_TO_SOP02", ["DEFECT_INCOMPLETE_LINEAGE: parent not PASS_TO_SOP02"], {"g1": "FAIL"})
    kind, tiers = classify_title(person.get("title", ""))
    if kind == "wrong_role": return _result("REJECT", "R02-WRONG-ROLE", f"title {person.get('title')!r} is not an eligible designation", [], {"g1": "FAIL"})
    if kind == "unlisted_senior": return _result("ESCALATE", "", f"senior title {person.get('title')!r} is not on the SOP 02 designation list: human decides", ["title not on SOP list"], {"g1": "ESCALATE"})
    tier_key = j.get("tier") if j.get("tier") in tiers else None
    if not tier_key: return _result("ESCALATE", "", f"judged tier {j.get('tier')!r} does not match the title (matches {tiers})", ["tier mismatch"], {"g1": "FAIL"})
    t = s["tiers"][tier_key]
    if company.get("Priority_Category") not in t["priorities"] or company.get("Primary_Commercial_Opportunity") not in t["opportunities"]:
        return _result("REJECT", "R02-WRONG-ROLE", f"{t['label']} is misaligned with {company.get('Priority_Category')} / {company.get('Primary_Commercial_Opportunity')}", [], {"g1": "FAIL"})
    gates["g1"] = "PASS"
    # Gate 2: current employment
    emp = basis_claims(j, "employment", "VERIFIED"); d2 = []
    emp = [c for c in emp if web.quote_verified(c.get("url"), c.get("quote")) and C.tokens(person["name"])[-1] in C.qnorm(c.get("quote", "")).split()]
    own = [c for c in emp if C.domain_key(c.get("url")) == C.domain_key(company["domain"])]
    if not own and len({c["url"] for c in emp}) < 2: d2.append("EMP: needs a company-site page naming the person, or two independent sources (profile + corroboration)")
    gates["g2"] = "PASS" if not d2 else "ESCALATE"; defects += d2
    # Gate 3: responsibility and authority (four documented points, no title-only leaps)
    d3 = [f"missing {k}" for k in ("owned_workflow", "alignment", "dtm_mechanism", "authority") if not (j.get(k) or "").strip()]
    scope = basis_claims(j, "scope", "VERIFIED")
    own_toks = set(C.tokens(person["name"])) | set(C.tokens(person.get("title", ""))) | {"at", "the", "of", "is", "a", "and"}
    deep = [c for c in scope if web.quote_verified(c.get("url"), c.get("quote")) and len([w for w in C.qnorm(c.get("quote", "")).split() if w not in own_toks]) >= 6]
    if not deep: d3.append("title-only: no [VERIFIED] scope quote describing what the person actually runs")
    if not any(c.get("tag") == "REASONABLE INFERENCE" for c in basis_claims(j, "scope")): d3.append("no [REASONABLE INFERENCE] linking scope to a DTM mechanism")
    gates["g3"] = "PASS" if not d3 else "FAIL"; defects += d3
    # Gate 4: LinkedIn 6-month activity + independent channels (computed here, never typed by hand)
    act = j.get("linkedin_activity", "UNVERIFIED_ACTIVITY")
    if act == "CONFIRMED_ACTIVE_6M" and not any(web.quote_verified(c.get("url"), c.get("quote")) for c in basis_claims(j, "activity", "VERIFIED")):
        act = "UNVERIFIED_ACTIVITY"; defects.append("note: activity downgraded to UNVERIFIED_ACTIVITY (no verified activity observation); still eligible")
    li = linkedin_eligibility(person.get("li_url", ""), act)
    em = email_candidate(person.get("email", "") if j.get("email_use", True) else "", company["domain"])
    gates["g4"] = {"linkedin_activity": act, "linkedin": li, "email": em}
    if li == "LINKEDIN_INELIGIBLE" and em == "EMAIL_UNAVAILABLE":
        if not j.get("correction_done"): return _result("NEEDS_CORRECTION", "", "no channel: run ONE enrichment (owners --stage tavily/google/leads), set correction_done=true", defects, gates)
        return _result("REJECT", "R02-NO-CONTACT-PATH", "no eligible LinkedIn and no corporate email after enrichment", defects, gates)
    # Gate 5: stakeholder selection
    n = len(taken)
    if n >= s["sheet"]["max_per_company"]:
        if not (j.get("dual_track") and (j.get("dual_track_reason") or "").strip() and n < s["sheet"]["dual_track_max"]):
            return _result("ESCALATE", "", "another decision-maker already passed for this company: dual-track evidence needed or a human picks", defects + ["co-equal stakeholders"], gates)
    gates["g5"] = "PASS"
    # Gate 6: independent audit of labels + schema
    d6 = audit_claims(j.get("claims"), j.get("gate_basis"))
    if not person.get("name") or not person.get("title"): d6.append("DEFECT_INCOMPLETE_LINEAGE: name/title missing")
    gates["g6"] = "PASS" if not d6 else "FAIL"; defects += d6
    hard = [d for d in defects if not d.startswith("note:")]
    if hard or jd != PASS02:
        return _result("ESCALATE", "", (j.get("reason") or "") or "; ".join(hard[:3]), defects, gates)
    return _result(PASS02, "", "", defects, gates) | {"tier_key": tier_key, "tier_label": t["label"], "linkedin_activity": act, "linkedin_eligibility": li, "email_candidate": em, "brief": brief(j)}


# ------------------------------------------------------------------ SOP 03 matrix (s2.5 + s3)
def channel_disposition(li_status, email_status):
    """Returns (disposition, note). Implements the s3 retention matrix exactly."""
    li_ok = li_status in ("LI_APPROVED_ACTIVE_6M", "LI_APPROVED_UNVERIFIED_ACTIVITY")
    if li_ok: return "APPROVED_FINAL", {"EMAIL_VERIFIED_VALID": "Dual-Channel Ready", "EMAIL_CATCHALL_OR_UNVERIFIED": "LinkedIn + Catch-All Email"}.get(email_status, "LinkedIn-Only Eligible")
    if email_status == "EMAIL_VERIFIED_VALID": return "APPROVED_FINAL", "Email-Only Eligible"
    if email_status == "EMAIL_CATCHALL_OR_UNVERIFIED": return "ESCALATE_HUMAN_QC", "Email-Cautious: approve only if the address is published on the official site"
    return "REJECT_FINAL", "R03-NO-VERIFIED-CHANNEL"


def final_disposition(emp, relevance, li_status, email_status, email_published_on_site=False):
    """APPROVED_FINAL iff EMP_VERIFIED + RELEVANCE_CONFIRMED + >=1 viable channel (s2.5)."""
    if emp == "EMP_INVALID": return "REJECT_FINAL", "R03-EMPLOYMENT-INVALID"
    if emp != "EMP_VERIFIED": return "ESCALATE_HUMAN_QC", "employment discrepancy"
    if relevance != "RELEVANCE_CONFIRMED": return "ESCALATE_HUMAN_QC", "relevance weak or unsupported"
    disp, note = channel_disposition(li_status, email_status)
    if disp == "ESCALATE_HUMAN_QC" and email_published_on_site: return "APPROVED_FINAL", "Email-Cautious (published on official site)"
    return disp, note
