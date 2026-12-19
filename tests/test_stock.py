"""F24/F25 stock from the product page. Shapes copied from real pages (2026-12-19)."""
import pytest

from phone import stock


def page(prid="1494279", inventory=3, state="available", lat=12.9516, name=r'Hot Wheels \u0027 67 \"X\" & Co'):
    other = ('"common_attributes":{"badge":"","currency":"INR","inventory":9,"merchant_id":1,"mrp":5,"price":5,'
             '"product_id":"999","ptype":"Toy","quantity":1,"state":"available","type_id":1}')
    return (f'"url":"https://blinkit.com/prn/slug/prid/{prid}","name":"{name}"}} {other} '
            f'"common_attributes":{{"badge":"","currency":"INR","inventory":{inventory},"merchant_id":51625,"mrp":179,"price":179,'
            f'"product_id":"{prid}","ptype":"Die Cast Car","quantity":1,"state":"{state}","type_id":18890}} {other}'
            f'"location":{{"coords":{{"isDefault":false,"lat":{lat},"lon":80.1462,"locality":"Chennai"}}}}')


def test_reads_this_product_not_the_recommended_ones():
    got = stock.read_page(page(), "1494279", 12.9516, 80.1462)
    assert got == {"name": "Hot Wheels ' 67 \"X\" & Co", "price": 179.0, "left": 3, "state": "available", "in_stock": True}


@pytest.mark.parametrize("inventory,state", [(0, "available"), (0, "out_of_stock"), (4, "coming_soon")])
def test_only_available_with_units_counts_as_in_stock(inventory, state):
    assert stock.read_page(page(inventory=inventory, state=state), "1494279", 12.9516, 80.1462)["in_stock"] is False


@pytest.mark.parametrize("text", ["<html>Just a moment...</html>", page(lat=28.61), page(prid="5")])
def test_blocked_wrong_place_or_other_product_is_unreadable(text):
    with pytest.raises(stock.Unreadable):
        stock.read_page(text, "1494279", 12.9516, 80.1462)
