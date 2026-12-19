"""Script-only LinkedIn import from saved Clay people-search results. No URL is ever typed.
Clay's `search-contacts` results (name, current title, employer, start date, LinkedIn URL) are saved verbatim in the Claude session
transcripts (~/.claude/projects/<project>/*.jsonl). This script parses those saved results and, for people already on file WITHOUT a
LinkedIn URL, copies the URL and the profile facts from Clay's own record. Strict matching, every skip is printed:
  - Clay's company domain must equal the domain we searched (a mismatched company is skipped);
  - the Clay name must be the same person as ours (C.same_person; initial-only names such as 'Gurkamal J.' never match);
  - the URL must pass C.li_key (a real /in/ profile slug).
The profile text is Clay's recorded current role, so SOP 02 (employment, two sources) and SOP 03 (fresh independent check) still gate it.
Usage: py pipeline/clay_urls.py [--apply]   (default: dry run)"""
import glob
import json
import os
import sys
import common as C


def transcripts():
    base = os.path.join(os.path.expanduser("~"), ".claude", "projects")
    return [p for d in glob.glob(os.path.join(base, "*DMT*")) for p in glob.glob(os.path.join(d, "*.jsonl"))]


def _strings(o):
    if isinstance(o, str): yield o
    elif isinstance(o, dict):
        for v in o.values(): yield from _strings(v)
    elif isinstance(o, list):
        for v in o: yield from _strings(v)


def clay_contacts():
    """All Clay contact records found in saved search results (deduped by profile id + searched company)."""
    seen, out = set(), []
    for p in transcripts():
        for line in open(p, encoding="utf-8", errors="replace"):
            if '"contacts"' not in line or "companyIdentifier" not in line: continue
            try: obj = json.loads(line)
            except ValueError: continue
            for s in _strings(obj):
                if '"companyIdentifier"' not in s or not s.lstrip().startswith("{"): continue
                try: data = json.loads(s)
                except ValueError: continue
                for c in data.get("contacts") or []:
                    k = (c.get("profile_id"), c.get("companyIdentifier"))
                    if k in seen or not c.get("url"): continue
                    seen.add(k); out.append(c)
    return out


def run(apply=False):
    contacts = clay_contacts(); print(f"clay_urls: {len(contacts)} saved Clay contact records")
    by_dom = {}
    for c in contacts: by_dom.setdefault(c.get("companyIdentifier", ""), []).append(c)
    comps = {c["domain"] for c in C.read_jsonl(C.WORK / "companies.jsonl")}; done = 0
    for f in sorted((C.WORK / "rounds").glob("*/people.jsonl")):
        rows = C.read_jsonl(f); changed = False
        for r in rows:
            if r.get("li_url") or r["domain"] not in comps: continue
            for c in by_dom.get(r["domain"], []):
                if C.domain_key(c.get("domain", "")) != C.domain_key(r["domain"]):
                    continue                                               # Clay matched another company: skip
                if not C.same_person(r["name"], c["name"]) or not C.li_key(c["url"]): continue
                emp, title, start = c.get("latest_experience_company", ""), c.get("latest_experience_title", ""), c.get("latest_experience_start_date", "")
                print(f"  {f.parent.name}: {r['name']} @ {r['domain']} <- Clay '{c['name']}', {title} at {emp} (since {start})")
                if apply:
                    r.update({"li_url": c["url"], "li_source": "clay", "profile_title": title, "profile_employer": emp,
                              "profile_line": f"{c['name']} - {title} at {emp} ({start} to present)", "profile_snippet": (c.get("location_name") or "")[:300]})
                    changed = True
                done += 1; break
        if apply and changed: C.write_jsonl(f, rows)
    print(f"clay_urls: {done} people {'updated' if apply else 'would be updated (dry run, add --apply)'}")


if __name__ == "__main__": run("--apply" in sys.argv)
