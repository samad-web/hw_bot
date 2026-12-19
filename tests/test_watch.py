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
    calls["fast"] = []

    def fast(cfg, car, cart_only=False):  # default: the fast path meets an unknown screen -> agent
        calls["fast"].append((car["id"], cart_only))
        raise watch.pc.Handoff("unknown screen")
    monkeypatch.setattr(watch.pc, "fast_order", fast)
    monkeypatch.setattr(watch, "cod_open", lambda cfg, now=None: True)
    monkeypatch.setattr(watch, "cannot_order", lambda: "")
    watch._failed.clear()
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


def test_ac3_unconfirmed_pay_counts_as_ordered_and_ordering_goes_on(phone, monkeypatch):
    phone["results"]["blinkit:1373839"] = "IN_STOCK"

    def agent(car):
        state.save(state.load(phone["dir"] / "state.json"), phone["dir"] / "state.json",
                   payment_attempt_started=car["id"])
        return 0
    monkeypatch.setattr(watch, "run_agent", agent)
    status = watch.one_round(phone["cfg"], {})
    st = state.load(phone["dir"] / "state.json")
    assert any("CHECK BLINKIT ORDERS NOW" in n for n in phone["calls"]["notify"])
    assert st["payment_attempt_started"] is None and state.order_count(st, "blinkit:1373839") == 1
    assert status["ordered"] is True  # never blocks: the next round starts straight away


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
    text = (watch.Path(watch.__file__).parent / "order_prompt.md").read_text(encoding="utf-8").format(**{"max_qty": 1, **RX7})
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


# ---- F23 max orders, priority, night, fast path ----
def ok_fast(phone, monkeypatch):
    def fast(cfg, car, cart_only=False):
        phone["calls"]["fast"].append((car["id"], cart_only))
        if cart_only:
            return "CART 3"
        state.record_order(state.load(phone["dir"] / "state.json"), car["id"], "ORD1", 500, phone["dir"] / "state.json")
        return "ORDERED"
    monkeypatch.setattr(watch.pc, "fast_order", fast)


def test_f23_cars_are_checked_in_priority_order(phone):
    a, b = phone["cfg"]["cars"]
    phone["cfg"]["cars"] = [dict(a, priority=2), dict(b, priority=1)]
    watch.one_round(phone["cfg"], {})
    assert phone["calls"]["checks"] == ["blinkit:2", "blinkit:1373839"]


def test_f23_fast_path_order_skips_agent_and_restarts_round(phone, monkeypatch):
    ok_fast(phone, monkeypatch)
    phone["cfg"]["cars"][0]["max_orders"] = 5
    phone["results"]["blinkit:1373839"] = "IN_STOCK"
    status = watch.one_round(phone["cfg"], {})
    assert phone["calls"]["agent"] == [] and status["ordered"] is True
    assert phone["calls"]["checks"] == ["blinkit:1373839"]  # round ended: top priority is checked again next


def test_f23_repeat_orders_until_max_orders(phone, monkeypatch):
    ok_fast(phone, monkeypatch)
    phone["cfg"]["cars"] = [dict(RX7, max_orders=2)]
    phone["results"]["blinkit:1373839"] = "IN_STOCK"
    for _ in range(4):
        watch.one_round(phone["cfg"], {})
    assert state.order_count(state.load(phone["dir"] / "state.json"), "blinkit:1373839") == 2


def test_f23_firebird_one_only(phone, monkeypatch):
    ok_fast(phone, monkeypatch)
    phone["cfg"]["cars"] = [dict(RX7, max_orders=1)]
    phone["results"]["blinkit:1373839"] = "IN_STOCK"
    for _ in range(3):
        watch.one_round(phone["cfg"], {})
    assert len(phone["calls"]["fast"]) == 1


def test_f23_night_puts_in_cart_and_alerts_once(phone, monkeypatch):
    ok_fast(phone, monkeypatch)
    monkeypatch.setattr(watch, "cod_open", lambda cfg, now=None: False)
    watch._night_notes.clear()
    phone["results"]["blinkit:1373839"] = "IN_STOCK"
    watch.one_round(phone["cfg"], {})
    watch._failed.clear()  # the next try, 5 minutes later
    watch.one_round(phone["cfg"], {})
    assert phone["calls"]["fast"] == [("blinkit:1373839", True)] * 2 and phone["calls"]["agent"] == []
    notes = [n for n in phone["calls"]["notify"] if "cash on delivery is off" in n]
    assert len(notes) == 1 and "CART 3" in notes[0]


def test_f23_cod_hours_ist():
    cfg = {}
    utc_midnight = 1797292800  # 2026-12-16 00:00 UTC = 05:30 IST
    assert not watch.cod_open(cfg, utc_midnight)  # 05:30 IST
    assert watch.cod_open(cfg, utc_midnight + 1800)  # 06:00 IST
    assert not watch.cod_open(cfg, utc_midnight - 5 * 3600)  # 00:30 IST
    assert watch.cod_open(cfg, utc_midnight - 5 * 3600 - 3600)  # 23:30 IST


def test_f23_refused_tells_user_to_pay_by_hand_no_agent(phone, monkeypatch):
    def refused(cfg, car, cart_only=False):
        raise watch.pc.Refused("total above cap")
    monkeypatch.setattr(watch.pc, "fast_order", refused)
    phone["results"]["blinkit:1373839"] = "IN_STOCK"
    watch.one_round(phone["cfg"], {})
    assert phone["calls"]["agent"] == [] and any("pay by hand" in n for n in phone["calls"]["notify"])


def test_f23_cod_off_text_alerts_no_agent(phone, monkeypatch):
    def off(cfg, car, cart_only=False):
        raise watch.pc.CodOff("cash on delivery is not available right now")
    monkeypatch.setattr(watch.pc, "fast_order", off)
    phone["results"]["blinkit:1373839"] = "IN_STOCK"
    watch.one_round(phone["cfg"], {})
    assert phone["calls"]["agent"] == [] and any("UPI" in n for n in phone["calls"]["notify"])


def test_f23_lock_left_from_a_crash_is_resolved_at_round_start(phone):
    state.save(state.load(phone["dir"] / "state.json"), phone["dir"] / "state.json", payment_attempt_started="blinkit:2")
    watch.one_round(phone["cfg"], {})
    st = state.load(phone["dir"] / "state.json")
    assert st["payment_attempt_started"] is None and state.order_count(st, "blinkit:2") == 1
    assert phone["calls"]["checks"] == ["blinkit:1373839", "blinkit:2"]


def test_f23_blind_car_alerts_once(phone):
    phone["results"]["blinkit:2"] = "UNKNOWN"
    status = {}
    for _ in range(watch.BLIND_ALERT_ROUNDS + 3):
        status = watch.one_round(phone["cfg"], status)
    assert len([n for n in phone["calls"]["notify"] if n.startswith("BLIND")]) == 1


def test_f23_main_skips_sleep_after_an_order(phone, monkeypatch):
    monkeypatch.setattr(watch.pc, "load_config", lambda: phone["cfg"])
    rounds = []

    def fake_round(cfg, status):
        rounds.append(1)
        if len(rounds) == 3:
            raise KeyboardInterrupt
        return {"ordered": len(rounds) == 1}
    sleeps = []
    monkeypatch.setattr(watch, "one_round", fake_round)
    monkeypatch.setattr(watch.time, "sleep", sleeps.append)
    with pytest.raises(KeyboardInterrupt):
        watch.main()
    assert len(sleeps) == 1  # no sleep after round 1 (ordered), one after round 2


def test_f23_check_reads_as_soon_as_page_loads(monkeypatch):
    pages = iter([[], [], [{"text": RX7["name"], "desc": ""}, {"text": "", "desc": "Out of stock"}]])
    monkeypatch.setattr(watch.pc, "adb", lambda *a, **k: "")
    monkeypatch.setattr(watch.pc, "dump", lambda: "")
    monkeypatch.setattr(watch.pc, "parse", lambda xml: next(pages))
    monkeypatch.setattr(watch.time, "sleep", lambda s: None)
    assert watch.app_check({"stores": {"blinkit": dict(STORE, settle_s=30)}}, RX7) == "OUT_OF_STOCK"


def test_f23_in_stock_from_12am_reads_out_of_stock():
    store = dict(STORE, out_of_stock=STORE["out_of_stock"] + "|In-stock (from|by) .+|Available (from|by) .+")
    assert watch.classify(store, RX7, els(RX7["name"], "In-stock from 12 AM")) == "OUT_OF_STOCK"



# ---- F24 stock from the web, app only to order ----
HOME_CFG = {"home": {"lat": 12.95, "lon": 80.14}, "stores": {"blinkit": STORE}}


@pytest.fixture
def web_stock(monkeypatch):
    monkeypatch.setattr(watch, "_web_retry_at", 0.0)
    monkeypatch.setattr(watch, "app_check", lambda cfg, car: "FROM_APP")

    def use(result):
        def fetch(prid, lat, lon):
            assert (prid, lat, lon) == ("1373839", 12.95, 80.14)
            if isinstance(result, Exception):
                raise result
            return {"in_stock": result}
        monkeypatch.setattr(watch.stock, "fetch", fetch)
    return use


def test_f24_stock_is_read_from_the_web(web_stock):
    web_stock(True)
    assert watch.check(HOME_CFG, RX7) == "IN_STOCK"
    web_stock(False)
    assert watch.check(HOME_CFG, RX7) == "OUT_OF_STOCK"


def test_f24_web_refusal_falls_back_to_the_app_and_backs_off(web_stock, monkeypatch):
    web_stock(watch.stock.Unreadable("403"))
    assert watch.check(HOME_CFG, RX7) == "FROM_APP"
    web_stock(AssertionError("must not ask again yet"))
    assert watch.check(HOME_CFG, RX7) == "FROM_APP"


@pytest.mark.parametrize("app,ordered,alert", [("IN_STOCK", 1, None), ("OUT_OF_STOCK", 0, None), ("LOCKED", 0, "LOCKED")])
def test_f24_app_must_agree_before_ordering(phone, monkeypatch, app, ordered, alert):
    tried = []
    monkeypatch.setattr(watch, "app_check", lambda cfg, car: app)
    monkeypatch.setattr(watch, "order", lambda cfg, car: tried.append(1) or False)
    for _ in range(3):  # a failed try is not repeated straight away
        assert watch.buy(HOME_CFG, RX7) is False
    assert len(tried) == ordered
    assert [alert in n for n in phone["calls"]["notify"]] == ([True] if alert else [])


def test_f24_screen_lock_alerts_once(phone, monkeypatch):
    monkeypatch.setattr(watch.pc, "load_config", lambda: phone["cfg"])
    monkeypatch.setattr(watch, "cannot_order", lambda: "the phone has a screen lock")
    rounds = []

    def fake_round(cfg, status):
        rounds.append(1)
        if len(rounds) == 3:
            raise KeyboardInterrupt
        return {"ordered": True}
    monkeypatch.setattr(watch, "one_round", fake_round)
    with pytest.raises(KeyboardInterrupt):
        watch.main()
    assert len([n for n in phone["calls"]["notify"] if "screen lock" in n]) == 1


@pytest.mark.parametrize("out,says", [("secure=true showing=false", "screen lock"), ("secure=false", ""), (None, "restarted")])
def test_f24_cannot_order_reasons(monkeypatch, out, says):
    monkeypatch.undo()  # the real function, not the fixture's stub

    def adb(*args, timeout=15):
        if out is None:
            raise RuntimeError("device offline")
        return out
    monkeypatch.setattr(watch.pc, "adb", adb)
    got = watch.cannot_order()
    assert says in got and bool(got) == bool(says)
