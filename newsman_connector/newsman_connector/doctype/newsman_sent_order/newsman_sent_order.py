from frappe.model.document import Document


class NewsMANSentOrder(Document):
    """A sales order sent to NewsMAN remarketing, and the status NewsMAN has for it.

    Written by ``newsman_connector.orders``. Deleting a row stops the changes of the status of
    that order from being sent, until the order is sent again.
    """
