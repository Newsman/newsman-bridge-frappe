"""The NewsMAN tracking script on the website pages.

Frappe prints ``body_include`` at the end of every page made from its base template; the hook
``update_website_context`` adds the script there when "Add the NewsMAN tracking script to the
website pages" is on in NewsMAN Settings. The script records page views. The desk is not a
website page and does not get it.
"""

from typing import Any

from newsman import InvalidArgumentError, TrackingScript

from newsman_connector.client import get_settings


def update_website_context(context: Any) -> dict[str, str] | None:
    """Adds the tracking script to what the page prints before ``</body>``."""
    script = tracking_script()
    if script is None:
        return None

    return {"body_include": (context.get("body_include") or "") + script}


def tracking_script() -> str | None:
    """The script element for the remarketing id of the settings; None when tracking is off."""
    settings = get_settings()
    if not settings.tracking_enabled or not settings.remarketing_id:
        return None
    try:
        return TrackingScript(settings.remarketing_id).render()
    except InvalidArgumentError:
        return None
