"""The webhook NewsMAN calls: unsubscribes, spam complaints and hard bounces come back.

The address to give NewsMAN is shown in NewsMAN Settings::

    https://<site>/api/method/newsman_connector.webhook.receive?secret=<webhook secret>

NewsMAN does not sign its calls, so the address carries a secret. A call with a wrong or missing
secret, or made while the webhook is switched off, gets "404 Not Found".
"""

from typing import Any
from urllib.parse import urlencode

import frappe
from frappe.utils import get_url
from newsman import InvalidArgumentError, is_webhook_secret_valid, parse_webhook_events

from newsman_connector.client import get_settings

METHOD = "newsman_connector.webhook.receive"


@frappe.whitelist(allow_guest=True, methods=["POST"])
def receive(secret: str | None = None, newsman_events: Any = None) -> dict[str, int] | None:
    """Takes the events NewsMAN posts and marks the addresses to stop writing to.

    :param secret: The secret of the address, from its query string
    :param newsman_events: The form field NewsMAN posts: a JSON list of events
    :returns: How many events came and how many addresses were marked as unsubscribed
    """
    settings = get_settings()
    expected = ""
    if settings.webhook_enabled:
        expected = settings.get_password("webhook_secret", raise_exception=False) or ""
    if not is_webhook_secret_valid(expected, secret):
        return _answer(404)

    try:
        events = parse_webhook_events(newsman_events) if newsman_events else []
    except InvalidArgumentError:
        return _answer(400)

    stopped = {event.email for event in events if event.should_stop_sending and event.email}
    for email in stopped:
        unsubscribe(email, everywhere=bool(settings.global_unsubscribe))

    return {"events": len(events), "unsubscribed": len(stopped)}


def unsubscribe(email: str, *, everywhere: bool = False) -> None:
    """Records in Frappe that the address must not be written to again.

    Sets "Unsubscribed" on the contacts whose primary email is the address, on the leads with
    that email (ERPNext) and on its rows in the email groups: newsletters and email campaigns
    are then no longer sent to it; order and invoice emails still are.

    :param email: The address
    :param everywhere: Also add a global Email Unsubscribe record: Frappe then sends no email
        of any kind to the address, invoices included
    """
    for doctype, field in (
        ("Contact", "email_id"),
        ("Lead", "email_id"),
        ("Email Group Member", "email"),
    ):
        if frappe.db.exists("DocType", doctype):
            frappe.db.set_value(doctype, {field: email, "unsubscribed": 0}, "unsubscribed", 1)

    if everywhere and not frappe.db.exists(
        "Email Unsubscribe", {"email": email, "global_unsubscribe": 1}
    ):
        frappe.get_doc(
            {"doctype": "Email Unsubscribe", "email": email, "global_unsubscribe": 1}
        ).insert(ignore_permissions=True)


def webhook_url() -> str | None:
    """The address to give NewsMAN as the webhook of the list; None while there is no secret."""
    secret = get_settings().get_password("webhook_secret", raise_exception=False)
    if not secret:
        return None

    return get_url(f"/api/method/{METHOD}?{urlencode({'secret': secret})}")


def _answer(status: int) -> None:
    """An empty answer with the given HTTP status."""
    frappe.local.response["http_status_code"] = status
