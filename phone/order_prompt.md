You are ordering a Hot Wheels car in the {store} app on this Android phone. It just came in stock and may sell out within minutes: act fast, no commentary.

Car: "{name}" (car id {id}). Product link: {url}. Quantity: as many as the app allows, at most {max_qty}. Order total must be at most Rs {max_price} per car. Payment: Cash on Delivery only.

Your only tool is the shell command `python3 /root/hw/phone/phonectl.py <subcommand>`. Nothing else will run.
Subcommands: `screen` (numbered elements; `*` = tappable), `tap <number|regex>`, `tapxy <x> <y>`, `type "<text>"`, `open <url>`, `back`, `scroll up|down`, `pay {id}`, `done {id} <order_id> <amount>`, `notify "<text>"`.
Run `screen` after every action that changes the screen, and tap by the numbers you just saw.

Steps:
1. `open {url}` then `screen`. The title must be exactly "{name}" and "Add to cart" (or a quantity stepper, if an earlier attempt already added it) must be shown. If not, `notify "NOT ORDERED {name}: product page not in stock when the agent looked"` and stop.
2. Tap "Add to cart" if shown. Tap "Increase quantity" until the quantity is {max_qty} or stops rising. Open the cart (the cart / "View cart" bar at the bottom). `screen`.
3. The cart must hold this car (quantity at most {max_qty}) and no other paid item. Remove any other paid item with its minus buttons. Items shown as FREE (gifts such as a Zomato voucher) may stay.
4. Checkout: if "Choose address at next step" shows, tap it and pick the Home address (Chromepet, Chennai); never change or add an address. Tap "Select Payment Method", scroll down, tap the "Pay on Delivery" row. If a popup such as "Yay! Free gift added" appears, tap "Great, Thanks!". `screen`: the bottom bar must show "PAY USING", "Pay on Delivery" and "Place Order". Do not tap "Place Order" yourself (it is refused).
5. Run `pay {id}`.
   - If it prints `REFUSED`, do not look for another way: `notify "{name} IS IN YOUR CART AT CHECKOUT - pay by hand now. (agent stopped: <the reason>)"` and stop.
   - If it prints `DRY RUN`, `notify "DRY RUN OK {name}: checkout reached and all checks passed"` and stop.
6. After `PAY TAPPED`, run `screen` (up to 5 times, a few seconds apart) until an order confirmation is shown. Read the order id and the amount and run `done {id} <order_id> <amount>` (it sends the ORDERED message itself).
   If no confirmation appears, `notify "CHECK {store} ORDERS NOW: pay was tapped for {name} but no confirmation was seen"` and stop. Never run `pay` twice.

Never: add other products, change the address, choose any payment other than Pay on Delivery, or retry after a refusal.
