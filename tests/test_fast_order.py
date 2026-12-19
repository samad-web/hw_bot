"""F23 fast path: the calibrated Blinkit checkout driven in code. A scripted fake Blinkit app moves
between the real screens (labels from the 2026-12-16 calibration walk) as elements are tapped."""
import json
from xml.sax.saxutils import quoteattr

import pytest

import state
from phone import phonectl

PKG = "com.grofers.customerapp"
NAME = "Hot Wheels Fast & Furious Edition Toyota Supra Die Cast Car"
CAR = {"id": "blinkit:1454828", "store": "blinkit", "name": NAME, "url": "https://blinkit.com/prn/x/prid/1454828",
       "max_price": 750, "max_orders": 10, "max_qty": 5}


def screen(*items):
    """items: (label, clickable). Stacked rows 100 px tall; labels go in content-desc like Blinkit's."""
    rows = "".join(
        f'<node text="" content-desc={quoteattr(t)} bounds="[0,{i * 100}][1080,{i * 100 + 90}]" clickable="{str(c).lower()}" package="{PKG}"/>'
        for i, (t, c) in enumerate(items))
    return f'<?xml version="1.0"?><hierarchy>{rows}</hierarchy>'


class FakeBlinkit:
    def __init__(self, stock=3, cod=True, extra_item=False, confirm=True, address_step=False):
        self.stock, self.cod, self.extra, self.confirm, self.addr_step = stock, cod, extra_item, confirm, address_step
        self.page, self.qty, self.placed = "home", 0, 0

    def items(self):
        stepper = [("Decrease quantity", True), (f"quantity {self.qty}", True), ("Increase quantity", True)]
        cart_rows = [(NAME, False), *stepper] + ([("Frendo Car", False), ("Decrease quantity", True),
                                                   ("quantity 1", True), ("Increase quantity", True)] if self.extra else [])
        addr = [("Delivering to Home", False), ("12, Chromepet, Chennai", False)]
        return {
            "pdp": [(NAME, False), ("₹549", False), *(stepper + [("View cart", False)] if self.qty else [("Add to cart", True)])],
            "cart": [("Checkout", False), *cart_rows,
                     *([("Choose address at next step", True)] if self.addr_step else [*addr, ("Select Payment Method", True)])],
            "address": [("Your saved addresses", False), ("Home", False), ("12, Chromepet, Chennai", True)],
            "payments": [(f"Bill total: ₹{self.bill():,}", False), ("Pay by any UPI app", True), ("Pay On Delivery", True),
                         ("Pay on Delivery", False)] + ([] if self.cod else [("Cash on delivery is not available between 12:00 AM and 6:00 AM.", True)]),
            "gift": [("Great, Thanks!", True), ("Yay! Free gift added", False)],
            "checkout": [("Checkout", False), *cart_rows, *addr, ("PAY USING", False), ("Pay on Delivery", False),
                         (f"₹{self.bill():,}", False), ("TOTAL", False), ("Place Order", True)],
            "done": [("Order placed", False), ("Order ID: ORD99887766", False)] if self.confirm else [("Placing order...", False)],
        }[self.page]

    def bill(self):
        return 549 * self.qty + 50  # items + fees

    def tap(self, x, y):
        items = self.items()
        i = y // 100
        if i >= len(items) or y % 100 > 90:
            return
        lab = items[i][0]
        if self.page == "pdp" and lab == "Add to cart":
            self.qty = 1
        elif lab == "Increase quantity":
            self.qty = min(self.qty + 1, self.stock)
        elif lab == "Decrease quantity":
            self.qty -= 1
        elif lab == "View cart":
            self.page = "cart"
        elif lab == "Choose address at next step":
            self.page = "address"
        elif self.page == "address" and "Chromepet" in lab:
            self.page, self.addr_step = "cart", False
        elif lab == "Select Payment Method":
            self.page = "payments"
        elif lab == "Pay on Delivery" and self.page == "payments" and self.cod:  # "Pay On Delivery" is a dead heading
            self.page = "gift"
        elif lab == "Great, Thanks!":
            self.page = "checkout"
        elif lab == "Place Order":
            self.page, self.placed = "done", self.placed + 1


@pytest.fixture
def app(tmp_path, monkeypatch):
    cfg = {"live": True, "max_orders_total": 30, "max_total_spend_inr": 15000,
           "addresses": {"blinkit": "Chromepet"},
           "stores": {"blinkit": {"package": PKG, "pay_button": "^Place Order$", "cod_marker": "PAY USING\nPay on Delivery",
                                  "total_pattern": "₹\\s*([\\d,]+(?:\\.\\d+)?)\nTOTAL", "cod_select_safe": True,
                                  "in_stock": "Add to cart", "out_of_stock": "Out of stock"}},
           "cars": [CAR]}
    (tmp_path / "config.json").write_text(json.dumps(cfg), encoding="utf-8")
    monkeypatch.setattr(phonectl, "HOME", tmp_path)
    fake = FakeBlinkit()
    sent = []

    def adb(*args, timeout=15):
        if args[:2] == ("exec-out", "cat"):
            return screen(*fake.items())
        if args[:3] == ("shell", "am", "start"):
            fake.page = "pdp"
        if args[:3] == ("shell", "input", "tap"):
            fake.tap(int(args[3]), int(args[4]))
        return ""
    monkeypatch.setattr(phonectl, "adb", adb)
    monkeypatch.setattr(phonectl.time, "sleep", lambda s: None)
    monkeypatch.setattr(phonectl, "notify", lambda text, cc=False: sent.append((text, cc)))
    return {"cfg": cfg, "fake": fake, "sent": sent, "dir": tmp_path}


def orders(app):
    return state.load(app["dir"] / "state.json").get("orders", {}).get(CAR["id"], [])


def test_f23_full_checkout_orders_max_quantity_and_records(app):
    out = phonectl.fast_order(app["cfg"], CAR)
    assert app["fake"].placed == 1 and app["fake"].qty == 3  # stock allowed 3 of max_qty 5
    assert orders(app)[0]["order_id"] == "ORD99887766" and orders(app)[0]["spent"] == 549 * 3 + 50
    assert state.load(app["dir"] / "state.json")["payment_attempt_started"] is None
    assert out.startswith("ORDERED 3 x") and app["sent"] == [(out, True)]  # cc: brother gets it too


def test_f23_qty_capped_by_config(app):
    app["fake"].stock = 9
    app["cfg"]["cars"][0] = dict(CAR, max_qty=2)
    phonectl.fast_order(app["cfg"], app["cfg"]["cars"][0])
    assert app["fake"].qty == 2


def test_f23_address_step_picks_home(app):
    app["fake"].addr_step = True
    phonectl.fast_order(app["cfg"], CAR)
    assert app["fake"].placed == 1


def test_f23_cart_only_stops_before_checkout(app):
    assert phonectl.fast_order(app["cfg"], CAR, cart_only=True) == "CART 3"
    assert app["fake"].page == "pdp" and app["fake"].placed == 0


def test_f23_other_items_in_cart_hand_to_agent(app):
    app["fake"].extra = True
    with pytest.raises(phonectl.Handoff, match="other items"):
        phonectl.fast_order(app["cfg"], CAR)
    assert app["fake"].placed == 0


def test_f23_cod_off_stops_without_ordering(app):
    app["fake"].cod = False
    with pytest.raises(phonectl.CodOff):
        phonectl.fast_order(app["cfg"], CAR)
    assert app["fake"].placed == 0


def test_f23_dry_run_never_taps_place_order(app):
    app["cfg"]["live"] = False
    assert phonectl.fast_order(app["cfg"], CAR) == "DRY RUN" and app["fake"].placed == 0 and orders(app) == []


def test_f23_total_over_qty_cap_refused(app):
    app["cfg"]["cars"][0] = dict(CAR, max_price=300)  # 3 x 300 = 900 < 1697
    with pytest.raises(phonectl.Refused, match="cap"):
        phonectl.fast_order(app["cfg"], app["cfg"]["cars"][0])
    assert app["fake"].placed == 0


def test_f23_unconfirmed_tap_counts_as_ordered(app, monkeypatch):
    app["fake"].confirm = False
    clock = iter(range(0, 10_000, 5))
    monkeypatch.setattr(phonectl.time, "time", lambda: next(clock))
    out = phonectl.fast_order(app["cfg"], CAR)
    assert app["fake"].placed == 1 and orders(app)[0]["order_id"] == "unconfirmed"
    assert out.startswith("CHECK BLINKIT ORDERS")


def test_f23_wrong_product_page_hands_off(app, monkeypatch):
    with pytest.raises(phonectl.Handoff):
        phonectl.fast_order(app["cfg"], dict(CAR, name="Hot Wheels BMW M4 GT3 Die Cast Car"))
    assert app["fake"].placed == 0


def test_f23_notify_cc_reaches_brother_only_for_orders(tmp_path, monkeypatch):
    monkeypatch.setattr(phonectl, "HOME", tmp_path)
    (tmp_path / ".env").write_text("EVOLUTION_BASE_URL=http://e\nEVOLUTION_APIKEY=k\nEVOLUTION_TO_NUMBER=+91 1111\n"
                                   "EVOLUTION_ORDER_CC=+91 2222, 3333\n")
    to = []

    class R:
        status = 201
        def __enter__(self): return self
        def __exit__(self, *a): return False
    monkeypatch.setattr(phonectl.urllib.request, "urlopen", lambda req, timeout: to.append(json.loads(req.data)["number"]) or R())
    phonectl.notify("RESTOCK")
    phonectl.notify("ORDERED", cc=True)
    assert to == ["911111", "911111", "912222", "3333"]


def test_f24_cold_app_start_drops_links_until_loaded(app, monkeypatch):
    real, starts = phonectl.adb, []

    def cold(*args, timeout=15):
        if args[:3] == ("shell", "am", "start"):
            starts.append(args[6])
            if len(starts) < 4:
                return ""  # the app shows its home page instead
        return real(*args, timeout=timeout)
    monkeypatch.setattr(phonectl, "adb", cold)
    app["fake"].page = "gift"
    clock = iter(range(0, 10_000))
    monkeypatch.setattr(phonectl.time, "time", lambda: next(clock))
    assert phonectl.fast_order(app["cfg"], CAR).startswith("ORDERED") and len(set(starts)) == 4
    assert all(u.endswith("/prid/1454828") for u in starts)  # same product, never the same link twice
