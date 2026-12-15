"""F20 phonectl + pay guard. Test names map to the acceptance criteria in features/20-phonectl-guard.md."""
import json

import pytest

import state
from phone import phonectl

CAR = "blinkit:1416802"


def node(text="", desc="", bounds="[0,0][100,100]", clickable="false"):
    return f'<node text="{text}" content-desc="{desc}" bounds="{bounds}" clickable="{clickable}" />'


def xml(*nodes):
    return f'<?xml version="1.0"?><hierarchy>{"".join(nodes)}</hierarchy>'


CHECKOUT = xml(
    node("HOME - 29, Near Indus Auto", bounds="[0,100][1080,200]"),
    node("Hot Wheels '23 Ram 1500", bounds="[0,300][1080,400]"),
    node("Cash on Delivery", bounds="[0,500][1080,600]"),
    node("To Pay ₹219", bounds="[0,700][1080,800]"),
    node("Place Order", bounds="[600,2200][1000,2300]", clickable="true"),
)


@pytest.fixture
def phone(tmp_path, monkeypatch):
    """A fake phone: config + state in tmp, adb calls recorded, screen XML settable."""
    cfg = {
        "live": True, "max_orders_total": 6, "max_total_spend_inr": 3000,
        "addresses": {"blinkit": "Near Indus Auto"},
        "stores": {"blinkit": {"package": "com.grofers.customerapp",
                               "pay_button": "^Place Order$", "cod_marker": "Cash on Delivery"}},
        "cars": [{"id": CAR, "store": "blinkit", "name": "Hot Wheels '23 Ram 1500", "url": "u", "max_price": 750, "max_orders": 3}],
    }
    (tmp_path / "config.json").write_text(json.dumps(cfg))
    monkeypatch.setattr(phonectl, "HOME", tmp_path)
    fake = {"xml": CHECKOUT, "calls": [], "cfg": cfg, "dir": tmp_path}

    def adb(*args, timeout=15):
        fake["calls"].append(args)
        if args[:2] == ("exec-out", "cat"):
            # The lock must already be on disk whenever a tap could follow.
            fake["lock_at_dump"] = state.load(tmp_path / "state.json").get("payment_attempt_started")
            return fake["xml"]
        if args[:3] == ("shell", "input", "tap"):
            fake["lock_at_tap"] = state.load(tmp_path / "state.json").get("payment_attempt_started")
        return ""

    monkeypatch.setattr(phonectl, "adb", adb)
    return fake


def taps(fake):
    return [c for c in fake["calls"] if c[:3] == ("shell", "input", "tap")]


def save_cfg(fake):
    (fake["dir"] / "config.json").write_text(json.dumps(fake["cfg"]))


# AC1
def test_ac1_screen_lists_labelled_elements_and_tap_index_hits_centre(phone, capsys):
    els = phonectl.cmd_screen()
    out = capsys.readouterr().out
    assert "[0] HOME - 29, Near Indus Auto" in out and "[4] Place Order *" in out
    assert els[1]["x"] == 540 and els[1]["y"] == 350
    phonectl.cmd_tap("1")
    assert taps(phone) == [("shell", "input", "tap", "540", "350")]


def test_ac1_parse_skips_unlabelled_and_zero_size_nodes():
    els = phonectl.parse(xml(node(), node("x", bounds="[5,5][5,9]"), node(desc="Cart", bounds="[0,0][10,10]")))
    assert [e["desc"] for e in els] == ["Cart"]


def test_ac1_tap_index_beyond_last_screen_refuses(phone):
    phonectl.cmd_screen()
    with pytest.raises(phonectl.Refused):
        phonectl.cmd_tap("99")


# AC2
@pytest.mark.parametrize("label", ["Place Order", "Pay Now", "Pay ₹219", "Slide to pay", "Pay On Delivery", "Cash on Delivery"])
def test_ac2_plain_tap_refuses_pay_buttons(phone, label):
    phone["xml"] = xml(node(label, bounds="[0,0][500,100]", clickable="true"))
    with pytest.raises(phonectl.Refused):
        phonectl.cmd_tap(label)
    assert taps(phone) == []


def test_ac2_tapxy_on_pay_button_refuses(phone):
    with pytest.raises(phonectl.Refused):
        phonectl.cmd_tapxy(800, 2250)
    assert taps(phone) == []


def test_ac2_proceed_to_pay_is_not_a_final_pay_button(phone):
    phone["xml"] = xml(node("Proceed To Pay", bounds="[0,0][500,100]", clickable="true"))
    phonectl.cmd_tap("Proceed")
    assert len(taps(phone)) == 1


# AC3 - each guard failure refuses and never taps
def refuses(phone, why):
    with pytest.raises(phonectl.Refused, match=why):
        phonectl.cmd_pay(CAR, dry_run=False)
    assert taps(phone) == []
    assert state.load(phone["dir"] / "state.json")["payment_attempt_started"] is None


def test_ac3_uncalibrated_store_refuses(phone):
    phone["cfg"]["stores"]["blinkit"]["pay_button"] = ""
    save_cfg(phone)
    refuses(phone, "not calibrated")


def test_ac3_unknown_car_refuses(phone):
    with pytest.raises(phonectl.Refused, match="unknown car"):
        phonectl.cmd_pay("zepto:1", dry_run=False)


def test_ac3_over_price_cap_refuses(phone):
    phone["cfg"]["cars"][0]["max_price"] = 200
    save_cfg(phone)
    refuses(phone, "above this order's cap")


def test_ac3_no_amount_on_screen_refuses(phone):
    phone["xml"] = CHECKOUT.replace("To Pay ₹219", "To Pay")
    refuses(phone, "not a checkout screen")


def test_ac3_uncertain_lock_refuses(phone):
    state.save(state.load(phone["dir"] / "state.json"), phone["dir"] / "state.json",
               payment_attempt_started="zepto:9")
    with pytest.raises(phonectl.Refused, match="never confirmed"):
        phonectl.cmd_pay(CAR, dry_run=False)
    assert taps(phone) == []


def test_ac3_car_already_at_max_orders_refuses(phone):
    st = state.load(phone["dir"] / "state.json")
    for i in range(3):
        st = state.record_order(st, CAR, f"o{i}", 200, phone["dir"] / "state.json")
    refuses(phone, "already ordered 3 of 3")


def test_ac3_total_spend_ceiling_refuses(phone):
    phone["cfg"]["max_total_spend_inr"] = 100
    save_cfg(phone)
    refuses(phone, "ceiling")


def test_ac3_wrong_address_refuses(phone):
    phone["xml"] = CHECKOUT.replace("Near Indus Auto", "Doddakannelli")
    refuses(phone, "address token")


def test_ac3_cod_not_selected_refuses(phone):
    phone["xml"] = CHECKOUT.replace("Cash on Delivery", "UPI")
    refuses(phone, "Cash on Delivery")


def test_ac3_two_pay_buttons_refuses(phone):
    phone["xml"] = CHECKOUT.replace("</hierarchy>", node("Place Order", bounds="[0,0][9,9]") + "</hierarchy>")
    refuses(phone, "exactly one pay button")


# AC4
def test_ac4_lock_is_on_disk_before_the_pay_tap(phone):
    phonectl.cmd_pay(CAR, dry_run=False)
    assert taps(phone) == [("shell", "input", "tap", "800", "2250")]
    assert phone["lock_at_tap"] == CAR


# AC5
def test_ac5_dry_run_never_taps_or_locks(phone, capsys):
    phonectl.cmd_pay(CAR, dry_run=True)
    assert "DRY RUN" in capsys.readouterr().out
    assert taps(phone) == []
    assert state.load(phone["dir"] / "state.json")["payment_attempt_started"] is None


def test_ac5_live_false_behaves_as_dry_run(phone):
    phone["cfg"]["live"] = False
    save_cfg(phone)
    phonectl.cmd_pay(CAR, dry_run=False)
    assert taps(phone) == []


# AC6
def test_ac6_done_records_order_and_clears_lock(phone):
    phonectl.cmd_pay(CAR, dry_run=False)
    phonectl.cmd_done(CAR, "ORD1", 219)
    st = state.load(phone["dir"] / "state.json")
    assert st["payment_attempt_started"] is None
    assert st["orders"][CAR][0]["order_id"] == "ORD1"


def test_ac6_done_without_matching_flight_refuses(phone):
    with pytest.raises(phonectl.Refused):
        phonectl.cmd_done(CAR, "ORD1", 219)


# AC7
def test_ac7_notify_posts_number_and_text_with_apikey(phone, monkeypatch):
    (phone["dir"] / ".env").write_text("EVOLUTION_BASE_URL=https://evo.example/\n"
                                       "EVOLUTION_APIKEY=k\nEVOLUTION_TO_NUMBER=+91 99999 00000\n")
    sent = {}

    class Resp:
        status = 200
        def __enter__(self): return self
        def __exit__(self, *a): return False

    def urlopen(req, timeout):
        sent.update(url=req.full_url, key=req.get_header("Apikey"), body=json.loads(req.data))
        return Resp()

    monkeypatch.setattr(phonectl.urllib.request, "urlopen", urlopen)
    phonectl.notify("hi")
    assert sent == {"url": "https://evo.example/send/text", "key": "k",
                    "body": {"number": "919999900000", "text": "hi"}}


def test_ac7_notify_without_settings_fails(phone, monkeypatch):
    for k in ("EVOLUTION_BASE_URL", "EVOLUTION_APIKEY", "EVOLUTION_TO_NUMBER"):
        monkeypatch.delenv(k, raising=False)
    assert phonectl.main(["notify", "hi"]) == 1


def test_main_returns_2_on_refusal(phone):
    phone["xml"] = CHECKOUT.replace("Cash on Delivery", "UPI")
    assert phonectl.main(["pay", CAR]) == 2


# --- Blinkit calibration (2026-12-15): real checkout shape ---------------------------------------
BLINKIT = {"package": "com.grofers.customerapp", "pay_button": "^Place Order$",
           "cod_marker": "PAY USING\nPay on Delivery", "total_pattern": "₹\\s*([\\d,]+)\nTOTAL",
           "cod_select_safe": True}
BL_CHECKOUT = (
    '<?xml version="1.0"?><hierarchy><node bounds="[0,0][1080,2400]" clickable="false" package="com.grofers.customerapp">'
    '<node content-desc="Hot Wheels \'23 Ram 1500" text="" bounds="[288,742][808,832]" clickable="false" package="com.grofers.customerapp"/>'
    '<node content-desc="King Krab Doll is available for ₹399, 1 pc" text="" bounds="[720,2036][1018,2100]" clickable="true" package="com.grofers.customerapp"/>'
    '<node content-desc="29, Near Indus Auto, Chromepet, Chennai" text="" bounds="[126,2105][890,2142]" clickable="false" package="com.grofers.customerapp"/>'
    '<node text="PAY USING" content-desc="" bounds="[102,2204][293,2242]" clickable="false" package="com.grofers.customerapp"/>'
    '<node text="Pay on Delivery" content-desc="" bounds="[21,2253][399,2299]" clickable="false" package="com.grofers.customerapp"/>'
    '<node text="" content-desc="" bounds="[420,2185][1059,2316]" clickable="true" package="com.grofers.customerapp">'
    '<node text="₹193" content-desc="" bounds="[441,2206][521,2258]" clickable="false" package="com.grofers.customerapp"/>'
    '<node text="TOTAL" content-desc="" bounds="[441,2258][534,2295]" clickable="false" package="com.grofers.customerapp"/>'
    '<node text="Place Order" content-desc="" bounds="[542,2222][990,2280]" clickable="false" package="com.grofers.customerapp"/>'
    '</node></node></hierarchy>')


@pytest.fixture
def blinkit(phone):
    phone["cfg"]["stores"]["blinkit"] = BLINKIT
    phone["cfg"]["addresses"]["blinkit"] = "Chromepet"
    phone["cfg"]["cars"][0]["max_price"] = 350
    save_cfg(phone)
    phone["xml"] = BL_CHECKOUT
    return phone


def test_cal_total_line_used_not_recommendation_prices(blinkit):
    # ₹399 doll on screen would exceed the ₹350 cap; the real TOTAL is ₹193.
    phonectl.cmd_pay(CAR, dry_run=False)
    assert taps(blinkit) == [("shell", "input", "tap", "766", "2251")]


def test_cal_total_over_cap_refuses(blinkit):
    blinkit["xml"] = BL_CHECKOUT.replace("₹193", "₹451")
    refuses(blinkit, "above this order's cap")


def test_cal_missing_total_refuses(blinkit):
    blinkit["xml"] = BL_CHECKOUT.replace(">TOTAL<", ">SUM<").replace('text="TOTAL"', 'text="SUM"')
    refuses(blinkit, "one order total")


def test_cal_wrong_car_in_checkout_refuses(blinkit):
    blinkit["xml"] = BL_CHECKOUT.replace("Hot Wheels \'23 Ram 1500", "Hot Wheels Quick Chat")
    refuses(blinkit, "not on the checkout screen")


def test_cal_tap_on_total_text_inside_place_order_button_refuses(blinkit):
    with pytest.raises(phonectl.Refused):
        phonectl.cmd_tapxy(480, 2230)  # on "₹193", inside the Place Order button
    with pytest.raises(phonectl.Refused):
        phonectl.cmd_tap("TOTAL")
    assert taps(blinkit) == []


def test_cal_stale_index_tap_checked_against_fresh_screen(blinkit):
    (blinkit["dir"] / "screen.json").write_text(json.dumps([{"i": 0, "text": "Old", "desc": "", "x": 766, "y": 2251}]))
    with pytest.raises(phonectl.Refused):
        phonectl.cmd_tap("0")
    assert taps(blinkit) == []


def test_cal_cod_row_tappable_only_in_calibrated_store(blinkit):
    row = ('<?xml version="1.0"?><hierarchy><node text="" content-desc="Pay on Delivery" bounds="[222,1992][522,2044]"'
           ' clickable="true" package="{pkg}"/></hierarchy>')
    blinkit["xml"] = row.format(pkg="com.grofers.customerapp")
    phonectl.cmd_tap("Pay on Delivery")
    assert len(taps(blinkit)) == 1
    blinkit["xml"] = row.format(pkg="com.zeptoconsumerapp")
    with pytest.raises(phonectl.Refused):
        phonectl.cmd_tap("Pay on Delivery")
    assert len(taps(blinkit)) == 1


def test_cal_container_clickable_does_not_block_whole_screen(blinkit):
    xml = ('<?xml version="1.0"?><hierarchy><node text="" content-desc="" bounds="[0,0][1080,2400]" clickable="true" package="p">'
           '<node text="Add to cart" content-desc="" bounds="[739,2230][1054,2275]" clickable="false" package="p"/>'
           '<node text="Place Order" content-desc="" bounds="[542,100][990,160]" clickable="false" package="p"/>'
           '</node></hierarchy>')
    blinkit["xml"] = xml
    phonectl.cmd_tap("Add to cart")
    assert len(taps(blinkit)) == 1
