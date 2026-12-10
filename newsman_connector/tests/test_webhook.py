import json
from typing import Any

import frappe

from newsman_connector.client import SETTINGS
from newsman_connector.tests.utils import NewsmanTestCase, make_contact
from newsman_connector.webhook import receive, webhook_url

SECRET = "0123456789abcdef0123456789abcdef01234567"
EMAIL = "test-frappe-1@newsman.dev"


def events(*items: tuple[str, dict[str, Any]]) -> str:
    """The value of the "newsman_events" form field NewsMAN posts."""
    return json.dumps([{"type": kind, "data": data} for kind, data in items])


def status() -> int:
    return frappe.local.response.get("http_status_code") or 200


def is_globally_unsubscribed(email: str) -> bool:
    return bool(frappe.db.exists("Email Unsubscribe", {"email": email, "global_unsubscribe": 1}))


class TestWebhook(NewsmanTestCase):
    def setUp(self) -> None:
        super().setUp()
        # The switch on: the tests below then see whether an event stopped all mail.
        self.configure(webhook_enabled=1, webhook_secret=SECRET, global_unsubscribe=1)

    def test_an_unsubscribe_marks_the_contact_and_adds_an_email_unsubscribe(self) -> None:
        contact = make_contact(EMAIL, "Ana")

        answer = receive(secret=SECRET, newsman_events=events(("unsub", {"email": EMAIL})))

        assert answer == {"events": 1, "unsubscribed": 1}
        assert status() == 200
        assert frappe.db.get_value("Contact", contact.name, "unsubscribed") == 1
        assert is_globally_unsubscribed(EMAIL)

    def test_a_spam_complaint_and_a_hard_bounce_stop_the_address_too(self) -> None:
        receive(
            secret=SECRET,
            newsman_events=events(
                ("spam", {"email": "test-frappe-2@newsman.dev"}),
                ("bounce", {"email": "test-frappe-3@newsman.dev", "hard_bounce": 1}),
            ),
        )

        assert is_globally_unsubscribed("test-frappe-2@newsman.dev")
        assert is_globally_unsubscribed("test-frappe-3@newsman.dev")

    def test_a_click_a_subscribe_and_a_soft_bounce_change_nothing(self) -> None:
        contact = make_contact(EMAIL, "Ana")

        answer = receive(
            secret=SECRET,
            newsman_events=events(
                ("click", {"email": EMAIL}),
                ("subscribe", {"email": EMAIL}),
                ("bounce", {"email": EMAIL, "hard_bounce": 0}),
            ),
        )

        assert answer == {"events": 3, "unsubscribed": 0}
        assert frappe.db.get_value("Contact", contact.name, "unsubscribed") == 0
        assert not is_globally_unsubscribed(EMAIL)

    def test_a_wrong_secret_gets_404_and_changes_nothing(self) -> None:
        contact = make_contact(EMAIL, "Ana")

        answer = receive(secret="wrong", newsman_events=events(("unsub", {"email": EMAIL})))

        assert answer is None
        assert status() == 404
        assert frappe.db.get_value("Contact", contact.name, "unsubscribed") == 0
        assert not is_globally_unsubscribed(EMAIL)

    def test_a_missing_secret_gets_404(self) -> None:
        receive(newsman_events=events(("unsub", {"email": EMAIL})))

        assert status() == 404
        assert not is_globally_unsubscribed(EMAIL)

    def test_the_webhook_switched_off_gets_404_even_with_the_right_secret(self) -> None:
        self.configure(webhook_enabled=0)

        receive(secret=SECRET, newsman_events=events(("unsub", {"email": EMAIL})))

        assert status() == 404
        assert not is_globally_unsubscribed(EMAIL)

    def test_events_that_are_not_a_list_get_400(self) -> None:
        receive(secret=SECRET, newsman_events="not json")

        assert status() == 400

    def test_a_call_without_events_is_answered_with_nothing_done(self) -> None:
        assert receive(secret=SECRET) == {"events": 0, "unsubscribed": 0}

    def test_the_same_unsubscribe_twice_is_recorded_once(self) -> None:
        posted = events(("unsub", {"email": EMAIL}), ("unsub", {"email": EMAIL}))

        receive(secret=SECRET, newsman_events=posted)
        receive(secret=SECRET, newsman_events=posted)

        assert frappe.db.count("Email Unsubscribe", {"email": EMAIL}) == 1

    def test_the_switch_is_off_by_default(self) -> None:
        field = frappe.get_meta(SETTINGS).get_field("global_unsubscribe")

        assert field.default == "0"

    def test_without_the_switch_no_global_email_unsubscribe_is_added(self) -> None:
        self.configure(global_unsubscribe=0)
        contact = make_contact(EMAIL, "Ana")

        receive(secret=SECRET, newsman_events=events(("unsub", {"email": EMAIL})))

        assert frappe.db.get_value("Contact", contact.name, "unsubscribed") == 1
        assert not is_globally_unsubscribed(EMAIL)

    def test_the_member_of_an_email_group_is_marked_as_unsubscribed(self) -> None:
        group = frappe.get_doc({"doctype": "Email Group", "title": "Nzm test group"}).insert()
        member = frappe.get_doc(
            {"doctype": "Email Group Member", "email_group": group.name, "email": EMAIL}
        ).insert()

        receive(secret=SECRET, newsman_events=events(("unsub", {"email": EMAIL})))

        assert frappe.db.get_value("Email Group Member", member.name, "unsubscribed") == 1

    def test_an_unsubscribed_address_is_left_out_of_the_next_contact_sync(self) -> None:
        from newsman_connector.contacts import contact_rows

        make_contact(EMAIL, "Ana")
        receive(secret=SECRET, newsman_events=events(("unsub", {"email": EMAIL})))

        assert EMAIL not in [row["email"] for row in contact_rows()]

    def test_the_address_for_newsman_carries_the_secret(self) -> None:
        url = webhook_url()

        assert url.endswith(f"/api/method/newsman_connector.webhook.receive?secret={SECRET}")

    def test_a_secret_is_made_when_the_webhook_is_switched_on_without_one(self) -> None:
        settings = self.configure(webhook_secret="")

        assert len(settings.get_password("webhook_secret")) == 40

    def test_the_method_is_open_to_guests_and_takes_post_only(self) -> None:
        assert receive in frappe.guest_methods
        assert frappe.allowed_http_methods_for_whitelisted_func[receive] == ("POST",)
