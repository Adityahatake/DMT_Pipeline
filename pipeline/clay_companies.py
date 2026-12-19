"""Script-only discovery from saved Clay company-search results (no Apify spend). Parses `search-companies` results saved in the Claude session
transcripts and writes Canadian companies not already known as candidates of a round (source="clay"). Then run scan / prep as usual.
Usage: py pipeline/clay_companies.py <round> [--apply]"""
import sys
import clay_urls
import common as C
import discover


def companies():
    seen, out = set(), []
    for p in clay_urls.transcripts():
        for line in open(p, encoding="utf-8", errors="replace"):
            if '"entityType":"company"' not in line or "searchId" not in line: continue
            try: obj = clay_urls.json.loads(line)
            except ValueError: continue
            for s in clay_urls._strings(obj):
                if '"entityType":"company"' not in s or not s.lstrip().startswith("{"): continue
                try: data = clay_urls.json.loads(s)
                except ValueError: continue
                for c in (data.get("companies") or {}).values():
                    d = C.domain_key(c.get("domain") or c.get("website") or "")
                    if d and d not in seen and c.get("country") == "Canada": seen.add(d); out.append(c)
    return out


def run(round_name, apply=False):
    known = discover.known_domains(); rd = C.round_dir(round_name); new = []
    for c in companies():
        d = C.domain_key(c.get("domain") or c.get("website") or "")
        if d in known or discover.is_skipped(d, known): continue
        loc = [x.strip() for x in (c.get("locality") or "").split(",")]
        new.append({"domain": d, "title": c.get("name", ""), "website": "https://" + d, "city": loc[0] if loc and loc[0] else None, "state": loc[1] if len(loc) > 1 else None,
                    "category": c.get("industry", ""), "country_code": "CA", "source": "clay"})
    print(f"clay_companies: {len(new)} new Canadian domains {'-> ' + str(rd / 'candidates.jsonl') if apply else '(dry run, add --apply)'}")
    if apply: C.append_jsonl(rd / "candidates.jsonl", new)


if __name__ == "__main__": run(sys.argv[1], "--apply" in sys.argv)
