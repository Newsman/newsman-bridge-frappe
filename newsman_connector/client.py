"""The NewsMAN client of the site, made from NewsMAN Settings.

    from newsman_connector.client import get_client

    lists = get_client().list.all()

Every call the app makes to NewsMAN goes through :func:`get_client`. A test gives it the SDK's
fake API, and nothing leaves the machine::

    from newsman.testing import MockApi

    api = MockApi()
    frappe.flags.newsman_transport = api      # every get_client() of the test uses it
    get_client(transport=api)                 # or for one client only
"""

from typing import Any

import frappe
from frappe import _
from newsman import Newsman

from newsman_connector import __version__

SETTINGS = "NewsMAN Settings"


def get_settings() -> Any:
    """The NewsMAN Settings document of the site."""
    return frappe.get_cached_doc(SETTINGS)


def get_client(*, transport: Any = None, **options: Any) -> Newsman:
    """The SDK client that talks to NewsMAN with the API key of NewsMAN Settings.

    :param transport: What makes the HTTP calls, in place of the network: a
        ``newsman.testing.MockApi`` in tests. Default: ``frappe.flags.newsman_transport`` when a
        test set it, else the network.
    :param options: Other options of ``newsman.Newsman`` (``timeout``, ``max_retries``, ...)
    :raises frappe.ValidationError: When NewsMAN Settings has no API key
    """
    token = get_settings().get_password("api_key", raise_exception=False)
    if not token:
        frappe.throw(_("Enter the API key in NewsMAN Settings first."), title=_("NewsMAN"))

    if transport is None:
        transport = frappe.flags.get("newsman_transport")
    if transport is None and frappe.in_test:
        # A test that forgot its fake API must not reach the real one.
        frappe.throw(_("A test must give the NewsMAN client a transport."))

    options.setdefault("user_agent_suffix", f"newsman-connector-frappe/{__version__}")

    return Newsman(token, transport=transport, **options)


def get_list_id() -> str:
    """The list chosen in NewsMAN Settings.

    :raises frappe.ValidationError: When no list is chosen
    """
    list_id = (get_settings().list_id or "").strip()
    if not list_id:
        frappe.throw(_("Choose the list in NewsMAN Settings first."), title=_("NewsMAN"))

    return list_id


def has_erpnext() -> bool:
    """True when ERPNext is installed on the site: the order features need its Sales Order."""
    return "erpnext" in frappe.get_installed_apps()
