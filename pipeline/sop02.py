"""SOP 02 step: decision-maker judgments (by person ID, never by typed URL) -> six gates -> PASS_TO_SOP03 / REJECT / ESCALATE."""
import common as C
import gates
from sop01 import REJECT_COLS, load_judgments, rkey

CONTACTS = lambda: C.WORK / "contacts.jsonl"


def contact_record(j, res, person, company, round_name):
    p = C.cfg()["project"]
    cid = C.get_id("contact", f"{company['domain']}|{person['pid']}", p["contact_id_prefix"])
    emp = [c for c in gates.basis_claims(j, "employment", "VERIFIED")]
    return {"Contact_ID": cid, "Company_ID": company["Company_ID"], "domain": company["domain"], "pid": person["pid"], "Full_Name": person["name"],
            "Exact_Current_Designation": person["title"], "Decision_Maker_Tier": res["tier_label"], "Aligned_Commercial_Opportunity": company["Primary_Commercial_Opportunity"],
            "Current_Employment_Verification": " | ".join(f"[VERIFIED] {c['text']} ({c['url']})" for c in emp),
            "Commercial_Responsibility_and_DTM_Fit_Brief": f"OWNED WORKFLOW: {j['owned_workflow']} || ALIGNMENT: {j['alignment']} || DTM MECHANISM: {j['dtm_mechanism']} || AUTHORITY: {j['authority']} || {res['brief']}",
            "LinkedIn_URL": person.get("li_url", ""), "LinkedIn_6M_Activity_Status": res["linkedin_activity"], "LinkedIn_Activity_Note": j.get("activity_note", ""),
            "LinkedIn_Eligibility": res["linkedin_eligibility"], "Candidate_Work_Email": person.get("email", "") if res["email_candidate"] == "EMAIL_CANDIDATE_FOUND" else "",
            "Email_Channel_Status": res["email_candidate"], "email_basis": person.get("email_basis", ""), "email_provider_status": person.get("email_provider_status", ""),
            "li_source": person.get("li_source", ""), "SOP02_Gate_Status": gates.PASS02, "round": round_name, "claims": j["claims"], "gate_basis": j["gate_basis"],
            "dual_track": bool(j.get("dual_track")), "owned_workflow": j["owned_workflow"], "dtm_mechanism": j["dtm_mechanism"], "authority": j["authority"]}


def run(round_name, judgments_path):
    rd = C.round_dir(round_name)
    people = {r["pid"]: r for r in C.read_jsonl(rd / "people.jsonl")}
    comps = {r["domain"]: r for r in C.read_jsonl(C.WORK / "companies.jsonl")}
    contacts = {r["pid"]: r for r in C.read_jsonl(CONTACTS())}
    judged = {r["pid"]: r for r in C.read_jsonl(rd / "sop02_judged.jsonl")}
    rejects = {rkey(r): r for r in C.read_csv(rd / "rejects.csv")}
    esc = {r["pid"]: r for r in C.read_jsonl(rd / "escalations_sop02.jsonl")}
    counts = {}
    for j in load_judgments(judgments_path):
        person = people.get(j.get("person_id"))
        if not person: print("  unknown person_id", j.get("person_id"), "(IDs come from review_sop02.txt)"); continue
        company = comps.get(person["domain"])
        if not company: print("  company not PASS_TO_SOP02:", person["domain"]); continue
        taken = [c for c in contacts.values() if c["domain"] == person["domain"] and c["pid"] != person["pid"]]
        res = gates.sop02_evaluate(j, person, company, taken)
        d = res["decision"]; counts[d] = counts.get(d, 0) + 1; pid = person["pid"]
        judged[pid] = {"pid": pid, "domain": person["domain"], "decision": d, "code": res["reject_code"], "reason": res["reason"], "defects": res["defects"], "gates": res["gates"]}
        contacts.pop(pid, None); esc.pop(pid, None); rejects.pop(("SOP02", person["domain"], person["name"]), None)
        if d == gates.PASS02: contacts[pid] = contact_record(j, res, person, company, round_name)
        elif d == "REJECT": rejects[("SOP02", person["domain"], person["name"])] = {"sop": "SOP02", "domain": person["domain"], "name": person["name"], "code": res["reject_code"], "reason": res["reason"], "detail": "; ".join(res["defects"])}
        else: esc[pid] = {"pid": pid, "domain": person["domain"], "name": person["name"], "decision": d, "reason": res["reason"], "defects": res["defects"], "gates": res["gates"]}
        person["sop02_done"] = d in (gates.PASS02, "REJECT")
    C.write_jsonl(rd / "people.jsonl", list(people.values())); C.write_jsonl(rd / "sop02_judged.jsonl", list(judged.values()))
    C.write_jsonl(CONTACTS(), list(contacts.values())); C.write_csv(rd / "rejects.csv", list(rejects.values()), REJECT_COLS)
    C.write_jsonl(rd / "escalations_sop02.jsonl", list(esc.values()))
    print("SOP 02 this run:", counts or "nothing evaluated")
    print(f"contacts PASS_TO_SOP03 (all rounds): {len(contacts)} | escalate/needs-correction: {len(esc)}")
    for e in esc.values(): print(f"  {e['decision']:16} {e['pid']} {e['name']} ({e['domain']}): {e['reason'][:160]}")
