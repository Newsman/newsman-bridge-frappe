from typing import Any
from unittest.mock import patch

import frappe
from frappe.email.doctype.email_queue.email_queue import EmailQueue
from newsman import ApiError

from newsman_connector.mail import NewsmanEmailQueue, NewsmanMailServer
from newsman_connector.tests.utils import NewsmanTestCase

MESSAGE = (
    "From: Shop <shop@newsman.dev>\r\n"
    "To: test-frappe-1@newsman.dev\r\n"
    "Subject: Your order\r\n"
    "\r\n"
    "Thank you."
)


class FrappeQueue:
    """Stands for Frappe's Email Queue: keeps what ``send()`` was called with."""

    def send(
        self,
        smtp_server_instance: Any = None,
        frappe_mail_client: Any = None,
        force_send: bool = False,
    ) -> tuple[Any, Any, bool]:
        return smtp_server_instance, frappe_mail_client, force_send


class Queue(NewsmanEmailQueue, FrappeQueue):
    pass


def email_account() -> Any:
    """What ``EmailQueue.send()`` reads of an Email Account: an SMTP one that is never reached.

    Whatever else Frappe asks of it is None: the site of the test needs no Email Account.
    """
    return frappe._dict(service="", get_smtp_server=lambda: None)


class TestMailSwitch(NewsmanTestCase):
    def test_while_the_switch_is_off_the_call_reaches_frappe_unchanged(self) -> None:
        server, client = object(), object()

        assert Queue().send() == (None, None, False)
        assert Queue().send(server, client, True) == (server, client, True)

    def test_with_the_switch_on_frappe_is_given_the_newsman_server(self) -> None:
        self.configure(send_mail=1)

        server, client, force = Queue().send(object(), object(), force_send=True)

        assert isinstance(server, NewsmanMailServer)
        assert client is server
        assert force is True

    def test_the_switch_needs_the_api_key_and_the_list(self) -> None:
        with self.assertRaises(frappe.ValidationError):
            self.configure(send_mail=1, list_id="")


class TestNewsmanMailServer(NewsmanTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.configure(send_mail=1)

    def queued(self, email: str = "test-frappe-1@newsman.dev") -> None:
        self.api.reply([{"email": email, "status": "queued", "send_id": "abc"}])

    def test_a_message_goes_to_newsman_as_mime_text_for_one_recipient(self) -> None:
        self.queued()

        NewsmanMailServer().session.sendmail(
            from_addr="shop@newsman.dev",
            to_addrs="test-frappe-1@newsman.dev",
            msg=MESSAGE.encode(),
            mail_options=[],
            rcpt_options=[],
        )

        request = self.api.last_request
        assert request.operation == "transactional.messageSendRaw"
        assert str(request.params["list_id"]) == "1000"
        assert request.params["recipients"] == ["test-frappe-1@newsman.dev"]
        assert "Subject: Your order" in request.params["mime_message"]
        assert "account_id" not in request.params

    def test_the_smtp_account_of_the_settings_is_named_in_the_call(self) -> None:
        self.configure(smtp_account_id="smtp-7")
        self.queued()

        NewsmanMailServer().sendmail("shop@newsman.dev", "test-frappe-1@newsman.dev", MESSAGE)

        assert self.api.last_request.params["account_id"] == "smtp-7"

    def test_a_frappe_mail_account_is_served_the_same_way(self) -> None:
        self.queued()

        NewsmanMailServer().send_raw(
            sender="shop@newsman.dev",
            recipients="test-frappe-1@newsman.dev",
            message=MESSAGE,
            is_newsletter=False,
        )

        assert self.operations() == ["transactional.messageSendRaw"]

    def test_a_recipient_newsman_does_not_queue_is_an_error(self) -> None:
        self.api.reply(
            [{"email": "test-frappe-1@newsman.dev", "status": "rejected", "reason": "blacklisted"}]
        )

        with self.assertRaises(frappe.ValidationError):
            NewsmanMailServer().sendmail("shop@newsman.dev", "test-frappe-1@newsman.dev", MESSAGE)

    def test_it_tells_email_queue_that_no_smtp_extension_applies(self) -> None:
        server = NewsmanMailServer()

        assert server.session.has_extn("SIZE") is False
        assert server.session.has_extn("DSN") is False
        assert server.quit() is None
        assert self.api.requests == []


class TestEmailQueue(NewsmanTestCase):
    """Frappe's own ``EmailQueue.send()`` with the mixin in front of it."""

    def setUp(self) -> None:
        super().setUp()
        # send() commits as it goes; the test keeps everything in one transaction instead, so
        # that it is rolled back at the end.
        commit = patch.object(frappe.db, "commit")
        commit.start()
        self.addCleanup(commit.stop)
        account = patch.object(EmailQueue, "get_email_account", return_value=email_account())
        account.start()
        self.addCleanup(account.stop)
        # Frappe sends in a test only when this is set.
        frappe.flags.testing_email = True
        self.addCleanup(frappe.flags.pop, "testing_email", None)

    def queue(self, *recipients: str) -> Any:
        return frappe.get_doc(
            {
                "doctype": "Email Queue",
                "sender": "shop@newsman.dev",
                "message": MESSAGE,
                "status": "Not Sent",
                "recipients": [{"recipient": recipient} for recipient in recipients],
            }
        ).insert(ignore_permissions=True)

    def test_the_email_queue_document_carries_the_mixin(self) -> None:
        queue = self.queue("test-frappe-1@newsman.dev")

        assert isinstance(queue, NewsmanEmailQueue)
        assert isinstance(queue, EmailQueue)

    def test_with_the_switch_on_the_queue_sends_each_recipient_through_newsman(self) -> None:
        self.configure(send_mail=1)
        queue = self.queue("test-frappe-1@newsman.dev", "test-frappe-2@newsman.dev")
        self.api.reply([{"email": "test-frappe-1@newsman.dev", "status": "queued"}])
        self.api.reply([{"email": "test-frappe-2@newsman.dev", "status": "queued"}])

        queue.send(force_send=True)

        assert self.operations() == ["transactional.messageSendRaw"] * 2
        assert [request.params["recipients"] for request in self.api.requests] == [
            ["test-frappe-1@newsman.dev"],
            ["test-frappe-2@newsman.dev"],
        ]
        assert frappe.db.get_value("Email Queue", queue.name, "status") == "Sent"

    def test_an_email_newsman_refuses_stays_in_the_queue_with_its_error(self) -> None:
        self.configure(send_mail=1)
        queue = self.queue("test-frappe-1@newsman.dev")
        self.api.reply_error(17003, "Could not find the SMTP account")

        with self.assertRaises(ApiError):
            queue.send(force_send=True)

        status, error = frappe.db.get_value("Email Queue", queue.name, ["status", "error"])
        assert status == "Not Sent"
        assert "Could not find the SMTP account" in error

    def test_with_the_switch_off_the_queue_does_not_call_newsman(self) -> None:
        frappe.flags.pop("testing_email")
        queue = self.queue("test-frappe-1@newsman.dev")

        queue.send(force_send=True)

        assert self.api.requests == []
        # What Frappe does in a test in place of an SMTP send: it keeps the message.
        assert "Subject: Your order" in frappe.safe_decode(frappe.flags.sent_mail)

    def test_a_muted_site_sends_nothing_through_newsman_either(self) -> None:
        self.configure(send_mail=1)
        queue = self.queue("test-frappe-1@newsman.dev")

        with patch.object(frappe, "are_emails_muted", return_value=True):
            queue.send()

        assert self.api.requests == []
        assert frappe.db.get_value("Email Queue", queue.name, "status") == "Not Sent"
