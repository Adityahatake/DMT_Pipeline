"""Add people found by the Clay people search (connector) to a round. Input: JSON list of {domain, name, title, location} copied from the saved Clay result.
The person has NO LinkedIn URL here: the normal `owners --stage tavily/google` lookup attaches one from search results (a URL is never typed)."""
import json
import sys
import common as C
import owners
import prep


def add(round_name, path):
    rd = C.round_dir(round_name); f = rd / "people.jsonl"; rows = C.read_jsonl(f); comps = {c["domain"]: c for c in C.read_jsonl(C.WORK / "companies.jsonl")}; n = 0
    for x in json.loads(open(path, encoding="utf-8").read()):
        c = comps.get(x["domain"]); name = prep.clean_name(x["name"])
        if not c or any(r["domain"] == x["domain"] and C.same_person(r["name"], name) for r in rows): continue
        rows.append(owners._mk(c, name=name, title=x["title"], source="clay", li_url="", li_source="", email="", email_basis="", email_provider_status="", location=x.get("location", ""),
                               pid=C.get_id("person", f"{x['domain']}|{C.person_key(name)}", "P"), profile_line=f"{name} - {x['title']} (Clay people search, current role)", verify_tried=False)); n += 1
    C.write_jsonl(f, rows); print(f"clay_add: +{n} people in {rd / 'people.jsonl'}")


if __name__ == "__main__": add(sys.argv[1], sys.argv[2])
