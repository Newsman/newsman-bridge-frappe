import frappe
from frappe.utils import add_to_date, now_datetime
from newsman import ApiError

from newsman_connector.contacts import (
    CUSTOMERS_AND_LEADS,
    contact_rows,
    count_contacts,
    sync_contacts,
)
from newsman_connector.tests.utils import NewsmanTestCase, imported_rows, make_contact


class TestContacts(NewsmanTestCase):
    def setUp(self) -> None:
        super().setUp()
        # The contacts the site already has are older than this: a run sends the test's only.
        self.since = now_datetime()
        self.configure(contacts_synced_at=self.since)

    def test_a_changed_contact_is_sent_with_its_email_and_names(self) -> None:
        make_contact("test-frappe-1@newsman.dev", "Ana", "Pop")
        self.api.reply("8843")

        result = sync_contacts()

        request = self.api.last_request
        assert request.operation == "import.jsonl"
        assert str(request.params["list_id"]) == "1000"
        assert imported_rows(request) == [
            {"email": "test-frappe-1@newsman.dev", "firstname": "Ana", "lastname": "Pop"}
        ]
        assert result == {"sent": 1, "import_ids": ["8843"]}

    def test_a_contact_without_an_email_is_not_sent(self) -> None:
        make_contact(None, "Nomail")

        assert sync_contacts() == {"sent": 0, "import_ids": []}
        assert self.api.requests == []

    def test_an_unsubscribed_contact_is_never_sent(self) -> None:
        make_contact("test-frappe-1@newsman.dev", "Ana", unsubscribed=1)
        make_contact("test-frappe-2@newsman.dev", "Ion")
        self.api.reply("1")

        sync_contacts()

        emails = [row["email"] for row in imported_rows(self.api.last_request)]
        assert emails == ["test-frappe-2@newsman.dev"]

    def test_an_address_with_a_global_email_unsubscribe_is_never_sent(self) -> None:
        make_contact("Test-Frappe-1@newsman.dev", "Ana")
        make_contact("test-frappe-2@newsman.dev", "Ion")
        frappe.get_doc(
            {
                "doctype": "Email Unsubscribe",
                "email": "test-frappe-1@newsman.dev",
                "global_unsubscribe": 1,
            }
        ).insert()
        self.api.reply("1")

        sync_contacts()

        emails = [row["email"] for row in imported_rows(self.api.last_request)]
        assert emails == ["test-frappe-2@newsman.dev"]

    def test_only_the_contacts_changed_since_the_last_run_are_sent(self) -> None:
        make_contact("test-frappe-1@newsman.dev", "Ana")
        self.api.reply("1")
        sync_contacts()

        # Nothing changed: the second run has nothing to send and makes no call.
        self.configure(contacts_synced_at=add_to_date(now_datetime(), seconds=1))
        assert sync_contacts()["sent"] == 0
        assert self.operations() == ["import.jsonl"]

    def test_a_run_moves_the_time_the_contacts_were_sent_up_to(self) -> None:
        make_contact("test-frappe-1@newsman.dev", "Ana")
        self.api.reply("1")

        sync_contacts()

        moved = frappe.db.get_single_value("NewsMAN Settings", "contacts_synced_at")
        assert moved >= self.since

    def test_a_failed_run_is_sent_again_by_the_next_one(self) -> None:
        make_contact("test-frappe-1@newsman.dev", "Ana")
        self.api.reply_error(500, "Internal error")

        with self.assertRaises(ApiError):
            sync_contacts()

        kept = frappe.db.get_single_value("NewsMAN Settings", "contacts_synced_at")
        assert kept == self.since
        self.api.reply("2")
        assert sync_contacts()["sent"] == 1

    def test_a_full_run_sends_the_contacts_that_did_not_change_too(self) -> None:
        make_contact("test-frappe-1@newsman.dev", "Ana")
        self.configure(contacts_synced_at=add_to_date(now_datetime(), days=1))
        self.api.reply("1")

        sync_contacts(full=True)

        emails = [row["email"] for row in imported_rows(self.api.last_request)]
        assert "test-frappe-1@newsman.dev" in emails

    def test_the_contacts_are_read_page_by_page_and_each_comes_once(self) -> None:
        for number in range(1, 6):
            make_contact(f"test-frappe-{number}@newsman.dev", f"Nzmpage{number}")

        emails = [row["email"] for row in contact_rows(self.since, page_size=2)]

        assert sorted(emails) == [f"test-frappe-{number}@newsman.dev" for number in range(1, 6)]

    def test_count_contacts_says_how_many_a_run_would_send(self) -> None:
        make_contact("test-frappe-1@newsman.dev", "Ana")
        make_contact("test-frappe-2@newsman.dev", "Ion")
        make_contact("test-frappe-3@newsman.dev", "Dan", unsubscribed=1)

        assert count_contacts(self.since) == 2
        assert self.api.requests == []

    def test_the_contacts_can_be_limited_to_those_of_customers_and_leads(self) -> None:
        of_customer = make_contact("test-frappe-1@newsman.dev", "Ana")
        # The link row alone: the site of the test may have no Customer (no ERPNext).
        frappe.get_doc(
            {
                "doctype": "Dynamic Link",
                "parenttype": "Contact",
                "parentfield": "links",
                "parent": of_customer.name,
                "link_doctype": "Customer",
                "link_name": "Nzm Test Customer",
            }
        ).db_insert()
        make_contact("test-frappe-2@newsman.dev", "Ion")
        self.configure(contact_scope=CUSTOMERS_AND_LEADS)

        emails = [row["email"] for row in contact_rows(self.since)]

        assert emails == ["test-frappe-1@newsman.dev"]
