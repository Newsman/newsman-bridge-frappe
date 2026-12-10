import frappe
from newsman.testing import MockApi

from newsman_connector import __version__
from newsman_connector.client import get_client, get_list_id, get_settings
from newsman_connector.tests.utils import NewsmanTestCase


class TestClient(NewsmanTestCase):
    def test_the_client_is_made_with_the_api_key_of_the_settings(self) -> None:
        self.api.reply([])

        get_client().list.all()

        request = self.api.last_request
        assert request.operation == "list.all"
        assert request.headers["authorization"] == "Bearer 1-testkey"

    def test_the_client_names_the_app_in_its_user_agent(self) -> None:
        self.api.reply([])

        get_client().list.all()

        agent = self.api.last_request.headers["user-agent"]
        assert agent.endswith(f"newsman-connector-frappe/{__version__}")

    def test_a_transport_given_by_name_is_used_for_that_client_only(self) -> None:
        other = MockApi().reply([])

        get_client(transport=other).list.all()

        assert len(other.requests) == 1
        assert self.api.requests == []

    def test_other_options_reach_the_sdk_client(self) -> None:
        assert get_client(timeout=120).config.timeout == 120

    def test_without_an_api_key_no_client_is_made(self) -> None:
        self.configure(api_key="")

        with self.assertRaises(frappe.ValidationError):
            get_client()

    def test_a_test_without_a_transport_cannot_reach_the_network(self) -> None:
        frappe.flags.pop("newsman_transport")

        with self.assertRaises(frappe.ValidationError):
            get_client()

    def test_the_api_key_is_kept_as_a_password(self) -> None:
        settings = get_settings()

        assert "testkey" not in (settings.api_key or "")
        assert settings.get_password("api_key") == "1-testkey"
        assert frappe.get_meta("NewsMAN Settings").get_field("api_key").fieldtype == "Password"

    def test_without_a_list_nothing_can_be_sent(self) -> None:
        self.configure(list_id="")

        with self.assertRaises(frappe.ValidationError):
            get_list_id()
