"""F21 watcher. Names map to the acceptance criteria in features/21-phone-watcher.md."""
import json

import pytest

import state
from phone import watch

STORE = {"package": "com.grofers.customerapp", "in_stock": "Add to cart",
         "out_of_stock": "Out of stock|Coming soon|Notify me|In-stock tomorrow"}
RX7 = {"id": "blinkit:1373839", "store": "blinkit", "name": "Hot Wheels 1995 Mazda RX-7 Die Cast Car",
       "url": "https://blinkit.com/prn/x/prid/1373839", "max_price": 750, "max_orders": 1}


def els(*texts):
    return [{"text": t, "desc": ""} for t in texts]


# AC1 classification
def test_ac1_real_blinkit_page_title_and_status_in_content_desc():
    page = [{"text": "", "desc": "Out of stock"}, {"text": "", "desc": RX7["name"]},
            {"text": "In-stock tomorrow", "desc": ""}, {"text": "₹299", "desc": ""}]
    assert watch.classify(STORE, RX7, page) == "OUT_OF_STOCK"


def test_ac1_out_of_stock_variants():
    for marker in ("Out of stock", "Coming soon", "Notify me", "In-stock tomorrow"):
        assert watch.classify(STORE, RX7, els(RX7["name"], marker)) == "OUT_OF_STOCK"


def test_ac1_in_stock_needs_exact_add_to_cart():
    assert watch.classify(STORE, RX7, els(RX7["name"], "16 mins", "Add to cart")) == "IN_STOCK"


def test_ac1_recommendation_add_buttons_are_not_stock():
    assert watch.classify(STORE, RX7, els(RX7["name"], "ADD", "Frendo Car is available for ₹219")) == "UNKNOWN"


def test_ac1_other_product_page_is_unknown_even_if_in_stock():
    # The '67 and 67 Firebird listings differ by one character: exact title only.
    car = dict(RX7, name="Hot Wheels '67 Pontiac Firebird 400 Die Cast Car")
    assert watch.classify(STORE, car, els("Hot Wheels 67 Pontiac Firebird 400 Die Cast Car", "Add to cart")) == "UNKNOWN"


def test_ac1_out_of_stock_wins_over_add_to_cart():
    assert watch.classify(STORE, RX7, els(RX7["name"], "Add to cart", "Out of stock")) == "OUT_OF_STOCK"


@pytest.fixture
def phone(tmp_path, monkeypatch):
    monkeypatch.setattr(watch.pc, "HOME", tmp_path)
    calls = {"agent": [], "notify": [], "checks": []}
    results = {}
    monkeypatch.setattr(watch, "check", lambda cfg, car: calls["checks"].append(car["id"]) or results.get(car["id"], "OUT_OF_STOCK"))
    monkeypatch.setattr(watch, "run_agent", lambda car: calls["agent"].append(car["id"]) or 0)
    monkeypatch.setattr(watch.pc, "notify", lambda text: calls["notify"].append(text))
    cfg = {"stores": {"blinkit": STORE}, "cars": [RX7, dict(RX7, id="blinkit:2", name="BMW", url="https://blinkit.com/prn/x/prid/2")]}
    return {"cfg": cfg, "calls": calls, "results": results, "dir": tmp_path}


# AC2 in stock -> alert first, then agent
def test_ac2_in_stock_alerts_then_runs_agent(phone):
    phone["results"]["blinkit:1373839"] = "IN_STOCK"
    watch.one_round(phone["cfg"], {})
    assert phone["calls"]["agent"] == ["blinkit:1373839"]
    assert phone["calls"]["notify"][0].startswith("RESTOCK: Hot Wheels 1995 Mazda RX-7")


def test_ac2_out_of_stock_wakes_no_agent(phone):
    watch.one_round(phone["cfg"], {})
    assert phone["calls"]["agent"] == [] and phone["calls"]["notify"] == []


# AC3 agent failure / uncertain lock alerts
def test_ac3_agent_failure_alerts_order_by_hand(phone, monkeypatch):
    phone["results"]["blinkit:1373839"] = "IN_STOCK"
    monkeypatch.setattr(watch, "run_agent", lambda car: 1)
    watch.one_round(phone["cfg"], {})
    assert any("AGENT FAILED" in n for n in phone["calls"]["notify"])


def test_ac3_unconfirmed_pay_alerts_ordering_stopped(phone, monkeypatch):
    phone["results"]["blinkit:1373839"] = "IN_STOCK"

    def agent(car):
        state.save(state.load(phone["dir"] / "state.json"), phone["dir"] / "state.json",
                   payment_attempt_started=car["id"])
        return 0
    monkeypatch.setattr(watch, "run_agent", agent)
    watch.one_round(phone["cfg"], {})
    assert any("ORDERING STOPPED" in n for n in phone["calls"]["notify"])


# AC4 bought cars are not checked again
def test_ac4_car_at_max_orders_is_skipped(phone):
    state.record_order(state.load(phone["dir"] / "state.json"), "blinkit:1373839", "o1", 500,
                       phone["dir"] / "state.json")
    watch.one_round(phone["cfg"], {})
    assert phone["calls"]["checks"] == ["blinkit:2"]


# AC5 status file for the supervisor
def test_ac5_status_file_tracks_streaks_and_last_good(phone):
    phone["results"]["blinkit:2"] = "UNKNOWN"
    status = watch.one_round(phone["cfg"], {})
    status = watch.one_round(phone["cfg"], status)
    saved = json.loads((phone["dir"] / "status.json").read_text())
    assert saved["https://blinkit.com/prn/x/prid/2"]["bad_streak"] == 2
    assert saved[RX7["url"]]["bad_streak"] == 0 and saved["last_good_ts"] > 0


def test_ac5_check_error_is_recorded_not_raised(phone, monkeypatch):
    def boom(cfg, car):
        raise RuntimeError("adb gone")
    monkeypatch.setattr(watch, "check", boom)
    status = watch.one_round(phone["cfg"], {})
    assert status[RX7["url"]]["status"] == "ERROR"


# AC6 a failed alert never stops watching
def test_ac6_notify_failure_does_not_raise(phone, monkeypatch):
    def bad(text):
        raise OSError("no network")
    monkeypatch.setattr(watch.pc, "notify", bad)
    phone["results"]["blinkit:1373839"] = "IN_STOCK"
    watch.one_round(phone["cfg"], {})
    assert phone["calls"]["agent"] == ["blinkit:1373839"]


# AC7 the prompt formats for every configured car
def test_ac7_order_prompt_formats_with_car_fields():
    text = (watch.Path(watch.__file__).parent / "order_prompt.md").read_text(encoding="utf-8").format(**RX7)
    assert "pay blinkit:1373839" in text and RX7["name"] in text and "{" not in text


def test_ac4_two_listings_of_one_car_share_the_order_cap(phone):
    a = dict(RX7, id="blinkit:firebird", name="A", url="u1")
    b = dict(RX7, id="blinkit:firebird", name="B", url="u2")
    phone["cfg"]["cars"] = [a, b]
    state.record_order(state.load(phone["dir"] / "state.json"), "blinkit:firebird", "o1", 200,
                       phone["dir"] / "state.json")
    watch.one_round(phone["cfg"], {})
    assert phone["calls"]["checks"] == []


def test_paused_file_skips_rounds(phone, monkeypatch):
    (phone["dir"] / "paused").touch()
    monkeypatch.setattr(watch.pc, "load_config", lambda: phone["cfg"])
    sleeps = []

    def stop_after_two(s):
        sleeps.append(s)
        if len(sleeps) == 2:
            raise KeyboardInterrupt
    monkeypatch.setattr(watch.time, "sleep", stop_after_two)
    with pytest.raises(KeyboardInterrupt):
        watch.main()
    assert phone["calls"]["checks"] == [] and sleeps == [10, 10]
