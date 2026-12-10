import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import now_datetime
from newsman import InvalidArgumentError, NewsmanError, TrackingScript

from newsman_connector.client import get_client, has_erpnext
from newsman_connector.webhook import webhook_url


class NewsMANSettings(Document):
    """The settings of the NewsMAN connection: one document for the site."""

    def validate(self) -> None:
        self.list_id = (self.list_id or "").strip()
        self.remarketing_id = (self.remarketing_id or "").strip()
        self.smtp_account_id = (self.smtp_account_id or "").strip()

        if self.tracking_enabled and not self.remarketing_id:
            frappe.throw(_("The tracking script needs the remarketing ID."), title=_("Website"))
        if self.remarketing_id:
            try:
                TrackingScript(self.remarketing_id)
            except InvalidArgumentError as error:
                frappe.throw(str(error), title=_("Remarketing ID"))

        if self.webhook_enabled and not self.webhook_secret:
            self.webhook_secret = frappe.generate_hash(length=40)

        if self.sync_orders and not self.orders_synced_at:
            # The scheduler sends the orders changed from now on. The history is sent on
            # request, with "Send all orders now".
            self.orders_synced_at = now_datetime()

        if self.send_mail and not (self.api_key and self.list_id):
            frappe.throw(
                _("Sending email through NewsMAN needs the API key and the list."),
                title=_("Email"),
            )

    def on_update(self) -> None:
        if self.has_value_changed("tracking_enabled") or self.has_value_changed("remarketing_id"):
            # The script is part of the cached website pages.
            from frappe.website.utils import clear_website_cache

            clear_website_cache()

    def onload(self) -> None:
        self.set_onload("has_erpnext", has_erpnext())
        self.set_onload("webhook_url", webhook_url())

    @frappe.whitelist()
    def get_lists(self) -> list[dict[str, str]]:
        """The email lists of the NewsMAN account, for the "List" field of the form."""
        return [
            {"value": str(entry["list_id"]), "label": f"{entry['list_name']} ({entry['list_id']})"}
            for entry in _lists()
            if entry.get("list_type") != "sms"
        ]

    @frappe.whitelist()
    def test_connection(self) -> dict[str, object]:
        """Asks NewsMAN for the lists of the account: proves the API key works.

        :returns: How many lists the account has, and the name of the chosen one (None when it
            is not a list of the account)
        """
        lists = _lists()
        chosen = [entry for entry in lists if str(entry["list_id"]) == self.list_id]

        return {"lists": len(lists), "list_name": chosen[0]["list_name"] if chosen else None}

    @frappe.whitelist()
    def sync_now(self) -> None:
        """Queues the job the scheduler runs every hour."""
        self.check_permission("write")
        frappe.enqueue(
            "newsman_connector.tasks.sync",
            queue="long",
            job_id="newsman_connector.sync",
            deduplicate=True,
        )

    @frappe.whitelist()
    def send_all_orders(self) -> None:
        """Queues the first load of the orders: every submitted sales order."""
        self.check_permission("write")
        frappe.enqueue(
            "newsman_connector.tasks.send_all_orders",
            queue="long",
            job_id="newsman_connector.send_all_orders",
            deduplicate=True,
        )


def _lists() -> list[dict[str, object]]:
    try:
        return list(get_client().list.all())
    except NewsmanError as error:
        frappe.throw(_("NewsMAN: {0}").format(str(error)), title=_("NewsMAN"))
