"""Shared services: .env + config, atomic files and locks, spend ledgers (Apify, Tavily), Google Sheets, matching rules.
No industry-specific value is hard-coded here: it all comes from config/dtm.toml."""
import base64, csv, json, os, re, threading, time, tomllib, unicodedata, urllib.error, urllib.parse, urllib.request
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _load_dotenv():
    f = ROOT / ".env"
    if not f.exists(): return
    for line in f.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line: continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


_load_dotenv()


def _work_dir():
    w = Path(os.environ.get("DMT_WORKDIR") or os.environ.get("VFX_WORKDIR") or "data")   # VFX_WORKDIR kept: the shared .env still names it
    return w if w.is_absolute() else ROOT / w


WORK = _work_dir()
WORK.mkdir(parents=True, exist_ok=True)

_cfg = None


def cfg():
    global _cfg
    if _cfg is None: _cfg = tomllib.loads((ROOT / "config" / "dtm.toml").read_text(encoding="utf-8"))
    return _cfg


def env(name, default=""):
    return os.environ.get(name, default)


# ---------------- files, locks ----------------
@contextmanager
def file_lock(path, timeout=30):
    lock = str(path) + ".lock"; t0 = time.time()
    while True:
        try:
            os.close(os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)); break
        except (FileExistsError, PermissionError):
            try:
                if time.time() - os.path.getmtime(lock) > 60: os.remove(lock); continue   # stale lock from a crashed run
            except OSError: pass
            if time.time() - t0 > timeout: raise TimeoutError(f"lock busy: {lock}")
            time.sleep(0.05)
    try: yield
    finally:
        try: os.remove(lock)
        except OSError: pass


def atomic_write(path, text):
    path = Path(path); path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + f".tmp{os.getpid()}{threading.get_ident()}")
    tmp.write_text(text, encoding="utf-8", newline="\n")
    for i in range(12):                                   # OneDrive/AV can hold the target for a moment on Windows
        try: os.replace(tmp, path); return
        except PermissionError:
            if i == 11: raise
            time.sleep(0.5 * (i + 1))


def read_jsonl(path):
    p = Path(path)
    if not p.exists(): return []
    out = []
    for l in p.read_text(encoding="utf-8").split("\n"):
        if not l.strip(): continue
        try: out.append(json.loads(l))
        except ValueError: print(f"warning: skipped a damaged line in {p.name} (partial write)")   # never treated as data
    return out


def write_jsonl(path, rows):
    atomic_write(path, "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))


def append_jsonl(path, rows):
    p = Path(path); p.parent.mkdir(parents=True, exist_ok=True)
    with file_lock(p), open(p, "a", encoding="utf-8", newline="\n") as f:
        for r in rows: f.write(json.dumps(r, ensure_ascii=False) + "\n")


def read_csv(path):
    p = Path(path)
    if not p.exists(): return []
    with open(p, encoding="utf-8-sig", newline="") as f: return list(csv.DictReader(f))


def write_csv(path, rows, columns):
    import io
    b = io.StringIO(); w = csv.DictWriter(b, fieldnames=columns, extrasaction="ignore", lineterminator="\n"); w.writeheader()
    for r in rows: w.writerow({c: r.get(c, "") for c in columns})
    atomic_write(path, b.getvalue())


def round_dir(name):
    d = WORK / "rounds" / name; d.mkdir(parents=True, exist_ok=True); return d


# ---------------- persistent IDs (stable across reruns) ----------------
def get_id(kind, key, prefix):
    """Return the existing ID for (kind, key) or allocate the next DTM-... number."""
    f = WORK / "ids.json"
    with file_lock(f):
        d = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
        m = d.setdefault(kind, {})
        if key not in m: m[key] = f"{prefix}-{len(m) + 1:03d}"
        atomic_write(f, json.dumps(d, indent=1)); return m[key]


# ---------------- matching rules ----------------
def strip_accents(s):
    """Drop accents on Latin letters only; non-Latin scripts are kept intact."""
    out = []
    for ch in unicodedata.normalize("NFC", s or ""):
        d = unicodedata.normalize("NFKD", ch)
        out.append("".join(c for c in d if not unicodedata.combining(c)) if d and d[0].isascii() else ch)
    return "".join(out)


def tokens(s):
    return [t for t in re.sub(r"[^\w]+", " ", strip_accents(s).casefold().replace("_", " ")).split() if t]


def norm_company(s, common=None):
    """Case/accent-insensitive company key without legal suffixes. If nothing is left, keep the full name."""
    common = set(common if common is not None else cfg()["matching"]["common_words"])
    toks = tokens(s); kept = [t for t in toks if t not in common]
    return " ".join(kept or toks)


def domain_key(url):
    u = (url or "").strip().lower()
    u = re.sub(r"^[a-z]+://", "", u).split("/")[0].split("?")[0].split("#")[0].split(":")[0]
    return u[4:] if u.startswith("www.") else u


def li_key(url):
    """Decoded, lower-case part after /in/, without query string or trailing slash ('' when not a personal profile)."""
    u = urllib.parse.unquote((url or "").strip()).casefold()
    if "linkedin.com/in/" not in u: return ""
    return u.split("/in/", 1)[1].split("?")[0].split("#")[0].strip("/").split("/")[0]


def is_personal_li(url):
    return bool(li_key(url))


def person_key(name):
    return " ".join(tokens(name))


def same_person(a, b):
    ta, tb = tokens(a), tokens(b)
    return bool(ta and tb) and (ta == tb or (len(ta) > 1 and len(tb) > 1 and ta[0] == tb[0] and ta[-1] == tb[-1]))


def is_canada(country):
    """Exact country test (never a substring): 'Toronto, Ontario, Canada' passes, 'Canadian Tire Indiana' does not."""
    parts = [p.strip() for p in re.split(r"[,;/|]", re.sub(r"\(.*?\)", "", country or "")) if p.strip()]
    return bool(parts) and strip_accents(parts[-1]).casefold() in set(cfg()["geo"]["country_names"])


def qnorm(s):
    """Normal form used to check that a quoted sentence really appears in a saved source."""
    s = strip_accents(s or "").casefold().replace(" ", " ")
    return " ".join(re.sub(r"[^\w]+", " ", s).split())


def quote_in(quote, source_text, min_len=20):
    q = qnorm(quote)
    return len(q) >= min_len and q in qnorm(source_text)


def snippets(text, rx, before=100, after=100, limit=6):
    out, last = [], -10**9
    for m in re.finditer(rx, text or ""):
        if m.start() - last < 60: continue
        out.append(text[max(0, m.start() - before):m.end() + after].strip()); last = m.start()
        if len(out) >= limit: break
    return out


# ---------------- spend ledgers ----------------
class BudgetError(RuntimeError): pass


def _cap(env_name, cfg_value, as_type):
    raw = env(env_name)
    cf = as_type(cfg_value)
    try: return min(as_type(raw), cf) if raw else cf
    except ValueError: return cf


def apify_cap():    return _cap("APIFY_BUDGET_USD", cfg()["budget"]["apify_usd"], float)
def tavily_cap():   return _cap("TAVILY_CREDIT_CAP", cfg()["budget"]["tavily_credits"], int)


def _ledger_path(): return WORK / "spend_ledger.json"


def spend_entries():
    f = _ledger_path()
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else []


def spent_total():
    """Finished runs count their real cost; runs not yet finished count their reserved ceiling."""
    return round(sum((e["usd"] if e.get("usd") is not None else e.get("reserved", 0)) for e in spend_entries()), 4)


def reserve_spend(actor, run_id, ceiling):
    f = _ledger_path()
    with file_lock(f):
        led = spend_entries()
        room = apify_cap() - sum((e["usd"] if e.get("usd") is not None else e.get("reserved", 0)) for e in led)
        if ceiling > room + 1e-9: raise BudgetError(f"Apify budget: run ceiling ${ceiling:.4f} exceeds room ${room:.4f} (cap ${apify_cap()})")
        led.append({"t": int(time.time()), "actor": actor, "run": run_id, "usd": None, "reserved": ceiling, "items": None})
        atomic_write(f, json.dumps(led, indent=1))


def finish_spend(run_id, usd, items):
    f = _ledger_path()
    with file_lock(f):
        led = spend_entries()
        for e in led:
            if e["run"] == run_id: e["usd"] = usd or 0.0; e["items"] = items
        atomic_write(f, json.dumps(led, indent=1))


def apify_room():
    return round(apify_cap() - spent_total(), 4)


def tavily_used():
    f = WORK / "tavily_ledger.txt"
    return f.read_text().count("\n") if f.exists() else 0


def tavily_take(n=1, step_cap=None):
    """Reserve n credits. False (nothing written) once the global cap or the step cap would be passed."""
    f = WORK / "tavily_ledger.txt"
    with file_lock(f):
        used = tavily_used()
        if used + n > tavily_cap(): return False
        if step_cap is not None and _step_used.get("n", 0) + n > step_cap: return False
        with open(f, "a") as fh: fh.write("1\n" * n)
        _step_used["n"] = _step_used.get("n", 0) + n
        return True


_step_used = {}


def reset_step_counter(): _step_used.clear()


# ---------------- http ----------------
def http(method, url, headers=None, body=None, timeout=60):
    data = None if body is None else (body if isinstance(body, bytes) else json.dumps(body).encode())
    req = urllib.request.Request(url, data=data, method=method, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r: return json.loads(r.read().decode("utf-8", "ignore") or "null")
    except urllib.error.HTTPError as e:
        if e.code == 400:                                    # show the service's own reason (never headers/keys)
            try: print("HTTP 400 body:", e.read().decode("utf-8", "ignore")[:400])
            except Exception: pass
        raise


def http_retry(method, url, headers=None, body=None, tries=6, wait=6, timeout=60):
    for i in range(tries):
        try: return http(method, url, headers, body, timeout)
        except urllib.error.HTTPError as e:
            if e.code in (400, 401, 402, 403, 404): raise
            if i == tries - 1: raise
            time.sleep(wait)
        except Exception:
            if i == tries - 1: raise
            time.sleep(wait)


# ---------------- Apify ----------------
def apify_tokens():
    pool = [env("APIFY_TOKEN")] + [k.strip() for k in env("APIFY_TOKEN_POOL").replace("\n", ",").replace(" ", ",").split(",")]
    return list(dict.fromkeys(t for t in pool if t))


def apify_balance(token):
    try:
        d = http("GET", "https://api.apify.com/v2/users/me/limits", {"Authorization": "Bearer " + token}, timeout=25)["data"]
        return d["limits"]["maxMonthlyUsageUsd"] - d["current"]["monthlyUsageUsd"]
    except Exception: return None


def best_token(need=0.5):
    live = sorted(((apify_balance(t), t) for t in apify_tokens()), key=lambda x: -(x[0] or -1))
    live = [(b, t) for b, t in live if b is not None and b >= need]
    if not live: raise BudgetError("no Apify key with enough credit")
    return live[0][1], live[0][0]


def apify_run(actor, inp, max_charge, wait=600, token=None):
    """Start an actor with a hard per-run ceiling, SAVE the run id before polling (a network drop never means paying twice),
    poll, read the dataset, and book the real cost. Returns (status, items, run_id)."""
    if max_charge is None or max_charge <= 0: raise BudgetError("paid runs need a positive --cap")
    if max_charge > apify_room() + 1e-9: raise BudgetError(f"cap ${max_charge} exceeds remaining Apify room ${apify_room()}")   # refuse BEFORE any network call
    tok = token or best_token(max_charge)[0]
    h = {"Authorization": f"Bearer {tok}", "Content-Type": "application/json"}
    run = http("POST", f"https://api.apify.com/v2/acts/{actor}/runs?maxTotalChargeUsd={max_charge:.4f}", h, inp)["data"]
    reserve_spend(actor, run["id"], max_charge)
    append_jsonl(WORK / "apify_runs.jsonl", [{"run": run["id"], "actor": actor, "dataset": run.get("defaultDatasetId"), "t": int(time.time()), "key": tok[-6:]}])
    return _collect(run["id"], actor, h, wait)


def _collect(run_id, actor, h, wait):
    t0 = time.time(); d = {}
    while time.time() - t0 < wait:
        d = http_retry("GET", f"https://api.apify.com/v2/actor-runs/{run_id}", h)["data"]
        if d["status"] in ("SUCCEEDED", "FAILED", "ABORTED", "TIMED-OUT"): break
        time.sleep(5)
    else:
        try: http("POST", f"https://api.apify.com/v2/actor-runs/{run_id}/abort", h, b"", timeout=30)
        except Exception: pass
    items, off = [], 0
    while True:
        chunk = http_retry("GET", f"https://api.apify.com/v2/datasets/{d['defaultDatasetId']}/items?clean=true&offset={off}&limit=1000", h, timeout=90)
        items += chunk
        if len(chunk) < 1000: break
        off += 1000
    try: d = http("GET", f"https://api.apify.com/v2/actor-runs/{run_id}", h)["data"]
    except Exception: pass
    finish_spend(run_id, d.get("usageTotalUsd"), len(items))
    return d.get("status"), items, run_id


def apify_recover(run_id, token=None):
    """Re-read a run whose polling was interrupted instead of paying again."""
    """A run belongs to the account of the key that started it: try the recorded key first, then every key until one owns the run."""
    rec = next((r for r in read_jsonl(WORK / "apify_runs.jsonl") if r["run"] == run_id), {})
    toks = [token] if token else sorted(apify_tokens(), key=lambda t: not t.endswith(rec.get("key", "\0")))
    for t in toks:
        try: return _collect(run_id, "recovered", {"Authorization": f"Bearer {t}"}, 60)
        except urllib.error.HTTPError as e:
            if e.code not in (401, 403, 404): raise
    raise BudgetError("no configured key owns that run")


# ---------------- Tavily ----------------
_dead, _lock, _ki = set(), threading.Lock(), [0]


def tavily_keys():
    return [k.strip() for k in env("TAVILY_API_KEYS").replace("\n", ",").split(",") if k.strip()]


def tavily_call(query, domains=None, depth="basic", max_results=6, step_cap=None):
    """The ONLY path to Tavily. 1 credit (basic) or 2 (advanced), logged before the call, refused past the cap."""
    cost = 2 if depth == "advanced" else 1
    if not tavily_take(cost, step_cap): raise BudgetError("Tavily credit cap reached")
    keys = tavily_keys()
    body = {"query": query, "search_depth": depth, "max_results": max_results}
    if domains: body["include_domains"] = domains
    for _ in range(max(2, len(keys) * 2)):
        with _lock:
            live = [k for k in keys if k not in _dead]
            if not live: raise RuntimeError("no live Tavily keys")
            k = live[_ki[0] % len(live)]; _ki[0] += 1
        try: return http("POST", "https://api.tavily.com/search", {"Authorization": f"Bearer {k}", "Content-Type": "application/json"}, body).get("results", [])
        except urllib.error.HTTPError as e:
            if e.code in (401, 403, 432): _dead.add(k)
            elif e.code == 429: time.sleep(5)
            else: time.sleep(2)
        except Exception: time.sleep(2)
    return []


# ---------------- Google Sheets ----------------
def sheets_token(scope="https://www.googleapis.com/auth/spreadsheets"):
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import padding
    b = lambda v: base64.urlsafe_b64encode(v).rstrip(b"=").decode()
    c = json.loads(cred_path().read_text(encoding="utf-8")); now = int(time.time())
    hd = b(json.dumps({"alg": "RS256", "typ": "JWT"}, separators=(",", ":")).encode())
    pl = b(json.dumps({"iss": c["client_email"], "scope": scope, "aud": c["token_uri"], "iat": now, "exp": now + 3600}, separators=(",", ":")).encode())
    sig = serialization.load_pem_private_key(c["private_key"].encode(), password=None).sign(f"{hd}.{pl}".encode(), padding.PKCS1v15(), hashes.SHA256())
    req = urllib.request.Request(c["token_uri"], data=urllib.parse.urlencode({"grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer", "assertion": f"{hd}.{pl}.{b(sig)}"}).encode(), method="POST")
    return json.load(urllib.request.urlopen(req, timeout=30))["access_token"]


def sheets(method, path, payload=None, token=None):
    token = token or sheets_token()
    return http(method, f"https://sheets.googleapis.com/v4/spreadsheets/{env('GOOGLE_SHEET_ID')}{path}", {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}, payload, timeout=90)


def quote_tab(tab): return "'" + tab.replace("'", "''") + "'"


def read_column_range(tab, token=None):
    """Whole tab by name (never a fixed last row). Rows are padded: the API drops trailing empty cells."""
    vals = sheets("GET", "/values/" + urllib.parse.quote(quote_tab(tab)), token=token).get("values", [])
    if not vals: return [], []
    hdr = vals[0]
    return hdr, [dict(zip(hdr, r + [""] * (len(hdr) - len(r)))) for r in vals[1:]]


def tab_titles(token=None):
    return [s["properties"]["title"] for s in sheets("GET", "?fields=sheets.properties.title", token=token)["sheets"]]


def cred_path():
    p = Path(env("GOOGLE_APPLICATION_CREDENTIALS"))
    return p if p.is_absolute() else ROOT / p
