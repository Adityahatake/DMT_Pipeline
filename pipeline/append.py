"""Append held rows to the DMT sheet tab. Only when the user asks: `append --n N` shows the plan; `--confirm` writes.
Re-reads the tab and re-runs every gate -> backs up the held file -> appends RAW/INSERT_ROWS in small batches -> re-reads to verify ->
sets ONLY the new rows to white background / black text -> archives the batch -> removes them from the held file. Never edits other rows."""
import shutil, time, urllib.parse

import common as C
import hold, rows as R


def _ids(tab, tok):
    hdr, recs = C.read_column_range(tab, tok)
    return hdr, recs


def run(n, confirm=False, write_header=False):
    tab = C.cfg()["sheet"]["tab"]; cols = R.columns()
    held = hold.held_rows()
    if not held: print("nothing held"); return
    tok = C.sheets_token()
    if tab not in C.tab_titles(tok): raise SystemExit(f"tab {tab!r} does not exist. Create it (empty), then ask me to write the header.")
    hdr, recs = _ids(tab, tok)
    if not hdr:
        if not write_header: raise SystemExit(f"tab {tab!r} is empty. I will not write a header unless you say so (re-run with --write-header).")
        if confirm: C.sheets("PUT", f"/values/{urllib.parse.quote(C.quote_tab(tab))}!A1?valueInputOption=RAW", {"values": [cols]}, token=tok); print("header written"); hdr = cols
        else: print("would write the header:", cols)
    elif len(hdr) != len(cols) or len(set(hdr)) != len(hdr) or set(hdr) != set(cols):
        raise SystemExit("header differs from config; stop and review:\n  sheet : " + " | ".join(hdr) + "\n  config: " + " | ".join(cols))
    sheet_cols = hdr or cols
    arch = hold.archived_ids(); placed = list(recs); batch = []
    for r in held[:n]:
        why = R.row_gate(r, placed, arch)
        if why: print("  SKIP", r["Decision_Maker_Full_Name"], "-", why); continue
        placed.append(r); batch.append(r)
    print(f"append plan: {len(batch)} rows to {tab!r} (sheet has {len(recs)} rows now)")
    for r in batch: print("   ", r["Final_Record_ID"], r["Company_Name"], "|", r["Decision_Maker_Full_Name"], "|", r["Decision_Maker_Tier"], "|", r["LinkedIn_Channel_Status"], "/", r["Email_Channel_Status"])
    if not confirm or not batch: print("(dry run; add --confirm to write)" if not confirm else ""); return
    backup = C.WORK / "backup" / f"held_{time.strftime('%Y%m%d_%H%M%S')}.csv"; backup.parent.mkdir(parents=True, exist_ok=True); shutil.copy(C.WORK / "held.csv", backup)
    size = C.cfg()["sheet"]["append_batch"]
    for i in range(0, len(batch), size):
        part = batch[i:i + size]; ids = {r["Final_Record_ID"] for r in part}
        for attempt in range(3):
            try:
                C.sheets("POST", f"/values/{urllib.parse.quote(C.quote_tab(tab))}!A1:append?valueInputOption=RAW&insertDataOption=INSERT_ROWS",
                         {"majorDimension": "ROWS", "values": [[r[c] for c in sheet_cols] for r in part]}, token=tok); break
            except Exception as e:
                time.sleep(5); have = {x["Final_Record_ID"] for x in _ids(tab, tok)[1]}            # a dropped connection may still have written: look before retrying
                if ids <= have: print("  batch was written despite the error"); break
                if ids & have: raise SystemExit("partial batch on the sheet: stop and inspect manually")
                if attempt == 2: raise
        print(f"  appended {min(i + size, len(batch))}/{len(batch)}", flush=True)
    hdr2, recs2 = _ids(tab, tok); pos = {r["Final_Record_ID"]: k + 2 for k, r in enumerate(recs2)}
    bad = [r["Final_Record_ID"] for r in batch if r["Final_Record_ID"] not in pos or any(recs2[pos[r["Final_Record_ID"]] - 2][c] != r[c] for c in cols)]
    if bad: raise SystemExit(f"verification failed for {bad}: held file left untouched")
    sid = next(s["properties"]["sheetId"] for s in C.sheets("GET", "?fields=sheets.properties", token=tok)["sheets"] if s["properties"]["title"] == tab)
    white, black = {"red": 1, "green": 1, "blue": 1}, {"red": 0, "green": 0, "blue": 0}
    reqs = [{"repeatCell": {"range": {"sheetId": sid, "startRowIndex": pos[r["Final_Record_ID"]] - 1, "endRowIndex": pos[r["Final_Record_ID"]], "startColumnIndex": 0, "endColumnIndex": len(cols)},
             "cell": {"userEnteredFormat": {"backgroundColor": white, "textFormat": {"foregroundColor": black}}}, "fields": "userEnteredFormat(backgroundColor,textFormat.foregroundColor)"}} for r in batch]
    C.sheets("POST", ":batchUpdate", {"requests": reqs}, token=tok)
    out = C.WORK / "appended" / f"append{len(batch)}_{time.strftime('%Y-%m-%d')}.csv"
    if out.exists(): out = out.with_name(out.stem + time.strftime("_%H%M%S") + ".csv")
    C.write_csv(out, batch, R.held_columns())
    done = {r["Final_Record_ID"] for r in batch}
    C.write_csv(C.WORK / "held.csv", [h for h in held if h["Final_Record_ID"] not in done], R.held_columns())
    print(f"appended and verified {len(batch)} rows (sheet rows {min(pos[i] for i in done)}-{max(pos[i] for i in done)}); archived to {out}")


def write_header(confirm=False):
    """Write the 21 column names into row 1 of an EMPTY tab. Refuses if anything is already there."""
    tab, cols = C.cfg()["sheet"]["tab"], R.columns(); tok = C.sheets_token()
    hdr, recs = C.read_column_range(tab, tok)
    if hdr or recs: raise SystemExit(f"tab {tab!r} is not empty: refusing to write a header")
    print("header to write:", " | ".join(cols))
    if not confirm: print("(dry run; add --confirm)"); return
    C.sheets("PUT", f"/values/{urllib.parse.quote(C.quote_tab(tab))}!A1?valueInputOption=RAW", {"values": [cols]}, token=tok)
    sid = next(s["properties"]["sheetId"] for s in C.sheets("GET", "?fields=sheets.properties", token=tok)["sheets"] if s["properties"]["title"] == tab)
    C.sheets("POST", ":batchUpdate", {"requests": [{"repeatCell": {"range": {"sheetId": sid, "startRowIndex": 0, "endRowIndex": 1}, "cell": {"userEnteredFormat": {"textFormat": {"bold": True}}}, "fields": "userEnteredFormat.textFormat.bold"}},
                                                    {"updateSheetProperties": {"properties": {"sheetId": sid, "gridProperties": {"frozenRowCount": 1}}, "fields": "gridProperties.frozenRowCount"}}]}, token=tok)
    print("header written (bold, frozen)")
