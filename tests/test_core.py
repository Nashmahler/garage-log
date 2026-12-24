import json
from datetime import date, datetime

import pytest

from garage import core

TODAY = date(2026, 12, 22)
NOW = datetime(2026, 12, 22, 17, 0)
CAR = {"id": 1, "year": 2022, "model": "Porsche 911 GT3", "color": "Shark Blue", "owner": "James R."}


def perplexity_payload(sales, urls):
    return {"output": [
        {"type": "search_results", "results": [{"id": i + 1, "url": u, "title": "t"} for i, u in enumerate(urls)]},
        {"type": "message", "content": [{"type": "output_text", "text": "Here you go:\n```json\n" + json.dumps({"sales": sales}) + "\n```"}]},
    ]}


SALE = {"date": "2026-12-10", "venue": "Bring a Trailer", "price_usd": 231000, "url": "https://bringatrailer.com/listing/2022-porsche-911-gt3-42/"}


def test_sale_with_a_cited_link_is_kept():
    kept, dropped = core.verify_sales(perplexity_payload([SALE], ["https://www.bringatrailer.com/listing/2022-porsche-911-gt3-42"]), TODAY)
    assert [s["price_usd"] for s in kept] == [231000] and kept[0]["source"] == "bringatrailer.com" and not dropped


@pytest.mark.parametrize("change,reason", [
    ({"url": "https://made-up.example/sale"}, "not among search sources"),
    ({"price_usd": 120}, "price out of range"),
    ({"date": "2026-09-01"}, "outside window"),
    ({"date": "2027-01-15"}, "outside window"),
    ({"price_usd": "about 230k"}, "bad date or price"),
])
def test_sales_failing_any_check_are_dropped(change, reason):
    sale = {**SALE, **change}
    kept, dropped = core.verify_sales(perplexity_payload([sale], [SALE["url"]]), TODAY)
    assert kept == [] and reason in dropped[0]


def test_unreadable_reply_means_no_sales_not_a_crash():
    payload = {"output": [{"type": "message", "content": [{"text": "I couldn't find anything."}]}]}
    assert core.verify_sales(payload, TODAY) == ([], [core.verify_sales(payload, TODAY)[1][0]])


def test_keeps_newest_three():
    sales = [{**SALE, "date": f"2026-12-{d:02d}", "url": f"https://bringatrailer.com/l/{d}"} for d in (1, 5, 9, 12, 15)]
    kept, _ = core.verify_sales(perplexity_payload(sales, [s["url"] for s in sales]), TODAY)
    assert [s["date"] for s in kept] == ["2026-12-15", "2026-12-12", "2026-12-09"]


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


def test_one_call_per_model_per_month_then_cached(tmp_path, monkeypatch):
    monkeypatch.setattr(core, "CACHE", tmp_path)
    monkeypatch.setenv("PERPLEXITY_API_KEY", "test")
    post = FakePost(perplexity_payload([SALE], [SALE["url"]]))
    cars = [CAR, {**CAR, "id": 2, "owner": "Someone"}]  # same model twice: one call
    first = core.market_watch(cars, TODAY, post, log=lambda *_: None)
    core.market_watch(cars, TODAY, post, log=lambda *_: None)
    assert post.calls == 1 and first["2022 Porsche 911 GT3"]["sales"][0]["price_usd"] == 231000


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
    out = core.market_watch([CAR], TODAY, lambda *a, **k: R(), log=lambda *_: None)
    entry = out["2022 Porsche 911 GT3"]
    assert entry["failed"] and "insufficient credits" in entry["dropped"][0]
    assert not list(tmp_path.rglob("*.json"))  # failures are never cached
