"""F25 friends' site. Names map to the acceptance criteria in features/25-friends-site.md."""
import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from urllib.parse import urlencode

import pytest

from phone import friends as fr

TOK = {"ravi": "r" * 43, "anu": "a" * 43}
LINK = "https://blinkit.com/prn/x/prid/"


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a):
        return None


@pytest.fixture
def site(tmp_path, monkeypatch):
    monkeypatch.setattr(fr.pc, "HOME", tmp_path)
    monkeypatch.setattr(fr, "GAP_S", 0)
    monkeypatch.setattr(fr, "_blocked_until", 0.0)
    (tmp_path / "friends.json").write_text(json.dumps({"upi": "me@upi", "friends": [
        {"id": n, "name": n.title(), "number": num, "token": fr.digest(TOK[n])}
        for n, num in (("ravi", "919876543210"), ("anu", "919123456789"))]}))
    sent, stock = [], {}
    monkeypatch.setattr(fr.pc, "whatsapp", lambda numbers, text: sent.append((numbers[0], text)))

    def fetch(prid, lat, lon):
        left = stock.get((prid, lat), 0)
        if isinstance(left, Exception):
            raise left
        return {"name": f"Car <{prid}>", "price": 179.0, "left": left, "state": "available" if left else "out_of_stock", "in_stock": left > 0}
    monkeypatch.setattr(fr.stock, "fetch", fetch)
    server = ThreadingHTTPServer(("127.0.0.1", 0), fr.Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    opener = urllib.request.build_opener(NoRedirect)

    def call(path="/", form=None, who="ravi", **headers):
        if who:
            headers["Cookie"] = f"login={TOK.get(who, who)}"
        if form is not None:
            headers.setdefault("Origin", base)
        req = urllib.request.Request(base + path, data=None if form is None else urlencode(form).encode(), headers=headers)
        try:
            with opener.open(req, timeout=5) as r:
                return r.status, r.read().decode(), r.headers
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode(), e.headers
    call.sent, call.stock = sent, stock
    yield call
    server.shutdown()
    server.server_close()


def setup(site, who="ravi", where="12.9516, 80.1462", prid="11"):
    assert site("/place", {"where": where, "place": "Chrompet"}, who)[0] == 303
    assert site("/add", {"link": f"look {LINK}{prid}"}, who)[0] == 303


def test_ac1_only_a_valid_personal_link_logs_in(site):
    code, _, headers = site("/i/" + TOK["ravi"], who=None)
    assert code == 303 and headers["Location"] == "/"
    assert all(flag in headers["Set-Cookie"] for flag in ("HttpOnly", "Secure", "SameSite=Lax"))
    assert site("/i/" + "x" * 43, who=None)[0] == 401
    for who in (None, "x" * 43, "bad"):
        assert site(who=who)[0] == 401 and site("/place", {"where": "12.95,80.14", "place": "p"}, who)[0] == 401
    assert "Hi Ravi" in site()[1]


def test_ac1_a_malformed_cookie_does_not_log_the_friend_out(site):
    assert site(who=f'{{"odd": [1]}}; b@d=x y; login={TOK["ravi"]}')[0] == 200


def test_ac1_removed_friend_is_locked_out_at_once(site):
    (fr.pc.HOME / "friends.json").write_text('{"friends": []}')
    assert site()[0] == 401


def test_ac2_friend_sets_place_and_cars_and_sees_only_their_own(site):
    setup(site)
    mine = fr.scout("ravi")
    assert (mine["lat"], mine["lon"], mine["cars"][0]["prid"]) == (12.952, 80.146, "11")
    assert "Car &lt;11&gt;" in site()[1]  # name comes from Blinkit, escaped
    assert "Car" not in site(who="anu")[1].split("Your cars")[1].split("Your location")[0].replace("cars", "").replace("No Car", "")
    site("/remove", {"prid": "11"}, "anu")
    assert len(fr.scout("ravi")["cars"]) == 1


def test_ac3_each_friend_is_alerted_for_their_own_place_once(site):
    setup(site)
    setup(site, "anu", "28.6139, 77.2090")
    site.stock[("11", 12.952)] = 4
    fr.scout_once()
    fr.scout_once()
    assert len(site.sent) == 1 and site.sent[0][0] == "919876543210"
    assert "4 left at Rs 179" in site.sent[0][1] and LINK + "11" in site.sent[0][1]


def test_ac3_flicker_does_not_spam(site):
    setup(site)
    for left in (4, 0, 4, 0, 4):
        site.stock[("11", 12.952)] = left
        fr.scout_once()
    assert len(site.sent) == 1


def test_ac3_failed_whatsapp_is_tried_again(site, monkeypatch):
    setup(site)
    site.stock[("11", 12.952)] = 1
    ok = fr.pc.whatsapp

    def down(*a):
        raise RuntimeError("down")
    monkeypatch.setattr(fr.pc, "whatsapp", down)
    fr.scout_once()
    monkeypatch.setattr(fr.pc, "whatsapp", ok)
    fr.scout_once()
    assert len(site.sent) == 1


def test_ac4_stop_alerts_and_delete(site):
    setup(site)
    site.stock[("11", 12.952)] = 4
    site("/alerts", {"to": "off"})
    fr.scout_once()
    assert site.sent == []
    site("/delete", {})
    assert not fr.scout_path("ravi").exists()


@pytest.mark.parametrize("path,data", [("/place", {"where": "nowhere", "place": "x"}), ("/place", {"where": "51.50, -0.12", "place": "x"}),
                                       ("/place", {"where": "12.95, 80.14"}), ("/add", {"link": "https://evil.com/prid/1"})])
def test_ac5_bad_input_is_refused(site, path, data):
    setup(site)
    before = fr.scout("ravi")
    assert site(path, data)[0] == 400 and fr.scout("ravi") == before


def test_ac5_car_limit(site):
    setup(site)
    for i in range(20, 30):
        site("/add", {"link": f"{LINK}{i}"})
    assert len(fr.scout("ravi")["cars"]) == fr.MAX_CARS


def test_ac5_google_maps_link(site):
    assert fr.parse_place("https://www.google.com/maps/@12.9516,80.1462,17z") == (12.952, 80.146)
    assert fr.parse_place("https://maps.google.com/x!3d12.9516!4d80.1462") == (12.952, 80.146)


def test_ac6_other_websites_cannot_post(site):
    setup(site)
    for path in ("/delete", "/alerts", "/place", "/add"):
        assert site(path, {"to": "off"}, Origin="https://evil.com")[0] == 403
    assert fr.scout("ravi")["alerts"] and fr.scout("ravi")["cars"]


def test_ac7_blinkit_refusal_pauses_all_requests(site):
    setup(site)
    site.stock[("11", 12.952)] = fr.stock.Unreadable("HTTP Error 403: Forbidden")
    fr.scout_once()
    site.stock[("11", 12.952)] = 5
    fr.scout_once()
    assert site.sent == []  # still pausing
    assert site("/add", {"link": LINK + "12"})[0] == 400


def test_ac8_donate_button_only_with_a_upi_id(site):
    assert "upi://pay?pa=me%40upi" in site()[1]
    (fr.pc.HOME / "friends.json").write_text(json.dumps({"friends": [{"id": "ravi", "name": "R", "number": "919876543210", "token": fr.digest(TOK["ravi"])}]}))
    assert "upi://" not in site()[1]


def test_ac9_the_site_cannot_order():
    src = open(fr.__file__, encoding="utf-8").read()
    assert not any(w in src for w in ("fast_order", "cmd_pay", "guarded_tap", "pc.adb"))
