"""SOP 01 step: company judgments -> six gates -> PASS_TO_SOP02 / REJECT (reason code) / ESCALATE.
Judgments are written by Claude after reading `review` output (see docs/RULES.md for the JSON shape). Scripts only ever downgrade."""
import json

import common as C
import gates, web

COMPANIES = lambda: C.WORK / "companies.jsonl"
REJECT_COLS = ["sop", "domain", "name", "code", "reason", "detail"]


def rkey(r):
    """One reject per company (SOP01) or per person (SOP02), so reruns replace instead of duplicating."""
    return (r["sop"], r["domain"], r["name"] if r["sop"] != "SOP01" else "")


def load_judgments(path):
    t = open(path, encoding="utf-8").read().strip()
    return json.loads(t) if t.startswith("[") else [json.loads(l) for l in t.splitlines() if l.strip()]


def company_record(j, res, round_name):
    s = C.cfg()["project"]; verified = gates.basis_claims(j, "canada", "VERIFIED")
    ev = next(c for c in verified if gates.find_canada_signals(c.get("quote", "")) and web.quote_verified(c.get("url"), c.get("quote")))   # gate 1 guarantees one exists
    cid = C.get_id("company", C.domain_key(j["canonical_url"]), s["company_id_prefix"])
    return {"Company_ID": cid, "domain": C.domain_key(j["canonical_url"]), "Company_Name": j["company_name"], "Canonical_Website_URL": j["canonical_url"],
            "City": j["city"], "Province": j["province"], "Canadian_Location_Evidence": f"{j['city']}, {j['province']}, Canada [VERIFIED] {ev['url']}",
            "Company_Size_and_Structure_Note": j["size_note"], "Priority_Category": j["priority"], "Secondary_Category": j.get("secondary_priority", ""),
            "Core_Business_and_Workflow_Summary": j["workflow_summary"], "Primary_Commercial_Opportunity": j["primary_opportunity"],
            "Secondary_Commercial_Opportunity": j.get("secondary_opportunity", ""), "DTM_Commercial_Relevance_Brief": res["brief"],
            "Source_URLs": " ; ".join(res["sources"]), "SOP01_Gate_Status": gates.PASS01, "round": round_name,
            "claims": j["claims"], "gate_basis": j["gate_basis"]}


def run(round_name, judgments_path):
    rd = C.round_dir(round_name)
    judged = {r["domain"]: r for r in C.read_jsonl(rd / "sop01_judged.jsonl")}
    comps = {r["domain"]: r for r in C.read_jsonl(COMPANIES())}
    rejects = {rkey(r): r for r in C.read_csv(rd / "rejects.csv")}
    esc = {r["domain"]: r for r in C.read_jsonl(rd / "escalations_sop01.jsonl")}
    counts = {}
    for j in load_judgments(judgments_path) if judgments_path else []:
        dom = C.domain_key(j.get("domain", ""))
        res = gates.sop01_evaluate({**j, "domain": dom})
        d = res["decision"]; counts[d] = counts.get(d, 0) + 1
        judged[dom] = {"domain": dom, "decision": d, "code": res["reject_code"], "reason": res["reason"], "defects": res["defects"], "gates": res["gates"]}
        comps.pop(dom, None); rejects.pop(("SOP01", dom, ""), None); esc.pop(dom, None)
        if d == gates.PASS01: comps[dom] = company_record(j, res, round_name)
        elif d == "REJECT": rejects[("SOP01", dom, "")] = {"sop": "SOP01", "domain": dom, "name": j.get("company_name", ""), "code": res["reject_code"], "reason": res["reason"], "detail": "; ".join(res["defects"])}
        else: esc[dom] = {"domain": dom, "decision": d, "reason": res["reason"], "defects": res["defects"], "gates": res["gates"]}
    for r in C.read_jsonl(rd / "scan.jsonl"):                     # safe automatic rejects: scan found nothing that could pass
        dom = r["domain"]
        if r.get("auto_code") and dom not in judged:
            judged[dom] = {"domain": dom, "decision": "REJECT", "code": r["auto_code"], "reason": "auto: " + r["auto_reason"], "defects": [], "gates": {"auto": "REJECT"}}
            rejects[("SOP01", dom, "")] = {"sop": "SOP01", "domain": dom, "name": r.get("title", ""), "code": r["auto_code"], "reason": "auto: " + r["auto_reason"], "detail": ""}
    C.write_jsonl(rd / "sop01_judged.jsonl", list(judged.values())); C.write_jsonl(COMPANIES(), list(comps.values()))
    C.write_csv(rd / "rejects.csv", list(rejects.values()), REJECT_COLS); C.write_jsonl(rd / "escalations_sop01.jsonl", list(esc.values()))
    print("SOP 01 this run:", counts or "no judgments given (auto-rejects only)")
    print(f"companies PASS_TO_SOP02 (all rounds): {len(comps)} | rejects this round: {len(rejects)} | escalate/needs-correction: {len(esc)}")
    for e in esc.values(): print(f"  {e['decision']:16} {e['domain']}: {e['reason'][:160]}")
    return comps
