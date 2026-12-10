"""Sends the contacts of the site to the NewsMAN list.

    from newsman_connector.contacts import count_contacts, sync_contacts

    count_contacts()          # how many contacts the next run would send
    sync_contacts()           # the contacts changed since the last run
    sync_contacts(full=True)  # every contact

A contact is sent with its primary email address and its first and last name. Customers and
leads reach NewsMAN through their contacts. Never sent: a contact marked "Unsubscribed", and an
address that has a global Email Unsubscribe record.
"""

import datetime
from collections.abc import Iterator
from typing import Any

import frappe
from frappe.utils import now_datetime
from newsman import Newsman, SubscriberImporter

from newsman_connector.client import SETTINGS, get_client, get_list_id, get_settings

#: How many contacts are read from the database at a time.
PAGE_SIZE = 500

#: The value of "Which contacts" that leaves out suppliers, users and other contacts.
CUSTOMERS_AND_LEADS = "Contacts of customers and leads"


def contact_rows(
    since: datetime.datetime | str | None = None, *, page_size: int = PAGE_SIZE
) -> Iterator[dict[str, str]]:
    """The contacts to send, one dict per contact, read from the database page by page.

    :param since: Only the contacts changed at or after this time. Default: all.
    :param page_size: How many contacts one database query reads
    :returns: ``{"email": ..., "firstname": ..., "lastname": ...}`` for each contact
    """
    only_parties = get_settings().contact_scope == CUSTOMERS_AND_LEADS
    # The pages follow the name of the contact, so that a contact saved while the run goes on
    # neither hides another one nor comes twice.
    last_name = ""
    while True:
        filters: list[list[Any]] = [
            ["unsubscribed", "=", 0],
            ["email_id", "is", "set"],
            ["name", ">", last_name],
        ]
        if since:
            filters.append(["modified", ">=", since])
        page = frappe.get_all(
            "Contact",
            filters=filters,
            fields=["name", "email_id", "first_name", "last_name"],
            order_by="name asc",
            limit_page_length=page_size,
        )
        if not page:
            return
        last_name = page[-1].name

        blocked = _globally_unsubscribed([row.email_id for row in page])
        linked = _linked_to_parties([row.name for row in page]) if only_parties else None
        for row in page:
            email = (row.email_id or "").strip()
            if email == "" or email.lower() in blocked:
                continue
            if linked is not None and row.name not in linked:
                continue
            yield {
                "email": email,
                "firstname": (row.first_name or "").strip(),
                "lastname": (row.last_name or "").strip(),
            }


def count_contacts(since: datetime.datetime | str | None = None) -> int:
    """How many contacts :func:`contact_rows` gives: what a run would send."""
    return sum(1 for _ in contact_rows(since))


def sync_contacts(newsman: Newsman | None = None, *, full: bool = False) -> dict[str, Any]:
    """Sends the contacts changed since the last run to the list, as one or more imports.

    NewsMAN imports in the background: the function returns when the contacts are handed over.
    The time of the run is kept in NewsMAN Settings ("Contacts sent up to") only when every
    call went through, so a failed run is sent again by the next one.

    :param newsman: The client to use. Default: the one of NewsMAN Settings.
    :param full: Send every contact, not only the changed ones
    :returns: ``{"sent": <how many contacts>, "import_ids": [<the imports NewsMAN queued>]}``
    :raises newsman.NewsmanError: When a call fails
    """
    newsman = newsman or get_client()
    list_id = get_list_id()
    since = None if full else get_settings().contacts_synced_at
    started = now_datetime()

    sent = 0

    def counted() -> Iterator[dict[str, str]]:
        nonlocal sent
        for row in contact_rows(since):
            sent += 1
            yield row

    import_ids = SubscriberImporter(newsman).import_(list_id, counted())
    frappe.db.set_single_value(SETTINGS, "contacts_synced_at", started, update_modified=False)

    return {"sent": sent, "import_ids": import_ids}


def _globally_unsubscribed(emails: list[str]) -> set[str]:
    """Those of the addresses, in lower case, that have a global Email Unsubscribe record."""
    if not emails:
        return set()
    found = frappe.get_all(
        "Email Unsubscribe",
        filters={"email": ["in", emails], "global_unsubscribe": 1},
        pluck="email",
    )

    return {(email or "").strip().lower() for email in found}


def _linked_to_parties(names: list[str]) -> set[str]:
    """Those of the contacts that are linked to a customer or to a lead."""
    found = frappe.get_all(
        "Dynamic Link",
        filters={
            "parenttype": "Contact",
            "parent": ["in", names],
            "link_doctype": ["in", ["Customer", "Lead"]],
        },
        pluck="parent",
    )

    return set(found)
