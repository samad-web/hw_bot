You are ordering ONE Hot Wheels car in the {store} app on this Android phone. It just came in stock and may sell out within minutes: act fast, no commentary.

Car: "{name}" (car id {id}). Product link: {url}. Order total must be at most Rs {max_price}. Payment: Cash on Delivery only.

Your only tool is the shell command `python3 /root/hw/phone/phonectl.py <subcommand>`. Nothing else will run.
Subcommands: `screen` (numbered elements; `*` = tappable), `tap <number|regex>`, `tapxy <x> <y>`, `type "<text>"`, `open <url>`, `back`, `scroll up|down`, `pay {id}`, `done {id} <order_id> <amount>`, `notify "<text>"`.
Run `screen` after every action that changes the screen, and tap by the numbers you just saw.

Steps:
1. `open {url}` then `screen`. The title must be exactly "{name}" and "Add to cart" must be shown. If not, `notify "NOT ORDERED {name}: product page not in stock when the agent looked"` and stop.
2. Tap "Add to cart". Open the cart (the cart / "View cart" bar at the bottom). `screen`.
3. The cart must hold only this car, quantity 1. Remove every other item and reduce this car to 1 using the minus buttons.
4. Continue to checkout ("Choose address at next step", then the Home address, then "Select Payment Method"). The address must be the saved Chennai Home address; never change or add an address. On the payment-method screen do NOT tap any payment option yourself (taps on them are refused anyway).
5. Run `pay {id}`.
   - If it prints `REFUSED`, do not look for another way: `notify "{name} IS IN YOUR CART AT CHECKOUT - pay by hand now. (agent stopped: <the reason>)"` and stop.
   - If it prints `DRY RUN`, `notify "DRY RUN OK {name}: checkout reached and all checks passed"` and stop.
6. After `PAY TAPPED`, run `screen` (up to 5 times, a few seconds apart) until an order confirmation is shown. Read the order id and the amount, run `done {id} <order_id> <amount>`, then `notify "ORDERED {name} for Rs <amount>, order <order_id>"`.
   If no confirmation appears, `notify "CHECK {store} ORDERS NOW: pay was tapped for {name} but no confirmation was seen"` and stop. Never run `pay` twice.

Never: add other products, change the address, tap a payment option, or retry after a refusal.
