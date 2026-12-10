"""Sends the email of the site through the NewsMAN transactional API in place of SMTP.

Frappe sends every email from its Email Queue: ``EmailQueue.send()`` builds the MIME message of
each recipient and hands it to the SMTP server of the Email Account (or to the Frappe Mail
client). ``send()`` takes the server to use as an argument. With "Send the email of this site
through NewsMAN" on in NewsMAN Settings, the mixin below gives it a server that hands the
message to NewsMAN instead. With the switch off, the call goes to Frappe unchanged.

The mixin is added to Email Queue by the ``extend_doctype_class`` hook.
"""

from typing import Any

import frappe
from frappe import _
from newsman import TransactionalMailer

from newsman_connector.client import get_client, get_list_id, get_settings


def is_on() -> bool:
    """True when the site sends its email through NewsMAN."""
    return bool(get_settings().send_mail)


class NewsmanEmailQueue:
    """Mixin for the Email Queue document: sends through NewsMAN when the switch is on."""

    def send(
        self,
        smtp_server_instance: Any = None,
        frappe_mail_client: Any = None,
        force_send: bool = False,
    ) -> Any:
        if is_on():
            smtp_server_instance = frappe_mail_client = NewsmanMailServer()

        return super().send(
            smtp_server_instance=smtp_server_instance,
            frappe_mail_client=frappe_mail_client,
            force_send=force_send,
        )


class NewsmanMailServer:
    """Stands where Email Queue expects the SMTP server of an Email Account.

    It answers what ``EmailQueue.send()`` asks of an SMTP server and of its session, and also
    what it asks of a Frappe Mail client, so the account can be of either kind. Each message is
    one call of ``transactional.messageSendRaw``, to one recipient: Email Queue sends to its
    recipients one at a time.
    """

    #: An SMTP session tells its size limit here; NewsMAN checks the size itself.
    esmtp_features: dict[str, str] = {}  # noqa: RUF012

    def __init__(self) -> None:
        self._mailer: TransactionalMailer | None = None

    @property
    def session(self) -> NewsmanMailServer:
        return self

    def has_extn(self, name: str) -> bool:
        """No SMTP extension (SIZE, DSN) applies."""
        return False

    def sendmail(
        self,
        from_addr: str,
        to_addrs: str,
        msg: bytes | str,
        mail_options: object = (),
        rcpt_options: object = (),
    ) -> None:
        """What Email Queue calls for an SMTP account."""
        self._send(msg, to_addrs)

    def send_raw(
        self, sender: str, recipients: str, message: bytes | str, is_newsletter: bool = False
    ) -> None:
        """What Email Queue calls for a Frappe Mail account."""
        self._send(message, recipients)

    def quit(self) -> None:
        """Nothing to close: every call to NewsMAN is a request of its own."""

    def _send(self, message: bytes | str, recipient: str) -> None:
        if self._mailer is None:
            self._mailer = TransactionalMailer(
                get_client(),
                list_id=get_list_id(),
                account_id=get_settings().smtp_account_id or None,
            )
        text = message.decode("utf-8") if isinstance(message, bytes) else message
        for result in self._mailer.send_raw(text, [recipient]):
            if result.get("status") != "queued":
                # Raised inside Email Queue: the email is marked as not sent and tried again.
                frappe.throw(
                    _("NewsMAN did not accept the email for {0}: {1}").format(
                        result.get("email") or recipient,
                        result.get("reason") or result.get("status") or "",
                    )
                )
