import frappe


def get_context(context):
	csrf_token = frappe.sessions.get_csrf_token()
	frappe.db.commit()  # nosemgrep
	boot = {
		"csrf_token": csrf_token,
		"site_name": frappe.local.site,
	}
	context.boot = boot
