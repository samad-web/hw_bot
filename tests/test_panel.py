"""F24 control page. Names map to the acceptance criteria in features/24-control-page.md."""
import json
import os
import time
import urllib.error
import urllib.request
from urllib.parse import urlencode

import pytest

import state
from phone import panel, watch

pc = panel.pc
SUPRA = {"id": "blinkit:1454828", "store": "blinkit", "name": "Hot Wheels Fast & Furious Supra",
         "url": "https://blinkit.com/prn/x/prid/1454828", "max_price": 750, "max_orders": 10, "max_qty": 5, "priority": 1}
M4 = dict(SUPRA, id="shared", name="BMW M4", url="https://blinkit.com/prn/x/prid/1494286", priority=2)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a):
        return None


@pytest.fixture
def page(tmp_path, monkeypatch):
    monkeypatch.setattr(pc, "HOME", tmp_path)
    (tmp_path / "config.json").write_text(json.dumps({"live": True, "stores": {"blinkit": {}}, "cars": [SUPRA, M4]}))
    server = panel.start(0)
    base = f"http://127.0.0.1:{server.server_address[1]}"
    opener = urllib.request.build_opener(NoRedirect)

    def call(path="/", form=None, **headers):
        if form is not None:
            headers.setdefault("Origin", base)
        req = urllib.request.Request(base + path, data=None if form is None else urlencode(form).encode(), headers=headers)
        try:
            with opener.open(req, timeout=5) as r:
                return r.status, r.read().decode()
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode()
    call.dir = tmp_path
    call.cfg = lambda: json.loads((tmp_path / "config.json").read_text())
    yield call
    server.shutdown()
    server.server_close()


def form(*cars):
    out = {}
    for i, c in enumerate(cars):
        out.update({f"{k}_{i}": c[k] for k in ("name", "url", "max_price", "max_orders", "max_qty", "priority")})
        if c.get("enabled", True):
            out[f"enabled_{i}"] = "on"
    return out


def test_ac1_switch_off_and_on(page):
    assert "Watcher is ON" in page()[1]
    assert page("/switch", {"to": "off"})[0] == 303 and pc.is_off()
    assert "Watcher is OFF" in page()[1]
    assert page("/switch", {"to": "on"})[0] == 303 and not pc.is_off()


def test_ac2_off_refuses_the_pay_tap(page):
    page("/switch", {"to": "off"})
    with pytest.raises(pc.Refused, match="switched off"):
        pc.check_pay(page.cfg(), SUPRA["id"], [])


def test_ac2_switching_off_mid_round_stops_before_the_next_car(page, monkeypatch):
    seen = []
    monkeypatch.setattr(watch, "check", lambda cfg, car: seen.append(car["id"]) or (page.dir / "paused").touch() or "OUT_OF_STOCK")
    watch.one_round(page.cfg(), {})
    assert seen == [SUPRA["id"]]


def test_ac3_unticked_car_is_kept_but_not_watched(page, monkeypatch):
    assert page("/cars", form(dict(SUPRA, enabled=False), M4))[0] == 303
    assert [c["enabled"] for c in page.cfg()["cars"]] == [False, True]
    seen = []
    monkeypatch.setattr(watch, "check", lambda cfg, car: seen.append(car["id"]) or "OUT_OF_STOCK")
    watch.one_round(page.cfg(), {})
    assert seen == ["shared"]


def test_ac4_add_from_pasted_share_text_edit_and_remove(page):
    new = dict(SUPRA, name=" New   Car ", url="Look at this https://blinkit.com/prn/new-car/prid/999?x=1 nice")
    data = form(dict(SUPRA, max_orders=3), M4, new)
    data["delete_1"] = "on"
    assert page("/cars", data)[0] == 303
    cfg = page.cfg()
    assert [(c["id"], c["name"], c["max_orders"]) for c in cfg["cars"]] == [
        (SUPRA["id"], SUPRA["name"], 3), ("blinkit:999", "New Car", 10)]
    assert cfg["cars"][1]["url"] == "https://blinkit.com/prn/x/prid/999"
    assert cfg["live"] is True and cfg["stores"] == {"blinkit": {}}  # the rest of the config is untouched


def test_ac4_existing_id_is_kept_so_the_order_count_still_applies(page):
    page("/cars", form(SUPRA, dict(M4, name="Renamed")))
    assert page.cfg()["cars"][1]["id"] == "shared"


@pytest.mark.parametrize("bad", [{"max_price": "0"}, {"max_price": "-5"}, {"max_qty": "99"}, {"max_orders": ""},
                                 {"priority": "x"}, {"url": "https://evil.com/prid/1"}, {"url": M4["url"]}])
def test_ac5_bad_input_is_refused_and_nothing_changes(page, bad):
    before = page.cfg()
    code, text = page("/cars", form(dict(SUPRA, **bad), M4))
    assert code == 400 and "Not saved" in text and page.cfg() == before


def test_ac6_other_websites_cannot_use_it(page):
    for path, data in (("/switch", {"to": "off"}), ("/cars", form(SUPRA)), ("/hold", {})):
        assert page(path, data, Origin="https://evil.com")[0] == 403
        assert page(path, data, Host="evil.com", Origin="http://evil.com")[0] == 403  # DNS rebinding
    assert page(Host="evil.com")[0] == 403
    assert not panel.hold_active() and len(page.cfg()["cars"]) == 2


def test_ac6_names_are_escaped(page):
    page("/cars", form(dict(SUPRA, name="<script>x</script>")))
    assert "<script>x" not in page()[1]


def test_ac7_open_page_holds_the_watcher_then_lets_go(page):
    page()
    assert not panel.hold_active()  # only the page's own ping holds it, not a mere GET
    page("/hold", {})
    assert panel.hold_active()
    old = time.time() - panel.HOLD_S - 1
    os.utime(page.dir / "hold", (old, old))
    assert not panel.hold_active()


def test_ac8_port_in_use_does_not_stop_the_watcher(monkeypatch):
    def busy(*a):
        raise OSError("in use")
    monkeypatch.setattr(panel, "ThreadingHTTPServer", busy)
    assert panel.start() is None


def test_page_shows_orders_placed(page):
    state.record_order(state.load(page.dir / "state.json"), SUPRA["id"], "o1", 500, page.dir / "state.json")
    assert "Orders placed: 1" in page()[1]


# ---- F25 friends, from the owner's side ----
@pytest.fixture
def sent(page, monkeypatch):
    out = []
    monkeypatch.setattr(pc, "whatsapp", lambda numbers, text: out.append((numbers, text)))
    (page.dir / "site_url").write_text("https://x.trycloudflare.com")
    return out


def book(page):
    return json.loads((page.dir / "friends.json").read_text())


def test_f25_add_friend_sends_a_working_link_and_stores_only_its_hash(page, sent):
    assert page("/friend/add", {"name": "Ravi", "number": "98765 43210"})[0] == 303
    (numbers, text), = sent
    token = text.split("/i/")[1].split()[0]
    assert numbers == ["919876543210"] and panel.fr.friend_for(token)["name"] == "Ravi"
    assert token not in (page.dir / "friends.json").read_text()


def test_f25_new_link_replaces_the_old_one_and_message_goes_only_to_that_friend(page, sent):
    page("/friend/add", {"name": "Ravi", "number": "9876543210"})
    page("/friend/add", {"name": "Anu", "number": "+91 91234 56789"})
    old, fid = sent[0][1].split("/i/")[1].split()[0], book(page)["friends"][0]["id"]
    page("/friend/link", {"id": fid})
    assert panel.fr.friend_for(old) is None
    page("/friend/message", {"id": fid, "text": "hello there"})
    assert sent[-1] == (["919876543210"], "hello there")
    page("/friend/remove", {"id": fid})
    assert [f["name"] for f in book(page)["friends"]] == ["Anu"]


@pytest.mark.parametrize("path,data", [("add", {"name": "", "number": "9876543210"}), ("add", {"name": "A", "number": "123"}),
                                       ("upi", {"upi": "not a upi"}), ("message", {"id": "nope", "text": "x"})])
def test_f25_bad_friend_input_is_refused(page, sent, path, data):
    assert page("/friend/" + path, data)[0] == 400 and sent == []


def test_f25_offline_site_sends_nothing(page, sent):
    (page.dir / "site_url").unlink()
    assert page("/friend/add", {"name": "A", "number": "9876543210"})[0] == 400 and sent == []


def test_f24_name_is_filled_from_the_link(page, monkeypatch):
    monkeypatch.setattr(panel.stock, "fetch", lambda prid, lat, lon: {"name": f"Car {prid}"})
    assert page("/home", {"where": "12.95161, 80.14621"})[0] == 303 and page.cfg()["home"] == {"lat": 12.952, "lon": 80.146}
    page("/cars", form(SUPRA, M4, dict(SUPRA, name="", url="https://blinkit.com/prn/x/prid/77")))
    assert page.cfg()["cars"][2]["name"] == "Car 77"
