# NewsMAN Connector for Frappe and ERPNext

Connects a Frappe site to [NewsMAN](https://www.newsman.com) (email and SMS marketing):

- **Contacts** that have an email address are sent to a NewsMAN list.
- **Sales orders** (with ERPNext) are sent to NewsMAN remarketing.
- **Unsubscribes, spam complaints and hard bounces** reported by NewsMAN are recorded in Frappe.
- The **NewsMAN tracking script** can be added to the website pages.
- The **email of the site** can be sent through NewsMAN instead of an SMTP server.

Everything is switched off after the install: nothing leaves the site until you switch a
feature on in **NewsMAN Settings**.

The app works on Frappe alone. The sales order feature appears when ERPNext is installed.

- Frappe 16 (tested with Frappe 16.63 and ERPNext 16.62)
- Python 3.14, the version Frappe 16 runs on
- In English and Romanian (`newsman_connector/locale`; Frappe compiles the translations when
  the site is built or migrated)
- Built on the NewsMAN Python SDK (`newsman-sdk`), which bench installs with the app

## Install

```bash
cd ~/frappe-bench
bench get-app https://github.com/Newsman/newsman-bridge-frappe
bench --site <site> install-app newsman_connector
```

`newsman-sdk` is not on PyPI yet: install it from GitHub into the environment of the bench
before `bench get-app`:

```bash
./env/bin/pip install "git+https://github.com/Newsman/newsman-sdk-python"
```

The sync runs from the Frappe scheduler, in the `long` queue. The scheduler has to be enabled
and the workers have to run, as on any production bench:

```bash
bench --site <site> enable-scheduler
```

## Settings

Open **NewsMAN Settings** in the desk (type its name in the search bar). Only a System Manager
can open it.

| Field | What it is |
|---|---|
| API key | The API token of your NewsMAN account, written as `<user id>-<api key>` (NewsMAN: Account > API). It is stored encrypted, as a password. |
| List | The NewsMAN list the site works with. Save the API key first: the field is then filled with the email lists of the account. |
| Test connection | Asks NewsMAN for the lists of the account and tells you whether the key and the chosen list are right. |
| Send contacts to the list | Switches the contact sync on. |
| Which contacts | "All contacts", or "Contacts of customers and leads" to leave out suppliers, users and other contacts. |
| Send submitted sales orders to NewsMAN remarketing | Switches the order sync on (ERPNext). |
| Send all orders now | The first load: sends every submitted sales order, in the background. |
| Sync now | Runs now, in the background, what the scheduler runs every hour. |
| Last sync | What the last run did, or why it failed. A failure is also kept in the Error Log. |
| Accept the webhook calls of NewsMAN | Switches the webhook on. |
| Webhook secret | Part of the webhook address. Leave it empty and a secret is made when you save. |
| Also stop all email of this site to the address | See "The webhook" below. On by default. |
| Add the NewsMAN tracking script to the website pages | Switches the script on. |
| Remarketing ID | From NewsMAN, Settings > Remarketing: four parts joined by dashes. |
| Send the email of this site through NewsMAN | See "Email through NewsMAN" below. |
| SMTP account ID | Optional, for the email feature: the ID shown with the SMTP settings in NewsMAN. |

The buttons work with the saved settings: save first, then press them.

## What is sent, and when

Every hour the scheduler runs one job. It sends what changed since its last run.

### Contacts

- A contact is sent with its primary email address, its first name and its last name.
- Customers and leads reach NewsMAN through their contacts: a customer's email address is the
  one of its contact, and ERPNext makes a contact for every lead (unless that is switched off
  in its CRM Settings).
- The first run sends every contact; later runs send the contacts saved since the run before.
- **Never sent:** a contact marked "Unsubscribed", a contact without an email address, and
  an address that has a global Email Unsubscribe record.
- The members of Frappe's email groups are not sent.
- An address that is already in the NewsMAN list as unsubscribed stays unsubscribed: the
  import only updates its name.
- NewsMAN imports the contacts in the background. "Last sync" shows the id of the import.

Unsubscribing a contact in Frappe does not unsubscribe the address in NewsMAN; it only stops
the contact from being sent again.

### Sales orders (ERPNext)

- Only submitted sales orders are sent. Drafts and cancelled orders are not.
- Later changes of the status of an order that was sent ("Completed", "Closed", "Cancelled",
  ...) go to NewsMAN too: the next run sends the new status, in ERPNext's words, once. The
  status NewsMAN has for each order is kept in the list "NewsMAN Sent Order"; a status
  NewsMAN refuses is tried again by the next run.
- From the moment you switch the feature on, every hourly run sends the submitted orders that
  were created or changed since the run before.
- Orders older than that are sent when you press **Send all orders now**.
- An order whose buyer has no email address cannot be sent and is skipped; "Last sync" says
  how many were skipped.

What NewsMAN receives for an order:

| NewsMAN | Sales order |
|---|---|
| Order number | The name of the order, for example `SAL-ORD-2026-00001` |
| Email, first name, last name, phone | Those of the contact person of the order; without one, those of the default contact of the customer, then the email of the customer |
| Products | One per item line: the item code, the quantity and the rate |
| Discount, discount code | The additional discount of the order and its coupon code |
| Shipping | The charge the shipping rule of the order added |
| Total | The grand total (not the rounded total: 49.98, not 50), so that it matches the products, shipping and discount sent |
| Currency | The currency of the order |
| Status | The status of the order, for example "To Deliver and Bill" |
| Date | The date of the order, with the time it was entered when that was the same day |

The amounts are those of the order, in its own currency. Taxes are part of the total and are
not sent on their own.

### From the command line

```bash
bench --site <site> execute newsman_connector.tasks.sync             # what the scheduler runs
bench --site <site> execute newsman_connector.tasks.send_all_orders  # the first load of orders
```

## The webhook

Switch on "Accept the webhook calls of NewsMAN" and save. The settings then show the address
to register in NewsMAN as the webhook of the list:

```
https://<your site>/api/method/newsman_connector.webhook.receive?secret=<webhook secret>
```

NewsMAN does not sign its calls, so the secret in the address is what proves a call is
genuine. Keep the address private. A call with a wrong or missing secret, or one made while
the webhook is switched off, gets "404 Not Found".

When NewsMAN reports an unsubscribe, a spam complaint or a hard bounce, the app:

- sets "Unsubscribed" on the contacts whose primary email is that address, on the leads with
  that email (ERPNext) and on the address in Frappe's email groups;
- adds a global **Email Unsubscribe** record for the address, only when "Also stop all email
  of this site to the address" is on (it is off by default).

The "Unsubscribed" marks stop Frappe's newsletters and ERPNext's email campaigns to the
address, and the contacts are no longer sent to NewsMAN. Order confirmations and invoices
still go out: a NewsMAN list is for marketing, and leaving it is not a request to stop
receiving invoices. A global Email Unsubscribe record would make Frappe drop the address from
**every** email it sends, invoices included; switch the option on only if that is what the
site wants.

Other events (subscribe, open, click, soft bounce) are accepted and change nothing.

## The tracking script

With "Add the NewsMAN tracking script to the website pages" on, every website page of the
site (pages made from Frappe's base template) loads the NewsMAN remarketing script and reports
a page view. The desk does not get the script.

## Email through NewsMAN

Frappe can send its email (notifications, documents sent by email, password resets) through
the NewsMAN transactional API instead of an SMTP server. To switch it on:

1. Keep a default outgoing **Email Account** in Frappe. Frappe still uses it to choose the
   sender of each email; its SMTP server is no longer contacted. The address of the account
   has to be on a domain your NewsMAN account may send from.
2. Fill in the API key and the list in NewsMAN Settings. The list tells NewsMAN which of your
   SMTP accounts to send through; if the list has several, put the one to use in
   "SMTP account ID".
3. Tick **Send the email of this site through NewsMAN** and save.

From then on the Email Queue hands every message, as Frappe built it, to NewsMAN. The queue
works as before: its statuses, retries, "Send Now", muted emails and a suspended queue all
behave the same. A message NewsMAN refuses stays in the queue with the error.

Untick the box and Frappe sends through its Email Accounts again, exactly as it does without
this app.

Not covered:

- Receiving email. Incoming Email Accounts work as before.
- What happens to a message after NewsMAN accepted it (delivered, opened, bounced) is not
  written back to the Email Queue. Look in NewsMAN for that.
- Another app that takes over sending with Frappe's `override_email_send` hook comes first;
  this feature then does nothing.

Check the feature on a staging site first: send yourself a test email and look at its row in
the Email Queue.

## Tests

```bash
bench --site <site> set-config allow_tests true
bench --site <site> run-tests --app newsman_connector
```

`tools/verify_frappe.sh` runs them on a new ERPNext site in Docker.

The tests use the fake API of the SDK (`newsman.testing.MockApi`): nothing is sent to NewsMAN.
The tests of the sales orders run only on a site that has ERPNext with a company.

## License

MIT
