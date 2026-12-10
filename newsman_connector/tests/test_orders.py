import datetime
import unittest
from typing import Any

import frappe
from frappe.utils import add_to_date, now_datetime, today
from newsman import ApiError, InvalidArgumentError

from newsman_connector import tasks
from newsman_connector.client import has_erpnext
from newsman_connector.orders import SENT, order_names, sync_orders, to_order
from newsman_connector.tests.utils import NewsmanTestCase, make_contact, saved_orders


def sales_order(**fields: Any) -> Any:
    """What ``to_order`` reads of a Sales Order, as a plain object."""
    order = {
        "name": "SAL-ORD-2026-00042",
        "customer": "",
        "customer_name": "Ana Pop",
        "contact_email": "test-frappe-1@newsman.dev",
        "contact_mobile": "0700000001",
        "currency": "RON",
        "grand_total": 64.98,
        "rounded_total": 0,
        "status": "To Deliver and Bill",
        "transaction_date": datetime.date(2026, 12, 8),
        "creation": datetime.datetime(2026, 12, 8, 14, 30, 5, 123456),
        "items": [frappe._dict(item_code="NZM-1", qty=2.0, rate=24.99)],
        "taxes": [],
    }
    order.update(fields)

    return frappe._dict(order)


class TestOrderMapping(NewsmanTestCase):
    def test_a_sales_order_is_mapped_with_its_buyer_its_totals_and_its_items(self) -> None:
        assert to_order(sales_order()) == {
            "order_no": "SAL-ORD-2026-00042",
            "email": "test-frappe-1@newsman.dev",
            "firstname": "Ana Pop",
            "lastname": "",
            "phone": "0700000001",
            "status": "To Deliver and Bill",
            "created_at": "2026-12-08 14:30:05",
            "shipping": 0.0,
            "fees": 0,
            "total": 64.98,
            "currency": "RON",
            "products": [{"id": "NZM-1", "quantity": 2, "price": 24.99, "variation_code": ""}],
        }

    def test_the_names_come_from_the_contact_person_of_the_order(self) -> None:
        contact = make_contact("test-frappe-2@newsman.dev", "Ion", "Radu")

        order = to_order(sales_order(contact_person=contact.name, contact_email=""))

        assert (order["email"], order["firstname"], order["lastname"]) == (
            "test-frappe-2@newsman.dev",
            "Ion",
            "Radu",
        )

    def test_the_grand_total_is_sent_not_the_rounded_total(self) -> None:
        assert to_order(sales_order(grand_total=49.98, rounded_total=50.0))["total"] == 49.98

    def test_a_discount_is_sent_with_its_amount(self) -> None:
        order = to_order(sales_order(discount_amount=5.0))

        assert order["discount"] == 5.0
        assert order["discount_code"] is None
        assert "discount" not in to_order(sales_order())

    def test_the_phone_of_the_contact_is_used_when_there_is_no_mobile(self) -> None:
        order = to_order(sales_order(contact_mobile=None, contact_phone="0210000000"))

        assert order["phone"] == "0210000000"

    def test_an_order_dated_another_day_is_sent_with_its_date_only(self) -> None:
        order = to_order(sales_order(transaction_date="2026-12-01"))

        assert order["created_at"] == "2026-12-01 00:00:00"

    def test_a_part_quantity_stays_a_part_and_a_line_without_quantity_is_left_out(self) -> None:
        items = [
            frappe._dict(item_code="NZM-1", qty=1.5, rate=10.0),
            frappe._dict(item_code="NZM-2", qty=0, rate=3.0),
        ]

        products = to_order(sales_order(items=items))["products"]

        assert products == [{"id": "NZM-1", "quantity": 1.5, "price": 10.0, "variation_code": ""}]

    def test_an_order_without_an_email_cannot_be_mapped(self) -> None:
        with self.assertRaises(InvalidArgumentError):
            to_order(sales_order(contact_email=""))

    def test_an_order_without_items_cannot_be_mapped(self) -> None:
        with self.assertRaises(InvalidArgumentError):
            to_order(sales_order(items=[]))


class TestOrderSync(NewsmanTestCase):
    """Real sales orders: needs ERPNext with a company (the setup wizard done)."""

    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        if not has_erpnext():
            raise unittest.SkipTest("ERPNext is not installed on this site.")
        companies = frappe.get_all("Company", pluck="name", limit=1)
        if not companies:
            raise unittest.SkipTest("ERPNext has no company yet: finish its setup wizard.")
        cls.company = companies[0]

    def setUp(self) -> None:
        super().setUp()
        self.since = now_datetime()
        self.configure(sync_orders=1, orders_synced_at=self.since)
        self.customer = frappe.get_doc(
            {
                "doctype": "Customer",
                "customer_name": "Nzm Test Buyer",
                "customer_type": "Individual",
            }
        ).insert()
        self.contact = make_contact(
            "test-frappe-1@newsman.dev",
            "Ana",
            "Pop",
            phone_nos=[{"phone": "0700000001", "is_primary_mobile_no": 1}],
            links=[{"link_doctype": "Customer", "link_name": self.customer.name}],
        )
        self.item = frappe.get_doc(
            {
                "doctype": "Item",
                "item_code": "NZM-TEST-ITEM",
                "item_name": "Nzm test item",
                "item_group": frappe.get_all("Item Group", {"is_group": 0}, pluck="name")[0],
                "stock_uom": "Nos",
                "is_stock_item": 0,
            }
        ).insert()

    def make_order(self, *, submit: bool = True, **fields: Any) -> Any:
        order = frappe.get_doc(
            {
                "doctype": "Sales Order",
                "company": self.company,
                "customer": self.customer.name,
                "transaction_date": today(),
                "delivery_date": today(),
                "items": [{"item_code": self.item.name, "qty": 2, "rate": 24.99}],
                **fields,
            }
        ).insert()
        if submit:
            order.submit()

        return order

    def test_a_submitted_sales_order_is_sent_to_remarketing(self) -> None:
        order = self.make_order()
        self.api.reply_with(saved_orders)

        result = sync_orders()

        request = self.api.last_request
        assert request.operation == "remarketing.saveOrders"
        assert str(request.params["list_id"]) == "1000"
        (sent,) = request.params["orders"]
        assert sent["order_no"] == order.name
        assert (sent["email"], sent["firstname"], sent["lastname"]) == (
            "test-frappe-1@newsman.dev",
            "Ana",
            "Pop",
        )
        assert sent["phone"] == "0700000001"
        assert sent["currency"] == order.currency
        assert sent["total"] == order.grand_total
        assert sent["products"] == [
            {"id": "NZM-TEST-ITEM", "quantity": 2, "price": 24.99, "variation_code": ""}
        ]
        assert sent["created_at"].startswith(today())
        assert result == {"sent": 1, "saved": 1, "statuses": 0, "skipped": [], "failed": {}}
        assert frappe.db.get_value(SENT, order.name, "status") == order.status

    def test_an_additional_discount_is_sent(self) -> None:
        self.make_order(apply_discount_on="Grand Total", discount_amount=5)
        self.api.reply_with(saved_orders)

        sync_orders()

        (sent,) = self.api.last_request.params["orders"]
        assert sent["discount"] == 5.0

    def test_a_draft_is_not_sent(self) -> None:
        self.make_order(submit=False)

        assert sync_orders()["sent"] == 0
        assert self.api.requests == []

    def test_only_the_orders_changed_since_the_last_run_are_sent(self) -> None:
        order = self.make_order()
        self.configure(orders_synced_at=add_to_date(now_datetime(), seconds=1))

        assert list(order_names(self.since)) == [order.name]
        assert sync_orders()["sent"] == 0

    def test_the_first_load_sends_the_orders_that_did_not_change_too(self) -> None:
        order = self.make_order()
        self.configure(orders_synced_at=add_to_date(now_datetime(), days=1))
        self.api.reply_with(saved_orders)

        tasks.send_all_orders()

        numbers = [sent["order_no"] for sent in self.api.last_request.params["orders"]]
        assert order.name in numbers

    def test_an_order_whose_buyer_has_no_email_is_skipped(self) -> None:
        frappe.delete_doc("Contact", self.contact.name, force=True)
        order = self.make_order()

        result = sync_orders()

        assert result["skipped"] == [order.name]
        assert self.api.requests == []

    def test_an_order_newsman_refuses_is_reported(self) -> None:
        order = self.make_order()
        self.api.reply({order.name: {"saved": False, "errors": ["Invalid email"]}})

        result = sync_orders()

        assert result["saved"] == 0
        assert result["failed"] == {order.name: ["Invalid email"]}

    def test_a_failed_run_is_sent_again_by_the_next_one(self) -> None:
        self.make_order()
        self.api.reply_error(500, "Internal error")

        with self.assertRaises(ApiError):
            sync_orders()

        kept = frappe.db.get_single_value("NewsMAN Settings", "orders_synced_at")
        assert kept == self.since

    def test_the_scheduled_job_sends_the_orders_when_their_switch_is_on(self) -> None:
        self.make_order()
        self.api.reply_with(saved_orders)

        message = tasks.sync()

        assert self.operations() == ["remarketing.saveOrders"]
        assert "Orders: 1 sent, 1 saved" in message

    def sent_and_cancelled(self) -> Any:
        """An order NewsMAN saved, then cancelled in ERPNext."""
        order = self.make_order()
        self.api.reply_with(saved_orders)
        sync_orders()
        order.cancel()

        return order

    def test_a_cancelled_order_sends_its_new_status_once(self) -> None:
        order = self.sent_and_cancelled()
        self.api.reply(True)

        result = sync_orders()

        request = self.api.last_request
        assert request.operation == "remarketing.setPurchaseStatus"
        assert request.params["order_id"] == order.name
        assert request.params["status"] == "Cancelled"
        assert str(request.params["list_id"]) == "1000"
        assert result["statuses"] == 1
        assert result["sent"] == 0
        assert frappe.db.get_value(SENT, order.name, "status") == "Cancelled"

        calls = len(self.api.requests)
        sync_orders()
        assert len(self.api.requests) == calls

    def test_a_status_newsman_refuses_is_reported_and_tried_again_next_time(self) -> None:
        order = self.sent_and_cancelled()
        self.api.reply_error(1505, "No site_id for list_id: 1000")

        result = sync_orders()

        assert result["statuses"] == 0
        assert list(result["failed"]) == [order.name]
        assert frappe.db.get_value(SENT, order.name, "status") != "Cancelled"
        self.api.reply(True)
        assert sync_orders()["statuses"] == 1

    def test_a_draft_that_was_never_sent_sends_no_status(self) -> None:
        order = self.make_order(submit=False)
        frappe.delete_doc("Sales Order", order.name)

        assert sync_orders()["statuses"] == 0
        assert self.api.requests == []

    def test_the_scheduled_job_says_how_many_status_changes_were_sent(self) -> None:
        self.sent_and_cancelled()
        self.api.reply(True)

        message = tasks.sync()

        assert "1 status change(s) sent" in message
