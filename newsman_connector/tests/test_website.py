import frappe
from frappe.utils import set_request
from frappe.website.serve import get_response

from newsman_connector.tests.utils import NewsmanTestCase
from newsman_connector.website import tracking_script, update_website_context

REMARKETING_ID = "12345-1234-000000000000000000000000-0123456789abcdef"


class TestWebsite(NewsmanTestCase):
    def test_the_script_is_added_to_the_page_when_tracking_is_on(self) -> None:
        self.configure(tracking_enabled=1, remarketing_id=REMARKETING_ID)

        added = update_website_context(frappe._dict())

        assert added["body_include"].startswith("<script>")
        assert REMARKETING_ID in added["body_include"]

    def test_what_another_app_put_before_the_end_of_the_page_is_kept(self) -> None:
        self.configure(tracking_enabled=1, remarketing_id=REMARKETING_ID)

        added = update_website_context(frappe._dict(body_include="<!-- other -->"))

        assert added["body_include"].startswith("<!-- other --><script>")

    def test_nothing_is_added_while_tracking_is_off(self) -> None:
        self.configure(tracking_enabled=0, remarketing_id=REMARKETING_ID)

        assert tracking_script() is None
        assert update_website_context(frappe._dict()) is None

    def test_a_remarketing_id_of_the_wrong_shape_is_refused_by_the_settings(self) -> None:
        with self.assertRaises(frappe.ValidationError):
            self.configure(tracking_enabled=1, remarketing_id="not-an-id")

    def test_tracking_cannot_be_switched_on_without_a_remarketing_id(self) -> None:
        with self.assertRaises(frappe.ValidationError):
            self.configure(tracking_enabled=1, remarketing_id="")

    def test_a_website_page_is_served_with_the_script(self) -> None:
        self.configure(tracking_enabled=1, remarketing_id=REMARKETING_ID)
        # The login page, as a visitor who is not logged in gets it.
        frappe.set_user("Guest")
        self.addCleanup(frappe.set_user, "Administrator")
        self.addCleanup(delattr, frappe.local, "request")

        set_request(method="GET", path="/login")
        html = get_response().get_data(as_text=True)

        assert REMARKETING_ID in html
        assert html.index(REMARKETING_ID) < html.index("</body>")
