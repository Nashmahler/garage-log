"""Garage Log monthly job: market watch (Perplexity), owner texts to tasks (Grok), owner reports.

Rules, all enforced here in code:
  - Market watch: Perplexity Search finds pages on auction sites, Grok lists the sales it sees with the
    exact words that state each price, and a sale reaches an owner only if that quote appears word for
    word in the search result, the price is in the quote, and the sale is within MARKET_WINDOW_DAYS.
    The link always comes from the search result itself, never from the model.
    No verified sales -> the report says so. Nothing is guessed.
  - An owner text becomes a *proposed* task only if Grok's reading checks out: the car belongs to
    that owner, and the date and time are real and in the future. A person confirms it in the app.
  - Care summaries, due dates and deadlines are computed in code, never by a model.
  - At most one search and one Grok read per car model per month, and one Grok call per text, cached by input.
"""
import hashlib
import json
import os
import re
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import urlparse

import requests

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
OUT = DATA / "generated"
CACHE = DATA / "cache"

MARKET_WINDOW_DAYS = 182  # about 6 months: collector-car prices move slowly
PRICE_MIN, PRICE_MAX = 5_000, 50_000_000
MAX_SALES_PER_CAR = 5
MAX_PERPLEXITY_CALLS = 12
MAX_GROK_CALLS = 20

PERPLEXITY_SEARCH_URL = os.environ.get("PERPLEXITY_SEARCH_URL", "https://api.perplexity.ai/search")
GROK_URL = os.environ.get("GROK_BASE_URL", "https://api.x.ai/v1").rstrip("/") + "/responses"
GROK_MODEL = os.environ.get("GROK_MODEL", "grok-4.7")


def load(name):
    return json.loads((DATA / name).read_text())


def save(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=1, default=str) + "\n")


def slug(text):
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def host(url):
    h = (urlparse(url or "").hostname or "").lower()
    return h[4:] if h.startswith("www.") else h


def norm_url(url):
    p = urlparse((url or "").strip())
    return f"{host(url)}{p.path.rstrip('/')}".lower() if p.scheme in ("http", "https") else ""


def response_text(payload):
    """Text of a Responses-style reply: output_text if present, else the message items' text parts."""
    if isinstance(payload.get("output_text"), str):
        return payload["output_text"]
    parts = []
    for item in payload.get("output", []) or []:
        if item.get("type") == "message":
            for c in item.get("content", []) or []:
                if isinstance(c.get("text"), str):
                    parts.append(c["text"])
    return "".join(parts)


def first_json(text):
    """The first JSON object in text (models sometimes wrap it in prose or ``` fences)."""
    start = text.find("{")
    while start != -1:
        depth = 0
        for i in range(start, len(text)):
            depth += {"{": 1, "}": -1}.get(text[i], 0)
            if depth == 0:
                try:
                    return json.loads(text[start:i + 1])
                except ValueError:
                    break
        start = text.find("{", start + 1)
    raise ValueError("no JSON object in reply")


GROK_TIMEOUT = 180


def post_with_retry(post, url, **kw):
    """One retry on a timeout: thinking models are sometimes slow on a long prompt."""
    try:
        return post(url, **kw)
    except requests.exceptions.Timeout:
        return post(url, **kw)


def raise_with_reason(r):
    """Like raise_for_status, but keeps the API's own explanation (first 300 chars) in the error."""
    if r.status_code >= 400:
        raise RuntimeError(f"HTTP {r.status_code} from {r.url.split('?')[0]}: {r.text[:300].strip()}")


def cached_call(kind, key_obj, call):
    """Call once per distinct input; later runs reuse the saved reply."""
    key = hashlib.sha256(json.dumps(key_obj, sort_keys=True).encode()).hexdigest()[:16]
    path = CACHE / kind / f"{key}.json"
    if path.exists():
        return json.loads(path.read_text()), False
    reply = call()
    save(path, reply)
    return reply, True


# ---------------- market watch ----------------
# Perplexity Search finds pages; Grok reads them and quotes where each price came from;
# code checks every sale against the search results before it can reach an owner.

AUCTION_SITES = ["bringatrailer.com", "carsandbids.com", "rmsothebys.com", "goodingco.com", "mecum.com",
                 "broadarrow.com", "bonhams.com", "classic.com", "hagerty.com", "pcarmarket.com"]

SALES_SCHEMA = {
    "type": "object",
    "properties": {"sales": {"type": "array", "items": {
        "type": "object",
        "properties": {
            "result": {"type": "integer", "description": "number of the search result the sale came from"},
            "price_usd": {"type": "integer"},
            "date": {"type": ["string", "null"], "description": "YYYY-MM-DD sale date if the text gives one"},
            "venue": {"type": "string"},
            "quote": {"type": "string", "description": "the exact words from that result that state the price"},
        },
        "required": ["result", "price_usd", "date", "venue", "quote"]}}},
    "required": ["sales"],
}


def search_body(car, today):
    return {"query": f"{car['year']} {car['model']} sold for", "max_results": 10, "country": "US",
            "max_tokens_per_page": 500, "search_domain_filter": AUCTION_SITES,
            "search_after_date_filter": (today - timedelta(days=MARKET_WINDOW_DAYS)).strftime("%m/%d/%Y")}


def search_sales(car, today, post=requests.post):
    r = post(PERPLEXITY_SEARCH_URL, timeout=60,
             headers={"Authorization": f"Bearer {os.environ['PERPLEXITY_API_KEY']}", "Content-Type": "application/json"},
             json=search_body(car, today))
    raise_with_reason(r)
    return r.json()


def ask_grok_for_sales(car, results, today, post=requests.post):
    listing = "\n\n".join(f"[{i}] {res.get('title', '')}\nURL: {res.get('url', '')}\nDate: {res.get('date')}\n"
                           f"Text: {res.get('snippet', '')}" for i, res in enumerate(results, 1))
    prompt = (f"Today is {today}. Below are search results about sales of a {car['year']} {car['model']}.\n"
              "List every completed sale of that exact year and model with a stated sold price. For each, give the "
              "result number, the price in US dollars, the sale date if stated, the venue, and the exact words from "
              "that result's text that state the price (copy them exactly). Skip asking prices, estimates, bids "
              "that didn't sell, and other years or models. If there are none, return an empty list.\n\n" + listing)
    r = post_with_retry(post, GROK_URL, timeout=GROK_TIMEOUT,
             headers={"Authorization": f"Bearer {os.environ['XAI_API_KEY']}", "Content-Type": "application/json"},
             json={"model": GROK_MODEL, "input": prompt,
                   "text": {"format": {"type": "json_schema", "name": "sales", "schema": SALES_SCHEMA}}})
    raise_with_reason(r)
    return r.json()


def squash(text):
    return re.sub(r"\s+", " ", str(text or "")).strip().lower()


def price_in(quote, price):
    q = squash(quote).replace(" ", "")
    forms = {f"{price:,}", str(price)}
    if price % 1000 == 0:
        forms |= {f"{price // 1000}k", f"{price // 1000},000"}
    if price % 100_000 == 0:
        forms.add(f"{price / 1_000_000:g}m")
    return any(f in q for f in forms)


DATE_IN_TEXT = re.compile(r"\b(\d{1,2})/(\d{1,2})/(\d{2}|\d{4})\b")


def date_in_quote(quote):
    """A sale date written in the quote itself (e.g. 'on 12/22/2026' or '11/23/26'), if any."""
    m = DATE_IN_TEXT.search(quote or "")
    if not m:
        return None
    mo, d, y = (int(x) for x in m.groups())
    try:
        return date(y + 2000 if y < 100 else y, mo, d)
    except ValueError:
        return None


def is_listing_page(url, year=None):
    """A page about one car (not a search, results or index page). With a year, the link must name it,
    so a model-wide page like /marketplace/ford/bronco can't stand in for one car's sale."""
    u = urlparse(url or "")
    if u.query or re.search(r"/(results|search|auctions/?$|listings/?$)", u.path.lower()):
        return False
    return year is None or str(year) in u.path


def verify_sales(results, reading, today, year=None):
    """Keep only sales that pass every check against the search results. Returns (kept, dropped_reasons)."""
    kept, dropped = [], []
    window_start = today - timedelta(days=MARKET_WINDOW_DAYS)
    for s in (reading or {}).get("sales", []) if isinstance(reading, dict) else []:
        try:
            idx, price = int(s.get("result")), int(s.get("price_usd"))
        except (TypeError, ValueError):
            dropped.append(f"bad result number or price: {s}")
            continue
        if not 1 <= idx <= len(results):
            dropped.append(f"result [{idx}] doesn't exist")
            continue
        res = results[idx - 1]
        quote = str(s.get("quote") or "")
        when = date_in_quote(quote) or res.get("date") or s.get("date")
        try:
            sold = when if isinstance(when, date) else date.fromisoformat(str(when)[:10])
        except ValueError:
            sold = None
        if not quote or squash(quote) not in squash(res.get("snippet")):
            dropped.append(f"quote not found word for word in result [{idx}]")
        elif not price_in(quote, price):
            dropped.append(f"price {price:,} isn't in the quote: {quote[:80]}")
        elif not PRICE_MIN <= price <= PRICE_MAX:
            dropped.append(f"price out of range: {price}")
        elif not is_listing_page(res.get("url"), year):
            dropped.append(f"result [{idx}] isn't one {year or ''} car's listing page".replace("  ", " "))
        elif sold is None or not window_start <= sold <= today:
            dropped.append(f"no sale date in the last 6 months ({when})")
        else:
            url = res.get("url", "")
            kept.append({"date": sold.isoformat(), "venue": str(s.get("venue") or host(url))[:60],
                         "price_usd": price, "url": url, "source": host(url), "quote": quote[:200]})
    kept.sort(key=lambda s: s["date"], reverse=True)
    unique, seen = [], set()
    for k in kept:  # the same sale often shows up on two pages
        key = (k["price_usd"], k["source"])
        if key in seen:
            dropped.append(f"duplicate of a sale already listed: ${k['price_usd']:,} on {k['source']}")
            continue
        seen.add(key)
        unique.append(k)
    return unique[:MAX_SALES_PER_CAR], dropped


def market_watch(cars, today, post=requests.post, log=print):
    month = today.strftime("%Y-%m")
    results_out, calls = {}, {"search": 0, "grok": 0}
    for model_key in sorted({f"{c['year']} {c['model']}" for c in cars}):
        car = next(c for c in cars if f"{c['year']} {c['model']}" == model_key)
        failed = False
        try:
            found, fresh = cached_call("perplexity-search", {"model": model_key, "month": month, "search": search_body(car, today)},
                                       lambda: _limited(calls["search"], MAX_PERPLEXITY_CALLS, lambda: search_sales(car, today, post)))
            calls["search"] += fresh
            results = found.get("results", []) or []
            if results:
                payload, fresh = cached_call("grok-sales", {"model": model_key, "results": results},
                                             lambda: _limited(calls["grok"], MAX_GROK_CALLS, lambda: ask_grok_for_sales(car, results, today, post)))
                calls["grok"] += fresh
                sales, dropped = verify_sales(results, first_json(response_text(payload)), today, car['year'])
            else:
                sales, dropped = [], ["search found no pages"]
        except Exception as exc:  # one model failing must not stop the run
            sales, dropped, failed = [], [f"{type(exc).__name__}: {exc}"], True
            log(f"FAILED market watch for {model_key}: {dropped[0]}")
        results_out[model_key] = {"sales": sales, "dropped": dropped, "checked": today.isoformat(), "failed": failed}
        log(f"market {model_key}: {len(sales)} verified, {len(dropped)} dropped")
    return results_out


def _limited(used, cap, call):
    if used >= cap:
        raise RuntimeError(f"call cap of {cap} reached for this run")
    return call()


# ---------------- owner texts -> proposed tasks ----------------

TASK_SCHEMA = {
    "type": "object",
    "properties": {
        "is_request": {"type": "boolean"},
        "car_id": {"type": ["integer", "null"]},
        "date": {"type": ["string", "null"], "description": "YYYY-MM-DD"},
        "time": {"type": ["string", "null"], "description": "24-hour HH:MM"},
        "summary": {"type": "string"},
    },
    "required": ["is_request", "car_id", "date", "time", "summary"],
}


def ask_grok(text, owner_cars, today, post=requests.post):
    cars = "; ".join(f"car_id {c['id']}: {c['year']} {c['model']} ({c['color']})" for c in owner_cars)
    prompt = (f"Today is {today:%A %Y-%m-%d}. A storage client texted the shop: \"{text['text']}\"\n"
              f"Their cars stored with us: {cars}.\n"
              "Is this a request to have a car ready at a time? If yes, give the car_id they mean (null if none "
              "of their cars matches), the date and the time. Use null for anything they didn't say. "
              "'Morning' with no hour is null time.")
    r = post_with_retry(post, GROK_URL, timeout=GROK_TIMEOUT,
             headers={"Authorization": f"Bearer {os.environ['XAI_API_KEY']}", "Content-Type": "application/json"},
             json={"model": GROK_MODEL, "input": prompt,
                   "text": {"format": {"type": "json_schema", "name": "pickup_request", "schema": TASK_SCHEMA}}})
    raise_with_reason(r)
    return r.json()


def check_task(reading, text, owner_cars, now):
    """Returns (status, task_or_reason). status: proposed | not_a_request | needs_review."""
    if not reading.get("is_request"):
        return "not_a_request", "not a pickup request"
    ids = {c["id"] for c in owner_cars}
    if reading.get("car_id") not in ids:
        return "needs_review", "couldn't match the car to one this owner stores with us"
    try:
        when = datetime.combine(date.fromisoformat(str(reading.get("date"))),
                                datetime.strptime(str(reading.get("time")), "%H:%M").time())
    except (TypeError, ValueError):
        return "needs_review", "no clear date and time"
    if when <= now:
        return "needs_review", "that time is in the past"
    if when > now + timedelta(days=60):
        return "needs_review", "more than 60 days out"
    return "proposed", {"car_id": reading["car_id"], "due": when.isoformat(timespec="minutes"),
                        "summary": str(reading.get("summary") or "")[:140]}


def read_texts(texts, cars, now, post=requests.post, log=print):
    out, calls = [], 0
    for t in texts:
        owner_cars = [c for c in cars if c["owner"] == t["owner"]]
        try:
            payload, fresh = cached_call("grok", {"text": t["text"], "owner": t["owner"], "day": now.date().isoformat()},
                                         lambda: _limited(calls, MAX_GROK_CALLS, lambda: ask_grok(t, owner_cars, now.date(), post)))
            calls += fresh
            reading = first_json(response_text(payload))
            status, result = check_task(reading, t, owner_cars, now)
        except Exception as exc:
            status, result = "needs_review", f"couldn't read the text ({type(exc).__name__})"
            log(f"FAILED reading {t['id']}: {exc}")
        entry = {"text_id": t["id"], "owner": t["owner"], "text": t["text"], "status": status}
        entry.update(result if isinstance(result, dict) else {"reason": result})
        out.append(entry)
        log(f"text {t['id']}: {status}")
    return out


# ---------------- monthly owner report (all in code) ----------------

def care_summary(car, checkins):
    mine = [c for c in checkins if c["car_id"] == car["id"] and c["days_ago"] <= 30]
    count = lambda task: sum(1 for c in mine if c["task"] == task)
    volts = [c["volts"] for c in sorted(mine, key=lambda c: c["days_ago"]) if c["task"] == "battery"]
    lines = []
    if count("battery"):
        lines.append(f"Battery checked {count('battery')}x" + (f", last reading {volts[0]}V" if volts else ""))
    if count("start"):
        lines.append(f"Started and run {count('start')}x")
    if count("wash"):
        lines.append(f"Maintenance wash {count('wash')}x")
    photos = sum(1 for c in mine if c.get("photo"))
    return lines, photos


def owner_report(car, checkins, market, today, market_ran=True):
    lines, photos = care_summary(car, checkins)
    first = car["owner"].split()[0]
    body = [f"Hi {first}, here's your {today:%B} report for the {car['year']} {car['model']}:", ""]
    body += [f"✓ {l}" for l in lines] or ["No care logged this month."]
    if photos:
        body.append(f"✓ {photos} photo{'s' if photos != 1 else ''} added to your car's history")
    m = market.get(f"{car['year']} {car['model']}", {})
    body += ["", "Market watch:"]
    if not market_ran:
        body.append("• Not checked yet this month.")
    elif m.get("failed"):
        body.append("• Couldn't check recent sales this month. We'll try again next month.")
    elif m.get("sales"):
        body += [f"• {s['venue']}, {date.fromisoformat(s['date']):%b %-d}: ${s['price_usd']:,} ({s['source']})" for s in m["sales"]]
    else:
        body.append("• No verified public sales of your model in the last 6 months.")
    body += ["", "— Your storage team"]
    return {"car_id": car["id"], "text": "\n".join(body), "sales": m.get("sales", [])}


def run(today=None, now=None, post=requests.post, log=print):
    today = today or date.today()
    now = now or datetime.now()
    cars = load("cars.json")["cars"]
    checkins = load("checkins.json")["checkins"]
    texts = load("owner_texts.json")["texts"]
    keys = os.environ.get("PERPLEXITY_API_KEY") and os.environ.get("XAI_API_KEY")
    market = market_watch(cars, today, post, log) if keys else {}
    if not market:
        log("PERPLEXITY_API_KEY or XAI_API_KEY not set: skipping market watch")
    tasks = read_texts(texts, cars, now, post, log) if os.environ.get("XAI_API_KEY") else []
    if not tasks:
        log("XAI_API_KEY not set (or no texts): skipping owner texts")
    reports = [owner_report(c, checkins, market, today, market_ran=bool(market)) for c in cars]
    save(OUT / "market.json", {"generated": now.isoformat(timespec="minutes"), "models": market})
    save(OUT / "tasks.json", {"generated": now.isoformat(timespec="minutes"), "tasks": tasks})
    save(OUT / "reports.json", {"generated": now.isoformat(timespec="minutes"),
                                "market_ran": bool(market), "reports": reports})
    failures = [k for k, v in market.items() if v.get("failed")] + \
               [t["text_id"] for t in tasks if str(t.get("reason", "")).startswith("couldn't read the text")]
    if failures:
        log(f"{len(failures)} API call(s) failed: {', '.join(failures)}")
    return {"market": market, "tasks": tasks, "reports": reports, "failures": failures}
