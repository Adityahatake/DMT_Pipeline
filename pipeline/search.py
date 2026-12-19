"""Search sources: Tavily, and the three Apify actors (Google Maps, Google search, leads finder).
Every result's text is saved to the source registry, so a [VERIFIED] quote can later be checked against what was really retrieved."""
import hashlib, json

import common as C
import web


def tavily_search(query, domains=None, depth="basic", step_cap=None):
    res = C.tavily_call(query, domains, depth, step_cap=step_cap)
    C.atomic_write(C.WORK / "cache" / "search" / (hashlib.sha1((query + str(domains) + depth).encode("utf-8")).hexdigest() + ".json"),
                   json.dumps({"query": query, "domains": domains, "results": res}, ensure_ascii=False))
    for r in res: web.register_snippet(r.get("url", ""), f"{r.get('title', '')} {r.get('content', '')}".strip())
    return res


# ---- Google Maps (Apify) ----
def maps_cost(n_queries):
    d = C.cfg()["discover"]; return round(n_queries * d["max_places_per_search"] * d["maps_usd_per_place"], 4)


def maps_search(queries, cap, language="en"):
    d = C.cfg()["discover"]
    inp = {"searchStringsArray": queries, "maxCrawledPlacesPerSearch": d["max_places_per_search"], "language": language, "skipClosedPlaces": True, "countryCode": "ca"}
    return C.apify_run(d["maps_actor"], inp, cap)


# ---- Google search (Apify) ----
def google_cost(n_queries): return round(n_queries * C.cfg()["owners"]["google_usd_per_query"], 4)


def google_search(queries, cap):
    o = C.cfg()["owners"]
    status, items, run = C.apify_run(o["google_actor"], {"queries": "\n".join(queries), "maxPagesPerQuery": 1, "countryCode": "ca"}, cap)
    out = []
    for it in items:
        q = (it.get("searchQuery") or {}).get("term", "")
        for r in it.get("organicResults") or []:
            out.append({"query": q, "url": r.get("url", ""), "title": r.get("title", ""), "text": r.get("description", "")})
            web.register_snippet(r.get("url", ""), f"{r.get('title', '')} {r.get('description', '')}".strip())
    return status, out, run


# ---- lead finder (Apify) ----
def leads_cost(n_leads): return round(n_leads * C.cfg()["owners"]["leads_usd_per_lead"], 4)


def leads_find(domains, titles, max_result, cap):
    o = C.cfg()["owners"]
    inp = {"company_domains": domains, "contact_job_titles": titles, "max_result": max_result, "company_num_employees_range": o["leads_employee_ranges"]}
    return C.apify_run(o["leads_actor"], inp, cap)


def norm_lead(item):
    """Map one lead-finder item to our fields using config field names. Blank when the actor did not return a field."""
    f = C.cfg()["owners"]["leads_fields"]
    g = lambda k: (item.get(f[k]) or "").strip() if isinstance(item.get(f[k]), str) else (item.get(f[k]) or "")
    return {"first": g("first"), "last": g("last"), "name": f"{g('first')} {g('last')}".strip(), "title": g("title"), "email": str(g("email")).lower(),
            "email_status": str(g("email_status")).lower(), "li_url": g("linkedin"), "country": g("country"), "city": g("city"), "domain": C.domain_key(str(g("company_domain")))}
