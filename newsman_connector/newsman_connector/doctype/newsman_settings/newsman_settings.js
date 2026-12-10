frappe.ui.form.on("NewsMAN Settings", {
	refresh(frm) {
		const onload = frm.doc.__onload || {};

		// The order features need ERPNext.
		frm.toggle_display("orders_section", Boolean(onload.has_erpnext));

		const url = onload.webhook_url;
		frm.get_field("webhook_url_html").$wrapper.html(
			url
				? `<label class="control-label">${__("Webhook URL")}</label>
				   <pre style="white-space: pre-wrap; word-break: break-all;">${frappe.utils.escape_html(url)}</pre>
				   <p class="help-box small text-muted">${__(
						"Give this address to NewsMAN as the webhook of the list. Keep it secret."
					)}</p>`
				: `<p class="help-box small text-muted">${__(
						"Switch the webhook on and save: its address is shown here."
					)}</p>`
		);

		load_lists(frm);
	},

	test_connection(frm) {
		when_saved(frm, () =>
			frm.call("test_connection").then((r) => {
				const result = r.message || {};
				let message = __("NewsMAN answered: the account has {0} list(s).", [result.lists]);
				if (frm.doc.list_id) {
					message +=
						" " +
						(result.list_name
							? __("The chosen list is {0}.", [
									frappe.utils.escape_html(result.list_name).bold(),
								])
							: __("The chosen list is not one of them."));
				}
				frappe.msgprint({
					title: __("NewsMAN"),
					message,
					indicator: !frm.doc.list_id || result.list_name ? "green" : "orange",
				});
			})
		);
	},

	sync_now(frm) {
		when_saved(frm, () =>
			frm.call("sync_now").then(() =>
				frappe.show_alert({
					message: __("The sync was queued. Reload the page to see its result."),
					indicator: "green",
				})
			)
		);
	},

	send_all_orders(frm) {
		when_saved(frm, () =>
			frappe.confirm(__("Send every submitted sales order to NewsMAN?"), () =>
				frm.call("send_all_orders").then(() =>
					frappe.show_alert({
						message: __("The orders were queued. Reload the page to see the result."),
						indicator: "green",
					})
				)
			)
		);
	},
});

// The buttons work with the saved settings: the API key is kept on the server only.
function when_saved(frm, action) {
	if (frm.is_dirty()) {
		frappe.msgprint(__("Save the settings first."));
		return;
	}
	action();
}

// Fills the "List" field with the lists of the account. Without a saved API key, or when
// NewsMAN cannot be reached, the field keeps the list already chosen.
function load_lists(frm) {
	const keep = frm.doc.list_id ? [{ value: frm.doc.list_id, label: frm.doc.list_id }] : [];
	const set_options = (lists) => {
		frm.set_df_property("list_id", "options", [{ value: "", label: "" }, ...lists]);
		frm.refresh_field("list_id");
	};

	set_options(keep);
	if (!frm.doc.api_key || frm.is_dirty()) {
		return;
	}
	frappe.call({
		doc: frm.doc,
		method: "get_lists",
		// A wrong key is reported by "Test connection", not on every load of the form.
		error: () => {},
	}).then((r) => {
		const lists = (r && r.message) || [];
		const known = lists.some((entry) => entry.value === frm.doc.list_id);
		set_options(known ? lists : [...keep, ...lists]);
	});
}
