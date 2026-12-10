import frappe
from frappe.utils import now_datetime

from newsman_connector import tasks
from newsman_connector.tests.utils import NewsmanTestCase, make_contact


class TestTasks(NewsmanTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.since = now_datetime()
        self.configure(contacts_synced_at=self.since)

    def test_the_scheduler_runs_the_sync_every_hour(self) -> None:
        events = frappe.get_hooks("scheduler_events")

        assert "newsman_connector.tasks.sync" in events["hourly_long"]

    def test_nothing_is_sent_while_the_switches_are_off(self) -> None:
        make_contact("test-frappe-1@newsman.dev", "Ana")

        assert tasks.sync() is None
        assert self.api.requests == []

    def test_the_job_sends_the_contacts_and_notes_what_it_did(self) -> None:
        self.configure(sync_contacts=1)
        make_contact("test-frappe-1@newsman.dev", "Ana")
        make_contact("test-frappe-2@newsman.dev", "Ion")
        self.api.reply("8843")

        message = tasks.sync()

        assert self.operations() == ["import.jsonl"]
        assert "Contacts: 2 sent (import 8843)" in message
        assert frappe.db.get_single_value("NewsMAN Settings", "last_sync_message") == message

    def test_a_failure_of_newsman_is_noted_and_kept_in_the_error_log(self) -> None:
        self.configure(sync_contacts=1)
        make_contact("test-frappe-1@newsman.dev", "Ana")
        self.api.reply_error(1, "Invalid API key", status=401)

        message = tasks.sync()

        assert "Contacts: failed" in message
        assert frappe.db.exists("Error Log", {"method": "NewsMAN: contacts sync failed"})
        assert frappe.db.get_single_value("NewsMAN Settings", "contacts_synced_at") == self.since

    def test_without_an_api_key_the_job_says_so_and_calls_nothing(self) -> None:
        self.configure(sync_contacts=1, api_key="")

        message = tasks.sync()

        assert "Contacts: failed" in message
        assert self.api.requests == []

    def test_the_orders_are_left_alone_without_erpnext(self) -> None:
        if "erpnext" in frappe.get_installed_apps():
            self.skipTest("ERPNext is installed on this site.")
        self.configure(sync_orders=1)

        assert tasks.sync() is None
        assert tasks.send_all_orders() is None
        assert self.api.requests == []
