"""The background jobs: what the scheduler runs, and what the buttons of the settings queue.

bench --site <site> execute newsman_connector.tasks.sync
"""

from collections.abc import Callable
from typing import Any

import frappe
from frappe.utils import now_datetime
from newsman import NewsmanError

from newsman_connector import contacts, orders
from newsman_connector.client import SETTINGS, get_settings, has_erpnext


def sync() -> str | None:
    """Sends what changed since the last run: the contacts, then the sales orders.

    Each part runs only when its switch in NewsMAN Settings is on (the orders also need
    ERPNext). What happened is written to "Last sync" in the settings; a failure is also kept
    in the Error Log.

    :returns: The line written to "Last sync"; None when nothing is switched on
    """
    settings = get_settings()
    parts: list[str] = []
    if settings.sync_contacts:
        parts.append(_run("Contacts", contacts.sync_contacts, _contacts_line))
    if settings.sync_orders and has_erpnext():
        parts.append(_run("Orders", orders.sync_orders, _orders_line))

    return _note(parts)


def send_all_orders() -> str | None:
    """The first load: sends every submitted sales order."""
    if not has_erpnext():
        return None

    def everything() -> dict[str, Any]:
        return orders.sync_orders(everything=True)

    return _note([_run("All orders", everything, _orders_line)])


def _run(
    label: str, job: Callable[[], dict[str, Any]], line: Callable[[dict[str, Any]], str]
) -> str:
    """Runs one part and says in a line how it went. A failure of NewsMAN does not stop the rest."""
    try:
        return f"{label}: {line(job())}"
    except (NewsmanError, frappe.ValidationError) as error:
        frappe.log_error(title=f"NewsMAN: {label.lower()} sync failed")
        return f"{label}: failed ({error})"


def _contacts_line(result: dict[str, Any]) -> str:
    imports = ", ".join(result["import_ids"])

    return f"{result['sent']} sent" + (f" (import {imports})" if imports else "")


def _orders_line(result: dict[str, Any]) -> str:
    line = f"{result['sent']} sent, {result['saved']} saved"
    if result.get("statuses"):
        line += f", {result['statuses']} status change(s) sent"
    if result["skipped"]:
        line += f", {len(result['skipped'])} skipped (no email or no items)"
    if result["failed"]:
        line += f", {len(result['failed'])} refused: {', '.join(sorted(result['failed'])[:10])}"

    return line


def _note(parts: list[str]) -> str | None:
    """Writes the result of a run to "Last sync" in NewsMAN Settings."""
    if not parts:
        return None
    message = f"{now_datetime():%Y-%m-%d %H:%M}  " + "; ".join(parts)
    frappe.db.set_single_value(SETTINGS, "last_sync_message", message, update_modified=False)

    return message
