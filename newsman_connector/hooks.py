app_name = "newsman_connector"
app_title = "NewsMAN Connector"
app_publisher = "NewsMAN"
app_description = "NewsMAN for Frappe and ERPNext"
app_email = "info@newsman.com"
app_license = "mit"

# Scheduled Tasks
# ---------------

# Contacts and sales orders changed since the last run go to NewsMAN, when their switches in
# NewsMAN Settings are on. "Long" gives the job the time a first run over many rows needs.
scheduler_events = {
    "hourly_long": ["newsman_connector.tasks.sync"],
}

# Website
# -------

# Adds the NewsMAN tracking script to the website pages, when its switch is on.
update_website_context = ["newsman_connector.website.update_website_context"]

# Extend DocType Class
# --------------------

# Email Queue sends through NewsMAN when "Send email through NewsMAN" is on. When it is off the
# mixin hands every call to Frappe's own code unchanged.
extend_doctype_class = {
    "Email Queue": ["newsman_connector.mail.NewsmanEmailQueue"],
}
