"""What the tests of the app share: a test case with the settings filled in and a fake NewsMAN."""

import json
from typing import Any

import frappe
from frappe.tests import IntegrationTestCase
from newsman.testing import MockApi, RecordedRequest

from newsman_connector.client import SETTINGS

#: What every test starts from, whatever the site of the test has in its settings.
START = {
    "api_key": "1-testkey",
    "list_id": "1000",
    "sync_contacts": 0,
    "contact_scope": "All contacts",
    "contacts_synced_at": None,
    "sync_orders": 0,
    "orders_synced_at": None,
    "last_sync_message": None,
    "webhook_enabled": 0,
    "webhook_secret": "",
    "global_unsubscribe": 0,
    "tracking_enabled": 0,
    "remarketing_id": "",
    "send_mail": 0,
    "smtp_account_id": "",
}


class NewsmanTestCase(IntegrationTestCase):
    """A test whose NewsMAN client talks to ``self.api``, the SDK's fake API.

    Every test starts with an API key and list 1000 in NewsMAN Settings and every switch off,
    and ends with the database rolled back.
    """

    def setUp(self) -> None:
        super().setUp()
        self.api = MockApi()
        frappe.flags.newsman_transport = self.api
        frappe.local.response = frappe._dict()
        self.addCleanup(self._undo)
        self.configure(**START)

    def _undo(self) -> None:
        frappe.flags.pop("newsman_transport", None)
        frappe.db.rollback()
        frappe.clear_document_cache(SETTINGS, SETTINGS)

    def configure(self, **values: Any) -> Any:
        """Saves NewsMAN Settings with the given values changed."""
        settings = frappe.get_doc(SETTINGS)
        settings.update(values)
        settings.save()

        return settings

    def operations(self) -> list[str]:
        """The operations the app called, oldest first."""
        return [request.operation for request in self.api.requests]


def make_contact(email: str | None, first_name: str, last_name: str = "", **fields: Any) -> Any:
    """A saved Contact whose primary email is the given one (None for a contact without)."""
    contact = frappe.get_doc(
        {"doctype": "Contact", "first_name": first_name, "last_name": last_name, **fields}
    )
    if email:
        contact.append("email_ids", {"email_id": email, "is_primary": 1})

    return contact.insert(ignore_permissions=True)


def imported_rows(request: RecordedRequest) -> list[dict[str, Any]]:
    """The subscribers of an import.jsonl call."""
    lines = request.params["json_lines"]
    if lines.startswith('"'):
        # The SDK sends the text in a form NewsMAN does not read as a number or as null.
        lines = json.loads(lines)

    return [json.loads(line) for line in lines.split("\n")]


def saved_orders(request: RecordedRequest) -> dict[str, dict[str, Any]]:
    """Answers remarketing.saveOrders the way NewsMAN does: every order saved."""
    return {
        str(order["order_no"]): {"saved": True, "errors": []} for order in request.params["orders"]
    }
