import json
from datetime import date, datetime

import pytest

from garage import core

TODAY = date(2026, 12, 22)
NOW = datetime(2026, 12, 22, 17, 0)
CAR = {"id": 1, "year": 2022, "model": "Porsche 911 GT3", "color": "Shark Blue", "owner": "James R."}


RESULTS = [
    {"title": "2022 Porsche 911 GT3 6-Speed", "url": "https://bringatrailer.com/listing/2022-porsche-911-gt3-42/",
     "date": "2026-12-10", "snippet": "Sold for $231,000 on 12/10/26. Shark Blue over black, 6-speed manual."},
    {"title": "GT3 Touring", "url": "https://carsandbids.com/auctions/abc/2022-porsche-911-gt3",
     "date": "2026-05-01", "snippet": "Sold for $219,500 to a buyer in Texas."},
    {"title": "GT3 no date", "url": "https://classic.com/x", "date": None, "snippet": "Bid to $250k, reserve not met."},
]
SALE = {"result": 1, "price_usd": 231000, "date": "2026-12-10", "venue": "Bring a Trailer", "quote": "Sold for $231,000"}


def test_sale_quoted_word_for_word_is_kept_with_the_search_results_link():
    kept, dropped = core.verify_sales(RESULTS, {"sales": [SALE]}, TODAY)
    assert kept[0]["price_usd"] == 231000 and kept[0]["url"] == RESULTS[0]["url"] and not dropped
    assert kept[0]["source"] == "bringatrailer.com"


@pytest.mark.parametrize("change,reason", [
    ({"quote": "Sold for $251,000"}, "not found word for word"),       # made-up quote
    ({"price_usd": 251000}, "isn't in the quote"),                      # price doesn't match the quote
    ({"result": 9}, "doesn't exist"),                                   # points at a result that isn't there
    ({"result": 2, "quote": "Sold for $219,500", "price_usd": 219500}, "last 6 months"),  # too old
    ({"result": "first"}, "bad result number"),
    ({"price_usd": 120, "quote": "Sold for $231,000"}, "isn't in the quote"),
])
def test_sales_failing_any_check_are_dropped(change, reason):
    kept, dropped = core.verify_sales(RESULTS, {"sales": [{**SALE, **change}]}, TODAY)
    assert kept == [] and reason in dropped[0]


def test_quote_check_ignores_spacing_and_case():
    kept, _ = core.verify_sales(RESULTS, {"sales": [{**SALE, "quote": "sold  for $231,000"}]}, TODAY)
    assert len(kept) == 1


@pytest.mark.parametrize("quote,price,ok", [
    ("Sold for $231,000", 231000, True), ("sold for $231k", 231000, True),
    ("hammer price $1.2M", 1200000, True), ("Sold for $231,000", 213000, False),
])
def test_price_must_be_in_the_quote(quote, price, ok):
    assert core.price_in(quote, price) is ok


def test_keeps_newest_five():
    ds = (1, 3, 5, 7, 9, 12, 15)
    results = [{"title": "t", "url": f"https://bringatrailer.com/l/{d}", "date": f"2026-12-{d:02d}",
                "snippet": f"Sold for ${200000 + d:,}"} for d in ds]
    reading = {"sales": [{"result": i + 1, "price_usd": 200000 + d, "date": None, "venue": "BaT",
                          "quote": f"Sold for ${200000 + d:,}"} for i, d in enumerate(ds)]}
    kept, _ = core.verify_sales(results, reading, TODAY)
    assert [s["date"] for s in kept] == ["2026-12-15", "2026-12-12", "2026-12-09", "2026-12-07", "2026-12-05"]


CARS = [{"id": 8, "year": 1966, "model": "Ford Bronco", "color": "Sage Green", "owner": "Nina L."}]
TEXT = {"id": "t1", "owner": "Nina L.", "text": "Bronco ready Saturday around 10?"}


@pytest.mark.parametrize("reading,status", [
    ({"is_request": True, "car_id": 8, "date": "2026-12-26", "time": "10:00", "summary": "Bronco Sat 10am"}, "proposed"),
    ({"is_request": False, "car_id": None, "date": None, "time": None, "summary": "thanks"}, "not_a_request"),
    ({"is_request": True, "car_id": 3, "date": "2026-12-26", "time": "10:00", "summary": "x"}, "needs_review"),
    ({"is_request": True, "car_id": 8, "date": "2026-12-26", "time": None, "summary": "x"}, "needs_review"),
    ({"is_request": True, "car_id": 8, "date": "2026-12-20", "time": "10:00", "summary": "x"}, "needs_review"),
    ({"is_request": True, "car_id": 8, "date": "2026-12-26", "time": "25:00", "summary": "x"}, "needs_review"),
])
def test_grok_reading_is_checked_in_code(reading, status):
    assert core.check_task(reading, TEXT, CARS, NOW)[0] == status


def test_proposed_task_keeps_the_deadline():
    status, task = core.check_task({"is_request": True, "car_id": 8, "date": "2026-12-26", "time": "10:00",
                                    "summary": "Bronco Sat"}, TEXT, CARS, NOW)
    assert task["due"] == "2026-12-26T10:00"


class FakePost:
    def __init__(self, payload):
        self.payload, self.calls = payload, 0

    def __call__(self, url, **kw):
        self.calls += 1
        url_ = url
        payload = self.payload

        class R:
            status_code, url, text = 200, url_, ""
            def json(self): return payload
        return R()


def test_one_search_and_one_read_per_model_per_month_then_cached(tmp_path, monkeypatch):
    monkeypatch.setattr(core, "CACHE", tmp_path)
    monkeypatch.setenv("PERPLEXITY_API_KEY", "test")
    monkeypatch.setenv("XAI_API_KEY", "test")
    grok = {"output": [{"type": "message", "content": [{"type": "output_text", "text": json.dumps({"sales": [SALE]})}]}]}
    calls = []

    def post(url, **kw):
        calls.append(url)
        payload = {"results": RESULTS} if url.endswith("/search") else grok

        class R:
            status_code, text = 200, ""
            def json(self): return payload
        R.url = url
        return R()
    cars = [CAR, {**CAR, "id": 2, "owner": "Someone"}]  # same model twice
    first = core.market_watch(cars, TODAY, post, log=lambda *_: None)
    core.market_watch(cars, TODAY, post, log=lambda *_: None)
    assert len(calls) == 2  # one search + one Grok read, then cached
    assert first["2022 Porsche 911 GT3"]["sales"][0]["price_usd"] == 231000


def test_grok_reply_flows_through_to_a_proposed_task(tmp_path, monkeypatch):
    monkeypatch.setattr(core, "CACHE", tmp_path)
    monkeypatch.setenv("XAI_API_KEY", "test")
    reading = {"is_request": True, "car_id": 8, "date": "2026-12-26", "time": "10:00", "summary": "Bronco Sat 10am"}
    post = FakePost({"output": [{"type": "message", "content": [{"type": "output_text", "text": json.dumps(reading)}]}]})
    tasks = core.read_texts([TEXT], CARS, NOW, post, log=lambda *_: None)
    assert tasks[0]["status"] == "proposed" and tasks[0]["due"] == "2026-12-26T10:00"


def test_api_failure_is_logged_not_fatal(tmp_path, monkeypatch):
    monkeypatch.setattr(core, "CACHE", tmp_path)
    monkeypatch.setenv("XAI_API_KEY", "test")
    def boom(*a, **k): raise ConnectionError("down")
    tasks = core.read_texts([TEXT], CARS, NOW, boom, log=lambda *_: None)
    assert tasks[0]["status"] == "needs_review"


def test_report_is_built_in_code_and_never_invents_sales():
    checkins = [{"car_id": 1, "task": "battery", "days_ago": 3, "volts": 12.7, "photo": False},
                {"car_id": 1, "task": "start", "days_ago": 5, "minutes": 15, "photo": True}]
    with_sale = core.owner_report(CAR, checkins, {"2022 Porsche 911 GT3": {"sales": [
        {"date": "2026-12-10", "venue": "Bring a Trailer", "price_usd": 231000, "source": "bringatrailer.com"}]}}, TODAY)
    assert "Battery checked 1x, last reading 12.7V" in with_sale["text"] and "$231,000 (bringatrailer.com)" in with_sale["text"]
    none = core.owner_report(CAR, checkins, {"2022 Porsche 911 GT3": {"sales": []}}, TODAY)
    assert "No verified public sales" in none["text"]
    not_run = core.owner_report(CAR, checkins, {}, TODAY, market_ran=False)
    assert "Not checked yet" in not_run["text"]


def test_a_failed_search_says_so_instead_of_no_sales():
    failed = core.owner_report(CAR, [], {"2022 Porsche 911 GT3": {"sales": [], "failed": True}}, TODAY)
    assert "Couldn't check" in failed["text"] and "No verified" not in failed["text"]


def test_api_error_keeps_the_reason_and_run_reports_failure(tmp_path, monkeypatch):
    monkeypatch.setattr(core, "CACHE", tmp_path)
    monkeypatch.setenv("PERPLEXITY_API_KEY", "test")

    class R:
        status_code, url, text = 403, "https://api.perplexity.ai/v1/agent", '{"error": "insufficient credits"}'
    monkeypatch.setenv("XAI_API_KEY", "test")
    out = core.market_watch([CAR], TODAY, lambda *a, **k: R(), log=lambda *_: None)
    entry = out["2022 Porsche 911 GT3"]
    assert entry["failed"] and "insufficient credits" in entry["dropped"][0]
    assert not list(tmp_path.rglob("*.json"))  # failures are never cached


def test_search_only_asks_for_recent_pages_on_auction_sites():
    body = core.search_body(CAR, TODAY)
    assert body["search_after_date_filter"] == "06/23/2026" and "bringatrailer.com" in body["search_domain_filter"]


def test_grok_timeout_is_retried_once():
    tries = []

    def post(url, **kw):
        tries.append(1)
        if len(tries) == 1:
            raise core.requests.exceptions.ReadTimeout("slow")
        return "ok"
    assert core.post_with_retry(post, "u") == "ok" and len(tries) == 2


def test_date_written_in_the_quote_wins():
    results = [{"title": "t", "url": "https://hagerty.com/marketplace/auction/2022-Porsche-911/abc",
                "date": "2026-12-20", "snippet": "Sold for $246,100 on 11/23/26"}]
    kept, _ = core.verify_sales(results, {"sales": [{"result": 1, "price_usd": 246100, "date": None,
                                                     "venue": "Hagerty", "quote": "Sold for $246,100 on 11/23/26"}]}, TODAY)
    assert kept[0]["date"] == "2026-11-23"


def test_results_pages_and_duplicates_are_dropped():
    results = [
        {"title": "results", "url": "https://bringatrailer.com/auctions/results/?watched=yes", "date": "2026-12-16",
         "snippet": "Sold for USD $796,000 on 12/22/2026"},
        {"title": "GT", "url": "https://bringatrailer.com/listing/2006-ford-gt-240/", "date": "2026-11-24",
         "snippet": "sold for $796,000"},
        {"title": "GT2", "url": "https://bringatrailer.com/listing/2006-ford-gt-241/", "date": "2026-11-25",
         "snippet": "sold for $796,000"},
    ]
    reading = {"sales": [{"result": i, "price_usd": 796000, "date": None, "venue": "BaT", "quote": q}
                         for i, q in ((1, "Sold for USD $796,000"), (2, "sold for $796,000"), (3, "sold for $796,000"))]}
    kept, dropped = core.verify_sales(results, reading, TODAY)
    assert len(kept) == 1 and "listing/2006-ford-gt" in kept[0]["url"]
    assert any("listing page" in d for d in dropped) and any("duplicate" in d for d in dropped)


def test_link_must_name_the_cars_year():
    results = [{"title": "Broncos", "url": "https://www.hagerty.com/marketplace/ford/bronco", "date": "2026-12-20",
                "snippet": "1971 Ford Bronco. Sold for $31,788"}]
    reading = {"sales": [{"result": 1, "price_usd": 31788, "date": "2026-12-20", "venue": "Hagerty", "quote": "Sold for $31,788"}]}
    kept, dropped = core.verify_sales(results, reading, TODAY, 1966)
    assert not kept and "listing page" in dropped[0]
    results[0]["url"] = "https://bringatrailer.com/listing/1966-ford-bronco-310/"
    kept, _ = core.verify_sales(results, reading, TODAY, 1966)
    assert len(kept) == 1
