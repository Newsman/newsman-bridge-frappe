from unittest.mock import patch

import frappe
from frappe.utils import now_datetime

from newsman_connector.tests.utils import NewsmanTestCase

LISTS = [
    {"list_id": "1000", "list_name": "Shop", "list_type": "newsletter"},
    {"list_id": "1001", "list_name": "Alerts", "list_type": "sms"},
    {"list_id": "1002", "list_name": "Blog", "list_type": "newsletter"},
]


class TestNewsMANSettings(NewsmanTestCase):
    def test_test_connection_counts_the_lists_and_names_the_chosen_one(self) -> None:
        self.api.reply(LISTS)

        result = self.configure().test_connection()

        assert self.operations() == ["list.all"]
        assert result == {"lists": 3, "list_name": "Shop"}

    def test_test_connection_says_when_the_chosen_list_is_not_of_the_account(self) -> None:
        self.api.reply(LISTS)

        result = self.configure(list_id="77").test_connection()

        assert result == {"lists": 3, "list_name": None}

    def test_test_connection_shows_what_newsman_answered_to_a_wrong_key(self) -> None:
        self.api.reply_error(1, "Invalid API key", status=401)

        with self.assertRaises(frappe.ValidationError) as raised:
            self.configure().test_connection()

        assert "Invalid API key" in str(raised.exception)
        assert "testkey" not in str(raised.exception)

    def test_the_list_field_is_filled_with_the_email_lists_of_the_account(self) -> None:
        self.api.reply(LISTS)

        assert self.configure().get_lists() == [
            {"value": "1000", "label": "Shop (1000)"},
            {"value": "1002", "label": "Blog (1002)"},
        ]

    def test_any_list_of_the_account_can_be_saved(self) -> None:
        assert self.configure(list_id=" 1002 ").list_id == "1002"

    def test_switching_the_orders_on_starts_from_now_not_from_the_first_order(self) -> None:
        before = now_datetime()

        settings = self.configure(sync_orders=1, orders_synced_at=None)

        assert frappe.utils.get_datetime(settings.orders_synced_at) >= before

    def test_sync_now_queues_the_job_of_the_scheduler(self) -> None:
        with patch.object(frappe, "enqueue") as enqueue:
            self.configure().sync_now()

        assert enqueue.call_args.args == ("newsman_connector.tasks.sync",)
        assert enqueue.call_args.kwargs["queue"] == "long"

    def test_send_all_orders_queues_the_first_load(self) -> None:
        with patch.object(frappe, "enqueue") as enqueue:
            self.configure().send_all_orders()

        assert enqueue.call_args.args == ("newsman_connector.tasks.send_all_orders",)

    def test_the_form_is_told_whether_erpnext_is_there_and_the_webhook_address(self) -> None:
        settings = self.configure(webhook_enabled=1)

        settings.run_method("onload")

        onload = settings.get("__onload")
        assert onload.has_erpnext == ("erpnext" in frappe.get_installed_apps())
        assert "newsman_connector.webhook.receive?secret=" in onload.webhook_url

    def test_only_a_system_manager_may_open_the_settings(self) -> None:
        roles = {row.role for row in frappe.get_meta("NewsMAN Settings").permissions}

        assert roles == {"System Manager"}
