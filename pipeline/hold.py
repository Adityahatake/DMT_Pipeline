"""Hold: APPROVED_FINAL records pass the shared row gate and land in data/held.csv. This never touches the sheet."""
import glob

import common as C
import rows as R
from sop01 import REJECT_COLS, rkey


def archived_ids():
    return {r.get("Final_Record_ID") for f in glob.glob(str(C.WORK / "appended" / "*.csv")) for r in C.read_csv(f)}


def sheet_rows():
    """DMT tab rows (read-only). Offline or unconfigured -> [] with a warning, so a held row is never judged against stale data silently."""
    if not (C.env("GOOGLE_SHEET_ID") and C.env("GOOGLE_APPLICATION_CREDENTIALS")): print("WARNING: sheet not configured, duplicate check covers local files only"); return []
    try:
        tok = C.sheets_token(); out = []
        for tab in C.cfg()["sheet"]["dedupe_tabs"]:
            if tab in C.tab_titles(tok): out += C.read_column_range(tab, tok)[1]
        return out
    except Exception as e:
        print("WARNING: could not read the sheet (", type(e).__name__, ") - duplicate check covers local files only"); return []


def held_rows(): return C.read_csv(C.WORK / "held.csv")


def run(round_name):
    final = [r for r in C.read_jsonl(C.WORK / "final.jsonl") if r.get("SOP03_Final_Disposition") == "APPROVED_FINAL"]
    held, arch, sheet = held_rows(), archived_ids(), sheet_rows()
    rd = C.round_dir(round_name); rej = {rkey(r): r for r in C.read_csv(rd / "rejects.csv")}
    added = 0
    for r in final:
        if r["Final_Record_ID"] in {h["Final_Record_ID"] for h in held} | arch: continue
        row = R.to_row(r); why = R.row_gate(row, held + sheet, arch)
        if why:
            rej[("HOLD", row["Company_Name"], row["Decision_Maker_Full_Name"])] = {"sop": "HOLD", "domain": R.row_domain(row), "name": row["Decision_Maker_Full_Name"], "code": "GATE", "reason": why, "detail": row["Final_Record_ID"]}
            print("  not held:", row["Decision_Maker_Full_Name"], "-", why); continue
        held.append(row); added += 1
    C.write_csv(C.WORK / "held.csv", held, R.held_columns()); C.write_csv(rd / "rejects.csv", list(rej.values()), REJECT_COLS)
    print(f"hold: +{added} rows; held now {len(held)} of target {C.cfg()['sheet']['target']}")


def status():
    held, final = held_rows(), C.read_jsonl(C.WORK / "final.jsonl")
    appended = sum(len(C.read_csv(f)) for f in glob.glob(str(C.WORK / "appended" / "*.csv")))
    t = C.cfg()["sheet"]["target"]
    print(f"held: {len(held)} | appended to sheet: {appended} | target: {t} | left: {max(0, t - len(held) - appended)}")
    print("final dispositions:", {k: sum(1 for r in final if r["SOP03_Final_Disposition"] == k) for k in C.cfg()["status"]["disposition"]})
    print(f"companies PASS_TO_SOP02: {len(C.read_jsonl(C.WORK / 'companies.jsonl'))} | contacts PASS_TO_SOP03: {len(C.read_jsonl(C.WORK / 'contacts.jsonl'))}")
    print(f"Apify: spent ${C.spent_total()} of effective cap ${C.apify_cap()} (room ${C.apify_room()}) | Tavily: {C.tavily_used()} of cap {C.tavily_cap()}")
