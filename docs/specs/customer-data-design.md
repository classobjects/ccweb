# Customers' own data: a copy, and deletion

A buyer can take a copy of everything the shop holds about them, and can
have it deleted. The owner can do both for someone who asks by email or has
no sign-in. Data-protection law in the EU and the UK gives people these
rights; the shop gives them to everyone.

The code is `backend/app/customer_data.py`; the pages are the shop's
**Account** page (*Your data*) and the console's **People → Customers**.

## Approaches

| Approach | Trade-off |
|---|---|
| **Delete what is personal, keep the sale, age the name out** (chosen) | the tax record stays whole; the name and address go on their own once no longer needed. Needs a daily sweep |
| Delete every row, orders included | simplest to explain, but destroys the sales and tax records |
| Blank the name everywhere at once | no sweep, but an order could no longer show whom it was sold to if a tax office or a dispute asks |

## The copy

One JSON file, `GET /api/account/data` or `GET /api/customers/{id}/data`:
account, customer record with the owner's notes, addresses, orders with
their items and payments, messages, offers, saved payment methods, and the
emails the shop sent.

Left out: the password's hash, and PayPal's tokens and reference numbers.

**An unconfirmed email address proves nothing.** Someone may register
another person's address. Mail to an unconfirmed address is therefore never
in the copy: it may be that person's, and it holds the link that would
confirm the address. Deleting such an account deletes only the mail sent
since it was opened.

## Deletion

`POST /api/account/delete` asks for the password again; five wrong ones in
15 minutes are the limit. `POST /api/customers/{id}/delete-data` is the
manager's.

**Refused (409) while something is undecided:**

- an order is pending, paid or packed;
- a PayPal payment is pending or in dispute;
- the sign-in is a manager's;
- the customer is a platform's undisclosed buyer, who is no one.

**What happens to each thing:**

| Data | Outcome |
|---|---|
| Sign-in, email, phone, the owner's notes, PayPal's customer id | deleted |
| Messages, offers, the shop's copies of mail sent to them, and of its own notices naming them | deleted |
| Their email or Venmo name on a payment or in an order's history | replaced by *the customer* or the kind of payment; a card's last digits stay with the order |
| Saved payment methods | removed at PayPal, then here |
| Addresses no order uses | deleted |
| Orders and payments | kept |
| Name, and the address on each order | kept for `SHOP_ORDER_NAME_YEARS` (7) after the order, then removed |
| A canceled order that was never paid | not a sale: it stops needing the name at once |
| An order sold on a platform | stops needing the name at once: the platform holds that tax record. A platform username always goes |

A customer no order or auction lot names is deleted outright. Otherwise the
row stays with `erased_at` set, and with `contact_removed_at` once the name
has gone too; it is then called *Deleted customer*. An erased customer cannot
be edited, written to or given a new order.

Seven years is a cautious choice, not a figure from a statute.

**PayPal first.** Saved methods are removed at PayPal with no lock or
transaction held, then the customer's row is locked and every refusal is
checked again. PayPal failing leaves everything in place (502). A token
PayPal no longer knows counts as removed, so asking again finishes the job.

**A request already running** cannot write data back. The Account page's
writes and the deletion lock the sign-in's row, so a late write finds it gone
(401); a payment method PayPal has just saved is removed there again.

**An order moved between customers** records each as their number and name
(`#12 Ada Lovelace`). The name is found by the number, never by its text,
which another customer may share.

**The owner's notice** gives the customer's number, never the name. A
restored backup holds the person again, and the notice says whom to delete
again. The customer is sent no mail: their address is already gone.

## The daily sweep

`customer_data.run_sweeper` runs in the API process, ten minutes after
start-up and then daily. It

- removes the name and address from each deleted customer's orders that have
  reached their age. A customer who still has an account keeps theirs;
- deletes the shop's copies of mail older than `SHOP_MAIL_KEEP_DAYS` (90).

The shop's Privacy page states both periods in words. A change to either
setting changes that page.

## Not covered

- Backups keep deleted data until they are replaced.
- Whether the shop needs a representative in the EU is a legal question for
  the owner.
