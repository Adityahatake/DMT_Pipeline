"""Final-row building and the ONE gate function used by both `hold` and `append` (SOP 03 s2.5, s3, s6.2)."""
import re

import common as C
import gates

EXTRA = ["_code", "_note", "_defects", "_email_basis", "_email_published", "_domain", "_dual_track", "_emp_basis", "_corrected"]   # held-file only, never sent to the sheet


def columns(): return C.cfg()["sheet"]["columns"]
def held_columns(): return columns() + EXTRA
def row_domain(row): return C.domain_key(row.get("Canonical_Website_URL", ""))
def truthy(v): return str(v).strip().lower() in ("1", "true", "yes")


def to_row(final_rec):
    return {c: ("" if final_rec.get(c) is None else str(final_rec.get(c))) for c in held_columns()}


def loc_ok(loc):
    """'Toronto, Ontario, Canada [VERIFIED] https://...': a Canadian province name, the word Canada, the tag and a source URL."""
    provs = C.cfg()["geo"]["provinces"]
    names = [C.qnorm(p) for p in provs] + [C.qnorm(a) for v in provs.values() for a in v if len(a) > 3]
    q = f" {C.qnorm(loc)} "
    return "[VERIFIED]" in loc and "http" in loc and f" {C.qnorm(C.cfg()['geo']['country_label'])} " in q and any(f" {n} " in q for n in names)


def row_gate(row, others, archived_ids=()):
    """Return None when the row may be held/appended, else a short reason. `others` = rows already on the sheet or held (same column names)."""
    s, st, cols = C.cfg(), C.cfg()["status"], columns()
    miss = [c for c in cols if c not in row]
    if miss: return "missing columns: " + ", ".join(miss)
    opt = set(s["sheet"]["optional_columns"])
    blank = [c for c in cols if c not in opt and not str(row[c]).strip()]
    if blank: return "blank required: " + ", ".join(blank)
    if row["SOP03_Final_Disposition"] != "APPROVED_FINAL": return "not APPROVED_FINAL"
    if row["Employment_Validation_Status"] != "EMP_VERIFIED": return "employment not EMP_VERIFIED"
    if row["Commercial_Relevance_Status"] != "RELEVANCE_CONFIRMED": return "relevance not confirmed"
    for col, allowed in (("LinkedIn_Channel_Status", st["li_channel"]), ("Email_Channel_Status", st["email_channel"])):
        if row[col] not in allowed: return f"{col} invalid: {row[col]!r}"
    if row["LinkedIn_6M_Activity_Status"] and row["LinkedIn_6M_Activity_Status"] not in st["li_activity"]: return "LinkedIn_6M_Activity_Status invalid"
    if not loc_ok(row["Canadian_Location_Verified"]): return "Canadian location not [VERIFIED] with a province and source URL"
    if row["Priority_Category"] not in s["categories"]: return "Priority_Category must be P1..P5"
    types = s["opportunities"]["types"]
    if row["Primary_Commercial_Opportunity"] not in types or (row["Secondary_Commercial_Opportunity"] and row["Secondary_Commercial_Opportunity"] not in types): return "opportunity is not one of the six SOP types"
    if row["Decision_Maker_Tier"] not in {t["label"] for t in s["tiers"].values()}: return "unknown Decision_Maker_Tier"
    li_ok = row["LinkedIn_Channel_Status"] != "LI_NOT_ELIGIBLE"
    if li_ok and not C.is_personal_li(row["LinkedIn_URL"]): return "LinkedIn approved but URL is not linkedin.com/in/..."
    if not li_ok and row["LinkedIn_URL"]: return "LinkedIn not eligible but a URL is present"
    em = row["Verified_Work_Email"]
    if row["Email_Channel_Status"] == "EMAIL_INVALID_OR_MISSING":
        if em: return "email invalid/missing but an address is present"
    elif gates.email_candidate(em, row_domain(row)) != "EMAIL_CANDIDATE_FOUND": return "email missing, freemail or not on the company domain"
    disp, note = gates.channel_disposition(row["LinkedIn_Channel_Status"], row["Email_Channel_Status"])
    if disp == "REJECT_FINAL": return "no verified channel (R03-NO-VERIFIED-CHANNEL)"
    if disp == "ESCALATE_HUMAN_QC" and not truthy(row.get("_email_published", "")): return "catch-all e-mail without LinkedIn must be published on the official site"
    # duplicates and caps against everything already placed
    if row["Final_Record_ID"] in archived_ids or any(o.get("Final_Record_ID") == row["Final_Record_ID"] for o in others): return "already appended or held (Final_Record_ID)"
    lk = C.li_key(row["LinkedIn_URL"]); dom = row_domain(row); pn = C.person_key(row["Decision_Maker_Full_Name"]); cn = C.norm_company(row["Company_Name"])
    same_co = 0
    for o in others:
        if lk and C.li_key(o.get("LinkedIn_URL", "")) == lk: return "duplicate LinkedIn profile"
        if C.person_key(o.get("Decision_Maker_Full_Name", "")) == pn and (C.norm_company(o.get("Company_Name", "")) == cn or row_domain(o) == dom): return "duplicate person at company"
        if row_domain(o) == dom or C.norm_company(o.get("Company_Name", "")) == cn: same_co += 1
    cap = s["sheet"]["dual_track_max"] if truthy(row.get("_dual_track", "")) else s["sheet"]["max_per_company"]
    if same_co >= cap: return f"company already has {same_co} (cap {cap})"
    return None
