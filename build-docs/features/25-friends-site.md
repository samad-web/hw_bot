# F25 — Friends' site

## Purpose
User (2026-12-19): scout several locations; a page to share with friends, with a login from the owner, where they set their location and cars and can donate; the owner messages them from their own WhatsApp.

## Architecture
- `phone/friends.py`: own process on 127.0.0.1:8098, public only through a Cloudflare quick tunnel.
- Login: a personal link (256-bit token, only its SHA-256 is stored) sets an HttpOnly/Secure cookie. The owner adds, removes and re-links friends in the control page.
- `friends.json` is written only by the control page, `scout/<id>.json` only by this process.
- Every 3 minutes each friend's cars are read for their location; a WhatsApp goes out when a car comes into stock (at most every 6 h per car).
- Donations: a UPI link to the owner's UPI ID. No payment passes through the page.

## Decision: alert only
The site never orders for a friend: one phone has one Blinkit account, and COD orders to other people's doors would be in the owner's name and at the owner's risk. Friends buy in their own app.

## Limits
- 10 friends, 5 cars each, 3 s between requests. 403/429: pause 15 min, doubling to 2 h.
- A friend keeps name, number, location to about 100 m, cars. "Delete my location and cars" removes the last two; Remove in the control page removes everything.
- The quick-tunnel address changes when the bot restarts: then use "Send new link". A fixed address needs a domain.

## Acceptance criteria
1. No link, a wrong link or a removed friend shows nothing.
2. A friend sees and changes only their own data; other sites cannot post for them.
3. Location, add, remove, alerts off and delete work; bad links give a clear message.
4. One WhatsApp per restock, only to that friend.
5. Nothing in this process can order.
