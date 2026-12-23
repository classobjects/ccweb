# Store payments, messages and offers

*2026-12-10*

The web store takes payment, charges shipping and sales tax, lets a
registered buyer message the owner, and lets them make an offer on a
listing, eBay style. Built as four releases, in order, each usable on its
own.

## Intent

- Buyers pay in the store by **PayPal, Venmo or credit card**, instead of
  paying outside the system after checkout.
- A store listing can be priced high on purpose, to invite offers. A buyer
  makes an offer; the owner accepts, declines or counters; the buyer may
  answer the counter the same way. An offer at or above the listing's
  minimum offer (`listing.minimum_offer`, already live) is accepted at once,
  without the owner.
- A buyer can message the owner, before buying (a question about a
  listing, as eBay allows) or about an order or offer: to ask for combined
  shipping, say.
- As on eBay, **nothing is charged when an offer is made**. The buyer must
  already have a payment method saved and ready; it is charged when an offer
  is accepted, by either side.
- The owner hears of every offer by email, at the owner's address
  (`SHOP_OWNER_EMAIL`, `wnmills3@classobjects.com` on classobjects). The
  buyer hears of every answer.

## Goals

1. A buyer account holds everything a purchase needs: name, verified email,
   phone, and a US shipping address.
2. Every store order carries its items subtotal, shipping, sales tax and
   total, each its own figure.
3. Checkout is paid in the store, and the order is `paid` when the payment
   is captured.
4. A buyer and the owner exchange messages in the store and the console,
   each new message mailed to the other side.
5. Offers and counters run with a 48-hour clock per step, automatic
   acceptance at the minimum, and email at every step.
6. The owner refunds from the console, and sees payments, refunds and
   disputes made on PayPal's side on the order.

## Non-goals

- Shipping outside the United States. Tax and flat-rate shipping are
  defined for US addresses only; a non-US address is refused, with a
  message to contact the owner.
- Live postage rates, labels or tracking from a carrier.
- Tax for states other than the owner's. Collection elsewhere starts only
  past thresholds the store is far below; that changes in settings, not
  here, if it ever applies.
- Offers on auction listings, on lots, or on any platform but the store.
- Password reset by email (the mail it needs is built here; the feature can
  follow).
- Partial captures, layaway, or holding funds (authorization) for an offer.
- Replying to a message by email, attachments in messages, and public
  questions and answers shown on a listing.

## Anti-goals

- **No card number, CVV or bank detail ever reaches ccwebdb.** Payment
  details are typed into PayPal's own fields; the server stores only
  PayPal's token for a saved method and a display hint ("Visa ending 4242",
  a PayPal email, a Venmo username).
- **No charge the buyer has not agreed to.** A saved method is charged only
  for an accepted offer, at the agreed price plus the shipping and tax shown
  to the buyer before they made or accepted it.
- **No silent money state.** Every payment, failed charge, refund and
  dispute is recorded on its order and visible in the console; nothing moves
  money that the order history does not show.
- An offer flow that buyers can use to spam the owner. Offers need a
  verified account with a saved payment method, and are capped (below).

## Constraints

- **Payment provider: PayPal**, one integration for all three methods. Its
  JavaScript SDK draws the PayPal, Venmo and card buttons and fields; its
  REST API creates and captures orders, saves methods (the *vault*) and
  refunds. Saving Venmo without a purchase is in PayPal's v6 SDK; whether
  the owner's business account gets it is PayPal's decision at approval.
  **Venmo is therefore optional everywhere**: when PayPal does not offer it
  to the account, the button is simply absent.
- The owner needs a **PayPal Business account with saved payment methods
  (vault) approved**. Development and tests use PayPal's sandbox.
- **Mail** goes out through the Stalwart server on classobjects, by SMTP
  submission. No mail code exists in the backend today.
- Every new setting follows the project's rule: a field in
  `backend/app/config.py` (or `runtime_settings.py` for script-facing
  values) with a safe default, and a line in `.env.example`. Secrets (PayPal
  client secret, SMTP password) live only in `.env`.
- `docs/system-administration.md` states that nothing in ccwebdb moves
  money. That sentence changes with release 2.

## Approaches considered

**How the server talks to PayPal.**

- **A. PayPal's REST API directly, through `httpx`** (already a backend
  dependency), wrapped in one module, `app/paypal.py`. No new package;
  every call is visible and testable with `httpx.MockTransport`; only the
  dozen calls this needs. **Chosen by the owner.**
- B. PayPal's Python server SDK. Less code, but a new dependency that lags
  PayPal's newest features, which is where saving Venmo lives.
- C. Braintree. Vaulting and Venmo built in, but a second merchant account
  and a heavier signup.

**Charging an offer.** Authorizing (holding) the buyer's money when the
offer is made was considered and dropped: PayPal guarantees a hold for only
three days, and eBay itself charges only on acceptance. The saved method is
charged then instead.

**Shipping.** Flat rate per order plus USPS's published fee to cover the
items' value, chosen by the owner over a price per listing and live carrier
rates. The fees are kept in the code by effective date, not fetched: a slow
or changed page must not block or misprice a sale.

## Release 1: buyer accounts and order totals

### Accounts

- Registration stays name, email and password. Before a buyer can check
  out, save a payment method or make an offer, the account must have:
  - a **verified email**: a link mailed at registration (and on request)
    marks it verified;
  - a **phone**;
  - a **US shipping address** (`address`, kind `shipping`; the `customer`
    row is created when the account first needs one, as today).
- A store **Account** page edits name, phone and the shipping address, and
  resends the verification link.

### Mail

- `app/mail.py` sends through SMTP submission (`SMTP_HOST`, `SMTP_PORT`,
  `SMTP_USERNAME`, `SMTP_PASSWORD`, `MAIL_FROM`, `SHOP_OWNER_EMAIL`).
- Mail is written to an **outbox table** in the same transaction as the
  change it reports, and sent after commit by a sender in the API process
  that retries with backoff. A mail server that is down delays a notice; it
  never fails or rolls back a sale. Sent and failed rows stay for the
  console to show.
- Unset `SMTP_HOST` (development, tests) leaves mail in the outbox unsent.

### Shipping and tax

Settings, all with defaults that charge nothing:

| Setting | Meaning |
|---|---|
| `SHOP_SHIPPING_FLAT` | the charge per order |
| `SHOP_USPS_INSURANCE` | whether USPS's fee to cover the items subtotal is added (`app/usps_fees.py`): none to $100, insurance to $2,200, Registered Mail above; over $50,000 the shop refuses the order |
| `SHOP_TAX_STATE` | two-letter state whose shipping addresses are taxed; unset means no tax |
| `SHOP_TAX_RATE` | a fraction (`0.0635`), bounded like `SALES_TAX_RATE` |
| `SHOP_TAX_SHIPPING` | whether shipping is taxed |
| `SHOP_TAX_EXEMPT_KINDS` | `item_kind` codes not taxed (bullion, say) |

The owner's accountant supplies the state, rate and exemptions. One
function, `app/order_totals.py`, computes subtotal, shipping, tax and
total from lines and an address; the cart, checkout, offers and the console
all call it, so a buyer is never shown one total and charged another. Tax
is rounded half-up to the cent on the taxable sum, not per line.

### Orders

- `sales_order` gains `subtotal_amount`, `shipping_amount` and
  `tax_amount` (numeric(12,2)), with `total_amount` their sum
  (a check). `insurance_amount` says how much of the shipping is insurance.
  Existing orders migrate with subtotal = total and zeros;
  orders recorded from other platforms keep zeros, as their fees and
  shipping are recorded separately today.
- Checkout requires the account to be complete, sets the order's shipping
  address, and shows the four figures before the buyer confirms. Orders are
  still paid outside the system in this release.
- Revising an order in the console recomputes shipping and tax.
- **Orders entered from the console** (`placed_by` a manager, for a buyer
  on the phone or in person) skip the account checks and, in release 2,
  payment: they stay paid outside the system, as today.
- Existing customer accounts are marked email-verified by the migration;
  only accounts registered after release 1 verify.

### Tax details (owner's call; confirm with the accountant)

- With `SHOP_TAX_SHIPPING` on, shipping is taxed in proportion to the
  taxable share of the items subtotal, so an all-exempt order pays no tax
  on shipping.
- A lot is exempt only when every member's kind is exempt; otherwise it
  is taxed whole.

### What the reports count

- Sales tax is money held for the state, never revenue. The selling
  report's gross stays the items' prices, summed per share
  (`sales_order_item_share.amount`), so neither tax nor shipping enters
  it. An item's net is its order's subtotal plus shipping charged, less
  fees (and less refunds, once they exist); tax is never in it. Shipping
  charged sits beside the shipping cost already recorded, so it nets out.
- Figures for orders recorded before release 1 are unchanged, since their
  subtotal equals their total.

## Release 2: payments

### Checkout

- The buyer is present, so checkout uses PayPal's ordinary order flow: the
  server creates a PayPal order for the total, the buyer approves it in
  PayPal's buttons or card fields, and the server **captures** it. A
  successful capture makes the store order `paid` and records the payment
  (PayPal order and capture ids, method, amount, time).
- The store order is placed (stock taken, `pending`) when the buyer starts
  paying. A **sweep** (every 60 seconds, in the API) takes one the buyer
  abandons after `SHOP_PAYMENT_TIMEOUT` (default 30 minutes): it asks
  PayPal first, records a payment PayPal already took (even one refunded
  since; flagged, not marked paid, when the order was canceled meanwhile),
  notes a capture PayPal holds as pending and leaves it, and otherwise
  voids the payment, cancels the order and returns its stock.
- At checkout a buyer paying by card may tick **Save this card for next
  time** (PayPal's save-during-purchase). PayPal advises against saving a
  PayPal account during a purchase, so that is offered on the Account page
  only.
- A payment PayPal holds as pending is written down once (a history line,
  and the attention "Payment pending at PayPal: do not cancel" unless the
  order has one); the console lists it as pending and the buyer's order
  says so. The order cannot be canceled by hand or abandoned meanwhile.
  The buyer is mailed when it clears, and the note goes when it clears or
  fails. A decline lets the buyer try another method on the same order; a
  denial closes the payment and needs a new checkout.

### Saved payment methods

- The **Account** page lists saved methods by their display hint, adds one
  without a purchase (PayPal's save-without-purchase flow: setup token,
  buyer approval, payment token), and removes one (deleted at PayPal too).
  It can make one the default.
- A PayPal account or a card can be added there. **Venmo can be paid with at
  checkout but not saved**: PayPal documents saving Venmo only for its v6
  SDK, which is a follow-up.
- Stored per method: the PayPal payment-token id, the kind (`paypal`,
  `venmo`, `card`), the display hint, and which one is the default; PayPal's
  customer id for the buyer is kept on the customer. Nothing else.

### Order status and payments

- An order holding a PayPal capture becomes `paid` and `refunded` only
  from PayPal: by capture, by the console's Refund, or by webhook. Its
  status dropdown no longer offers them.
- Every other order (other platforms, console-entered, paid outside)
  keeps setting them by hand, as today.

### Refunds, disputes, notifications

- The console's order view gains **Refund**: full or a stated amount, sent
  to PayPal against the capture. A full refund sets the order `refunded`; a
  partial one is recorded on the order and leaves its status. Every refund
  carries a PayPal request id built from the payment and the attempt, so a
  retry after a timeout replays the same refund rather than making a second.
- PayPal **webhooks** (`POST /api/paypal/webhook`) are verified with
  PayPal's signature check before anything is read, and handled once each
  (event id kept). The events handled are `PAYMENT.CAPTURE.COMPLETED`,
  `.DENIED` and `.REFUNDED`, and `CUSTOMER.DISPUTE.CREATED`, `.UPDATED` and
  `.RESOLVED`; any other is stored and ignored. They record captures
  completed or denied, refunds made on PayPal's site, and disputes opened or
  resolved; a dispute flags the order and mails the owner. A denied capture
  leaves the order `pending` and flagged for the owner.
- What PayPal took is compared with the order's total: a difference is
  recorded and flags the order, never refused. An order cannot be revised
  while its checkout is open.
- A refund of a payment that came after the order was canceled leaves the
  order canceled; refunded in full, its attention note clears.
- A full refund of an order not yet shipped returns its stock, by the
  path order cancellation already uses. A refund made on PayPal's own site
  cannot be refused, so it records the money, flags the order, and mails
  the owner to decide about the stock.
- An order carries an **attention** note: why the owner must look at it (a
  dispute, a refund made on PayPal, a payment that arrived after the order
  was canceled). The console lists the orders carrying one (an
  administrator's filter) and **Mark handled** clears it. Every payment,
  refund, dispute and flag is a line in the order's history.
- The Sales report's net takes off the refunds made on an order, once per
  order, beside the fees: at the amount PayPal returned, sales tax refunded
  with it included, in the month the order falls in.

Known limits, each documented for the owner in
`docs/system-administration.md`:

- A refund PayPal reports `PENDING` that later fails is not revisited.
- `PAYMENT.CAPTURE.REVERSED` is not handled yet (stored and ignored): a
  follow-up.
- `PAYMENT.CAPTURE.PENDING` is not subscribed yet: a follow-up. A pending
  capture is known only from the capture route or the sweep.
- A console refund that PayPal's notification records first shows no admin
  name.
- A capture recorded from a notification shows its method as PayPal, with no
  hint.
- PayPal keeps request ids for a limited time; a console refund that keeps
  answering "may have been made" is settled by checking PayPal and waiting
  for the notification.

### Settings

`PAYPAL_ENV` (`sandbox` or `live`), `PAYPAL_CLIENT_ID`,
`PAYPAL_CLIENT_SECRET`, `PAYPAL_WEBHOOK_ID`, and `SHOP_PAYMENT_TIMEOUT`.
Unset `PAYPAL_CLIENT_ID`, payments are off and the shop behaves as in
Release 1.

## Release 3: messages

- **One conversation per buyer**, between that buyer and the owner
  (`uq_conversation_customer`). A buyer is a customer whose login is a
  store account; a customer with no login has none. Each message may name
  what it is about: a listing, an order or an offer, never more than one.
  Any buyer with a verified email may write, before buying included (*Ask a
  question* on a listing's page, as on eBay); an unverified buyer can read
  but not send.
- **Plain text, 1 to 4,000 characters** after trimming, counted in
  characters, not bytes. No attachments, no markup: the store and the
  console show a message as text, never as HTML, and a long unbroken word
  wraps inside its bubble.
- **What a message names.** A buyer may name only a listing the store
  has on sale now and only their own order; anything else, an ended or
  paused listing included, is answered 404 `Not found`, as a missing id is,
  so a buyer learns nothing about other buyers or about what was taken off
  sale (the catalog answers such a listing 410 and shows nothing of it). A
  buyer names only their own offer, the same 404 otherwise. The owner may
  name any listing and only the buyer's own orders and offers.
- **Routes.** Every rule lives in `app/messaging.py`; the routers are thin.
  - Store, for a signed-in customer: `GET /api/messages` (newest page, or
    the page before `?before=`), `POST /api/messages`,
    `POST /api/messages/read` and `GET /api/messages/unread`.
  - Console, for a manager: `GET /api/conversations`,
    `GET /api/conversations/{id}` (paged by `?before=` too),
    `POST /api/conversations/{id}/messages` and
    `POST /api/conversations/{id}/read`.
  - Console, on the customer: `POST /api/customers/{id}/conversation` opens
    the customer's conversation (409 when the customer has no store login),
    and `PUT /api/customers/{id}/blocked` blocks or unblocks.
- **Store:** a **Messages** page in the account, with the number of unread
  messages beside its link; **Ask a question** on a listing's page and
  **Message the seller** on each order, which open it with that listing or
  order named (removable before sending). A buyer who cannot write sees why
  where the box would be.
- **Console:** a **Messages** page listing conversations, those with
  unread messages first, and one page per conversation; **Messages** on the
  customer's row in People opens theirs. The owner's read position and the
  buyer's are separate (`owner_read_to`, `buyer_read_to`): opening a thread
  moves only the reader's own, never backwards. A reply moves the sender's
  own only when the sender had nothing unread, so a message the sender never
  saw is not marked read; the page then fetches the newest page after a send
  and marks read through what it shows.
- **Mail is a notice, not the message.** It names who wrote and links to the
  conversation; it never contains the message text. A buyer's message goes
  to `SHOP_OWNER_EMAIL` (unset: no mail); the owner's goes to the buyer's
  login email, only when verified. One notice goes per run of unread
  messages: none when the recipient already has an unread message from that
  side. Mail is queued in the message's own transaction and never fails or
  rolls back the message.
- **Limit:** a buyer may send at most `SHOP_MESSAGES_PER_DAY` messages
  (default 20, 1 to 1000) in any rolling 24 hours, counted from the stored
  messages under the conversation's row lock, so two sends at once cannot
  both pass the last place. Over it: 429 `You can send at most N messages
  a day`. The owner is not limited.
- **Blocking:** `customer.blocked_at`. A blocked buyer can still read; a
  send is refused 403 `Messages to the seller are turned off for this
  account`. The owner may still write to them. The same column stops
  offers (release 4).

## Release 4: offers

### Who and where

- A buyer with a complete, verified account and a default saved payment
  method may make an offer on an **active, fixed-price store listing of one
  item** that **accepts offers** (`listing.accepts_offers`, set in the offer
  dialog and the Listings edit window; default off). A lot listing never
  takes offers, and neither does a listing on another platform or an
  auction (`ck_listing_accepts_offers` holds the format half).
- **Offers need payments on** (`PAYPAL_CLIENT_ID` set). With payments off
  the store shows no Make an offer, and making, countering and accepting an
  offer are refused 503; declining and withdrawing still work.
- The offer is **below the price in effect** (the discount price during a
  sale, the price otherwise): an offer at or above it is refused, 422
  `Offer less than the price, or buy it now`. Shipping and tax are computed
  with `order_totals` from the buyer's address and shown, with the total
  that would be charged, before the buyer sends it.
- **A blocked buyer** (`customer.blocked_at`) cannot make or counter an
  offer or accept one, 403 `Offers to the seller are turned off for this
  account`. They may still withdraw or decline, which only ends one, and pay
  an order an accepted offer placed: they owe it.
- **Each step stores its figures and the address they were computed
  for.** Acceptance charges exactly the accepted step's figures and ships
  to that address, however long the answer took and whatever settings or
  address changed meanwhile.

### The negotiation

An **offer** is one buyer's negotiation on one listing; its **steps** are
the amounts each side has put forward, oldest first.

| Step's state | Who must answer | Answers |
|---|---|---|
| from the buyer | the owner | accept, decline, counter |
| from the owner (counter) | the buyer | accept, decline, counter |

- Each step expires **48 hours** after it is made. An expired step ends the
  offer as expired. A buyer may withdraw their own unanswered step.
- **A buyer's step at or above `minimum_offer` is accepted at once**, by
  the system, as if the owner had. Below it, or on a listing with no
  minimum, it waits for the owner.
- A counter must move toward the other side: the owner's below their last
  counter and above the buyer's last step; the buyer's the reverse.
- Caps: one open offer per buyer per listing; at most three offers per
  buyer per listing in total; at most five steps from each side per offer.

### Acceptance

- Accepting, by either side or by the minimum, takes the listing's stock
  with `order_writes.place_order` at the agreed price, then **charges the
  buyer's default saved method** for the total, in the same request.
- The listing is left exactly as a checkout sale leaves it (stock taken),
  so cancellation and refund return stock the same way for both. **The
  other open offers are declined only when no stock is left** (reason
  `The item sold to another buyer`); on a listing with stock remaining they
  stay open. Charged: the order is `paid`, each side told once, in the
  offer's own words (no checkout receipt beside it).
- Refused (a PayPal decline such as an expired card or insufficient funds,
  or no default method left): the order stays `pending` with the stock held,
  the offer stays `accepted`, and the buyer is mailed to fix or change the
  method. They get **48 hours** from the acceptance (`PAY_HOURS`) to pay
  from the Orders page, where **Pay now** opens a PayPal order for the
  existing order (`POST /api/payments/orders/{id}/pay`; the existing capture route
  then takes the money). After that the order is canceled, the stock
  returned, and the listing takes offers again. The owner is told either
  way. Only PayPal's own decline issues (`REFUSED_ISSUES`) count as a
  refusal; any other failure, or no answer, is **unclear**: the order is
  flagged `Charge for offer N not confirmed: check PayPal` and the payment
  sweep sends the charge again, for `RESEND_HOURS` (3). While it awaits
  PayPal the order carries `charge_pending` and no `pay_by`, so the store
  says PayPal has not yet confirmed it and offers no **Pay now** (nor while
  any payment of it is `created`). A capture PayPal held as PENDING and
  then denied is a refused charge too: the buyer is told to pay. A refusal
  that comes after the 48 hours cancels the order at once, its mail naming
  the refusal. The answer to making an offer carries the order's
  `order_status`, `pay_by` and `charge_pending`, so the store says at
  once whether payment is needed.
- **Charging the saved method** is one PayPal call: a CAPTURE order whose
  `payment_source` names the vault id, captured in the same call; a card
  also carries `stored_credential` (`MERCHANT`, `UNSCHEDULED`,
  `SUBSEQUENT`). Its request id is `offer-charge-{offer id}-{attempt}`, so a
  resend replays the first answer rather than charging twice.
- **A listing that leaves sale declines its open offers** (reason `The item
  is no longer for sale`, both sides mailed): ended or paused by whichever
  path, or sold out by checkout, a recorded sale or an order revision.
  Turning `accepts_offers` off refuses new offers only; open ones run their
  course.
- **Each accepted offer is its own order and pays its own shipping**, as
  separate eBay purchases do. A buyer who wants shipping combined asks the
  owner, who refunds the difference (release 2's Refund) when the items ship
  together. Orders are never merged automatically.

### Where each side acts

- **Store:** Make an Offer on the listing's page (beside release 3's *Ask
  a question*); an **Offers** page in
  the account showing each negotiation and its clock, with accept,
  decline, counter and withdraw, and **Pay now** on the Orders page for an
  order an accepted offer placed and the saved method did not pay.
- **Console:** an **Offers** page (Selling), open ones first with time
  left, with accept, decline and counter, and the total shown before
  Accept; the item's Offers panel counts the open ones per listing and
  links to them.
- A message may name an offer (`message.buyer_offer_id`); the Offers pages
  link to the conversation about one.
- **Mail:** every step mails the side that must answer, with a link to act
  on it; every ending mails both.
- **Routes.** Every rule lives in `app/buyer_offers.py`; the routers are
  thin, commit on success and roll back a refusal -- except the one that
  has just ended the offer as expired (`OfferRefused.keep_writes`),
  committed first so the expiry and its mail stick. What they show is read by the clock: an open offer whose step has
  run out shows as expired, with nobody to answer, before anything ends it.
  - Store, for a signed-in customer: `GET /api/my-offers` (open first, then
    newest), `POST /api/my-offers/quote`, `POST /api/my-offers` with the
    total the quote showed, and `POST /api/my-offers/{id}/counter` (with
    the total shown), `/accept`, `/decline` and `/withdraw`. With
    payments off, offering, countering and accepting are 503.
  - Console, for a manager: `GET /api/buyer-offers` (`status=open|ended`,
    `listing_id`, `item_id`, `offer_id` for one offer, as a message about
    it links to; open first, soonest to run out, then newest; paged),
    `POST /api/buyer-offers/{id}/counter`, `/accept` and `/decline`. With
    payments off, countering is 503, as the store's.
  - The catalog's detail carries `accepts_offers` and the signed-in
    buyer's `open_offer_id`. `accepts_offers` is set when offering or by
    a listing edit, only on a fixed-price store listing of one item; turning
    it off leaves open offers to run their course.

### Expiry

A sweep in the API process (`app/offer_sweep.py`), every minute while
payments are on, ends steps whose 48 hours have passed and cancels unpaid
accepted orders past their 48 hours. Every read also treats a step past its
time as expired, so a late sweep never lets one be accepted.

The payment sweep leaves an accepted offer's order alone within its 48
hours: it voids an abandoned checkout payment on it but does not cancel the
order, so the 30-minute checkout timeout cannot cut the buyer's window
short. A charge PayPal never confirmed (the payment still under its
placeholder id) is never read at PayPal or abandoned; it is sent again
under the same request id each pass until it settles, for 3 hours
(`RESEND_HOURS`, well inside PayPal's request-id retention), then left,
logged once, for the owner to settle with PayPal. The offer sweep
leaves an order with a payment `captured` or `created` to the payment sweep.

### Data

- `buyer_offer`: `listing_id`, `customer_id`, `status`
  (`open`, `accepted`, `declined`, `expired`, `withdrawn`), `created_at`,
  `ended_at`, `ended_reason` (the words both sides see), `sales_order_id`
  (set on acceptance) and `charge_attempts` (the charge request id's
  counter). A partial unique index, `uq_buyer_offer_open`, allows one open
  offer per buyer per listing.
- `buyer_offer_step`: the offer's steps, oldest first: `from_owner`,
  `amount`, `subtotal`, `shipping`, `insurance` (part of the shipping), `tax`,
  `total`, the `shipping_address_id` they were computed for, `created_at`, `expires_at` and `made_by_id`.
- `listing.accepts_offers` and `message.buyer_offer_id`; a message names at
  most one of listing, order and offer (`ck_message_one_subject`).
- The payment of a saved-method charge keeps the vault token it charged
  (`payment.paypal_token_id`).

### Known limits

- The saved-method charge's request is unconfirmed until the PayPal sandbox
  run, as release 2's vault calls are.
- Replay safety rests on PayPal keeping the request id; past that, an
  unclear charge resent could charge twice, and the owner checks PayPal.
- Which PayPal issues count as a decline is the shop's reading
  (`REFUSED_ISSUES`).

## Left to the builder

- The outbox sender's retry schedule, and the sweep's mechanism (lifespan
  task or similar), within the behavior above.
- Mail wording and layout, plain text first.
- The order and placement of store and console screens, within
  `docs/ui-guide.md`'s conventions and the no-horizontal-scroll rule.
- Test structure, with PayPal faked at the `httpx` transport and one
  opt-in test against the sandbox.
