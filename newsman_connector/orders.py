"""ERPNext: sends the submitted sales orders to NewsMAN remarketing, and later their status.

    from newsman_connector.orders import sync_orders, to_order

    order = to_order(frappe.get_doc("Sales Order", "SAL-ORD-2026-00001"))
    sync_orders()                  # the orders changed since the last run
    sync_orders(everything=True)   # the first load: every submitted order

Each order NewsMAN saved is noted in "NewsMAN Sent Order" with its status. When the status of
such an order changes ("Completed", "Cancelled", ...), the next run sends the new one with
``remarketing.setPurchaseStatus``, once.

The module is only used when ERPNext is installed; it does not import ERPNext.
"""

import datetime
from collections.abc import Iterator
from typing import Any

import frappe
from frappe.contacts.doctype.contact.contact import get_default_contact
from frappe.utils import flt, get_datetime, getdate, now_datetime
from newsman import ApiError, InvalidArgumentError, Newsman, OrderSync
from newsman.orders import Order, create_order

from newsman_connector.client import SETTINGS, get_client, get_list_id, get_settings

#: How many order names are read from the database at a time.
PAGE_SIZE = 200

#: The DocType that keeps the status NewsMAN has for each order sent.
SENT = "NewsMAN Sent Order"


def to_order(order: Any) -> Order:
    """A Sales Order of ERPNext as the SDK's order.

    What is read: the name of the order as its number; the email, the mobile or phone number
    and the name of the contact person (without one: the email of the customer and the customer
    name); one product per item line with the item code, the quantity and the rate; the
    additional discount with the coupon code; the charge of the shipping rule; the grand total
    (not the rounded total, so that it matches the rest); the currency, the status and the
    date.

    The amounts are those of the order, in its currency. Taxes are part of the total and are
    not sent on their own.

    The result is a plain dict: change it before it is sent when the shop needs something else.

    :param order: The Sales Order document
    :raises newsman.InvalidArgumentError: When the order has no email, total or item
    """
    fields: dict[str, Any] = {
        "order_no": order.name,
        "shipping": _shipping(order),
        "total": _money(order, "grand_total"),
        "currency": _text(order.get("currency")),
        "products": [],
        **_buyer(order),
    }

    discount = _money(order, "discount_amount")
    code = _coupon_code(order)
    if discount > 0 or code:
        fields["discount"] = discount
        fields["discount_code"] = code or None

    status = _text(order.get("status"))
    if status:
        fields["status"] = status
    placed = _placed_at(order)
    if placed is not None:
        fields["created_at"] = placed

    for line in order.get("items") or []:
        quantity = flt(line.get("qty"))
        item_code = _text(line.get("item_code"))
        if quantity <= 0 or not item_code:
            continue
        fields["products"].append(
            {
                "id": item_code,
                "quantity": int(quantity) if quantity.is_integer() else quantity,
                "price": _money(line, "rate"),
            }
        )

    return create_order(fields)


def order_names(
    since: datetime.datetime | str | None = None, *, page_size: int = PAGE_SIZE
) -> Iterator[str]:
    """The names of the submitted sales orders, read from the database page by page.

    :param since: Only the orders changed at or after this time. Default: all.
    :param page_size: How many names one database query reads
    """
    last_name = ""
    while True:
        filters: list[list[Any]] = [["docstatus", "=", 1], ["name", ">", last_name]]
        if since:
            filters.append(["modified", ">=", since])
        page = frappe.get_all(
            "Sales Order",
            filters=filters,
            pluck="name",
            order_by="name asc",
            limit_page_length=page_size,
        )
        if not page:
            return
        last_name = page[-1]
        yield from page


def sync_orders(newsman: Newsman | None = None, *, everything: bool = False) -> dict[str, Any]:
    """Sends the submitted sales orders changed since the last run to NewsMAN remarketing.

    First the new status of the orders sent before whose status changed (a cancelled order,
    for example), then the orders. An order without an email address or without items cannot
    be sent and is skipped. The time of the run is kept in NewsMAN Settings ("Orders sent up
    to") when every call went through.

    :param newsman: The client to use. Default: the one of NewsMAN Settings.
    :param everything: Send every submitted order: the first load
    :returns: ``{"sent": <orders sent>, "saved": <orders NewsMAN saved>,
        "statuses": <changes of status NewsMAN took>,
        "skipped": [<names of the orders that could not be sent>],
        "failed": {<name>: [<what NewsMAN answered>]}}``
    :raises newsman.NewsmanError: When a call fails
    """
    newsman = newsman or get_client()
    list_id = get_list_id()
    since = None if everything else get_settings().orders_synced_at
    started = now_datetime()

    statuses, failed = send_statuses(newsman, list_id)

    sent = 0
    skipped: list[str] = []
    # Order name => the status sent.
    sent_statuses: dict[str, str] = {}

    def orders() -> Iterator[Order]:
        nonlocal sent
        for name in order_names(since):
            try:
                order = to_order(frappe.get_doc("Sales Order", name))
            except InvalidArgumentError:
                skipped.append(name)
                continue
            sent += 1
            sent_statuses[name] = str(order.get("status") or "")
            yield order

    results = OrderSync(newsman).save_orders(list_id, orders())
    frappe.db.set_single_value(SETTINGS, "orders_synced_at", started, update_modified=False)

    refused = {
        number: list(result.get("errors") or [])
        for number, result in results.items()
        if not result.get("saved")
    }
    note_statuses(
        {
            number: sent_statuses[number]
            for number, result in results.items()
            if result.get("saved") and sent_statuses.get(number)
        }
    )

    return {
        "sent": sent,
        "saved": len(results) - len(refused),
        "statuses": statuses,
        "skipped": skipped,
        "failed": {**failed, **refused},
    }


def status_changes() -> list[dict[str, str]]:
    """The orders sent to NewsMAN whose status is no longer the one NewsMAN has.

    :returns: ``[{"name": <order>, "status": <its status now>}, ...]``, by name
    """
    order = frappe.qb.DocType("Sales Order")
    sent = frappe.qb.DocType(SENT)

    return (
        frappe.qb.from_(sent)
        .join(order)
        .on(order.name == sent.name)
        .select(order.name, order.status)
        .where(order.status != sent.status)
        .orderby(order.name)
        .run(as_dict=True)
    )


def send_statuses(newsman: Newsman, list_id: int | str) -> tuple[int, dict[str, list[str]]]:
    """Sends the new status of the orders whose status changed after they were sent.

    :returns: ``(<changes NewsMAN took>, {<name>: [<why NewsMAN refused it>]})``. A refused
        change is tried again by the next run.
    """
    taken = 0
    failed: dict[str, list[str]] = {}
    for row in status_changes():
        status = str(row["status"] or "")
        if not status:
            continue
        try:
            newsman.remarketing.set_purchase_status(
                list_id=list_id, order_id=row["name"], status=status
            )
        except ApiError as error:
            failed[row["name"]] = [str(error)]
            continue
        note_statuses({row["name"]: status})
        taken += 1

    return taken, failed


def note_statuses(statuses: dict[str, str]) -> None:
    """Keeps the status NewsMAN now has for each order.

    :param statuses: Order name => status
    """
    if not statuses:
        return
    known = set(frappe.get_all(SENT, filters={"name": ["in", list(statuses)]}, pluck="name"))
    for name in known:
        frappe.db.set_value(SENT, name, "status", statuses[name], update_modified=False)
    new = [name for name in statuses if name not in known]
    if new:
        moment = now_datetime()
        user = frappe.session.user
        frappe.db.bulk_insert(
            SENT,
            fields=[
                "name",
                "sales_order",
                "status",
                "creation",
                "modified",
                "owner",
                "modified_by",
            ],
            values=[(name, name, statuses[name], moment, moment, user, user) for name in new],
        )


def _buyer(order: Any) -> dict[str, str]:
    """The email, the name and the phone of who placed the order.

    The contact person of the order comes first. An order made without one (through the API,
    for example) falls back on the default contact of the customer, then on the email of the
    customer itself.
    """
    email = _text(order.get("contact_email"))
    phone = _text(order.get("contact_mobile")) or _text(order.get("contact_phone"))
    firstname = lastname = ""
    customer = _text(order.get("customer"))

    contact = _text(order.get("contact_person"))
    if not contact and not email and customer:
        contact = _text(get_default_contact("Customer", customer))
    if contact:
        found = frappe.db.get_value(
            "Contact",
            contact,
            ["first_name", "last_name", "email_id", "mobile_no", "phone"],
            as_dict=True,
        )
        if found:
            firstname, lastname = _text(found.first_name), _text(found.last_name)
            email = email or _text(found.email_id)
            phone = phone or _text(found.mobile_no) or _text(found.phone)

    if email == "" and customer and frappe.db.exists("DocType", "Customer"):
        email = _text(frappe.db.get_value("Customer", customer, "email_id"))
    if firstname == "" and lastname == "":
        firstname = _text(order.get("customer_name")) or customer

    return {"email": email, "firstname": firstname, "lastname": lastname, "phone": phone}


def _shipping(order: Any) -> float:
    """The charge the shipping rule of the order added to its taxes and charges."""
    rule = _text(order.get("shipping_rule"))
    if not rule:
        return 0.0
    account = frappe.db.get_value("Shipping Rule", rule, "account")
    if not account:
        return 0.0

    return flt(
        sum(
            flt(row.get("tax_amount"))
            for row in order.get("taxes") or []
            if row.get("charge_type") == "Actual" and row.get("account_head") == account
        ),
        _precision(order, "grand_total"),
    )


def _coupon_code(order: Any) -> str:
    """The code the buyer typed: the order holds the name of the Coupon Code document."""
    coupon = _text(order.get("coupon_code"))
    if not coupon:
        return ""

    return _text(frappe.db.get_value("Coupon Code", coupon, "coupon_code")) or coupon


def _placed_at(order: Any) -> datetime.datetime | datetime.date | None:
    """The date of the order, with the time the document was made when that was the same day."""
    date = order.get("transaction_date")
    if not date:
        return None
    date = getdate(date)
    created = order.get("creation")
    if created:
        created = get_datetime(created)
        if created.date() == date:
            return created.replace(microsecond=0)

    return date


def _money(document: Any, fieldname: str) -> float:
    return flt(document.get(fieldname), _precision(document, fieldname))


def _precision(document: Any, fieldname: str) -> int:
    """The decimals Frappe keeps for the field; 2 for an object that cannot tell."""
    precision = getattr(document, "precision", None)
    if callable(precision):
        return precision(fieldname) or 2

    return 2


def _text(value: object) -> str:
    return "" if value is None else str(value).strip()
