"""Free site reading: polite threaded fetch, per-result cache (reruns resume), and the source registry that backs [VERIFIED] quotes."""
import hashlib, html, json, re, ssl, threading, time, urllib.request
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urljoin, urlparse

import common as C

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126 Safari/537.36"
_ctx = ssl._create_unverified_context()      # public pages only; a broken certificate must not hide a real company
_hosts, _hl = {}, threading.Lock()
EMAIL_RX = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")


def _sem(host):
    with _hl:
        if host not in _hosts: _hosts[host] = threading.Semaphore(C.cfg()["scan"]["per_host_limit"])
        return _hosts[host]


def page_path(url, kind="pages"):
    return C.WORK / "cache" / kind / (hashlib.sha1(url.encode("utf-8")).hexdigest() + ".json")


def html_text(h):
    h = re.sub(r"(?is)<(script|style|noscript|svg).*?</\1>", " ", h)
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", h)).split())


def html_links(h, base):
    out = {}
    for u, t in re.findall(r'(?is)<a[^>]+href=["\']([^"\']+)["\'][^>]*>(.*?)</a>', h):
        if u.startswith(("mailto:", "tel:", "javascript:", "#")): continue
        out.setdefault(urljoin(base, u.split("#")[0]), html_text(t)[:120])
    return out


def _fetch(url):
    sc = C.cfg()["scan"]
    host = urlparse(url).netloc
    with _sem(host):
        try:
            q = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "en-CA,en;q=0.9,fr-CA;q=0.8,fr;q=0.7"})
            with urllib.request.urlopen(q, timeout=sc["timeout_s"], context=_ctx) as r:
                ctype = r.headers.get("content-type") or "text/html"
                if "html" not in ctype and "text" not in ctype: return {"url": url, "final": r.geturl(), "status": r.status, "text": "", "links": {}, "emails": []}
                b, t0 = b"", time.time()
                while len(b) < sc["max_bytes"] and time.time() - t0 < sc["timeout_s"] + 4:
                    c = r.read1(65536)
                    if not c: break
                    b += c
                raw = b.decode(r.headers.get_content_charset() or "utf-8", "ignore")
                emails = sorted({e.lower() for e in EMAIL_RX.findall(raw) if not e.lower().endswith((".png", ".jpg", ".webp", ".gif", ".svg"))})
                return {"url": url, "final": r.geturl(), "status": r.status, "text": html_text(raw), "links": html_links(raw, r.geturl()), "emails": emails}
        except Exception as e:
            return {"url": url, "final": "", "status": 0, "text": "", "links": {}, "emails": [], "error": type(e).__name__}


def get_page(url, fresh=False, kind=None):
    """Fetch (or read from cache). fresh=True bypasses the cache and stores under 'qc' so SOP 03 re-reads primary sources itself."""
    kind = kind or ("qc" if fresh else "pages")
    p = page_path(url, kind)
    if p.exists() and not fresh:
        return json.loads(p.read_text(encoding="utf-8"))
    d = _fetch(url)
    for wait in (3, 8, 15) if fresh else ():                       # an independent re-read must not fail just because the network blinked
        if d["status"] and d.get("text"): break
        time.sleep(wait); d = _fetch(url)
    d["fetched"] = int(time.time())
    if d["status"]: C.atomic_write(p, json.dumps(d, ensure_ascii=False))
    return d


def fetch_many(urls, fresh=False, threads=None):
    threads = threads or C.cfg()["scan"]["threads"]
    with ThreadPoolExecutor(threads) as ex: return list(ex.map(lambda u: get_page(u, fresh=fresh), urls))


def home(domain, fresh=False):
    d = get_page("https://" + domain, fresh)
    return d if d["status"] else get_page("http://www." + domain, fresh)


def pick_pages(base_url, links, limit=None):
    """Up to `limit` same-site pages ranked by the config priority groups (services, projects, about/team, contact/legal, careers)."""
    sc = C.cfg()["scan"]; limit = limit or sc["max_pages"] - 1
    base = C.domain_key(base_url)
    ranked = []
    for u, t in links.items():
        if C.domain_key(u) != base or re.search(r"\.(jpg|jpeg|png|webp|gif|pdf|zip|mp4|svg)(\?|$)", u, re.I): continue
        s = (urlparse(u).path + " " + t).casefold()
        grp = next((i for i, g in enumerate(sc["page_priority"]) if any(k in s for k in g)), None)
        if grp is not None: ranked.append((grp, len(u), u))
    return [u for _, _, u in sorted(ranked)][:limit]


# ---------------- source registry (backs [VERIFIED] quotes) ----------------
_SNIP = lambda: C.WORK / "cache" / "snippets.jsonl"


def register_snippet(url, text):
    if url and text: C.append_jsonl(_SNIP(), [{"url": url, "text": text}])


def source_text(url):
    """All saved text for a URL: cached pages (normal and QC re-fetches) and saved search snippets."""
    out = []
    key = url.rstrip("/")
    for kind in ("pages", "qc"):
        for v in (url, key, key + "/"):                       # a trailing slash must not hide a saved page
            p = page_path(v, kind)
            if p.exists():
                try: out.append(json.loads(p.read_text(encoding="utf-8")).get("text", "")); break
                except ValueError: continue                  # a half-written cache file is treated as not saved (never as evidence)
    out += [r["text"] for r in C.read_jsonl(_SNIP()) if r["url"].rstrip("/") == key]
    return "\n".join(out)


def quote_verified(url, quote):
    """True only when the quote really appears in text we saved for that exact URL (zero fabricated citations)."""
    return bool(url) and C.quote_in(quote, source_text(url))
