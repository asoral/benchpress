# Copyright (c) 2026, Venkatesh and contributors
# For license information, please see license.txt

import subprocess
import time

import requests

import frappe


def _get_settings():
	s = frappe.get_cached_doc("BenchPress Settings")
	api_key = s.godaddy_api_key
	api_secret = s.get_password("godaddy_api_secret")
	base_domain = s.base_domain
	if not api_key or not api_secret:
		frappe.throw("GoDaddy API Key and Secret are required in BenchPress Settings.")
	if not base_domain:
		frappe.throw("Base Domain is required in BenchPress Settings.")
	return api_key, api_secret, base_domain


def _godaddy_headers(api_key: str, api_secret: str) -> dict:
	return {
		"Authorization": f"sso-key {api_key}:{api_secret}",
		"Content-Type": "application/json",
	}


def _get_domain_parts(base_domain: str) -> tuple[str, str]:
	"""Split 'cloud.dexciss.tech' into subdomain='cloud' and root='dexciss.tech'."""
	parts = base_domain.split(".")
	if len(parts) >= 3:
		return ".".join(parts[:-2]), ".".join(parts[-2:])
	return "", base_domain


def _set_txt_record(api_key: str, api_secret: str, root_domain: str, name: str, values: list[str]) -> None:
	"""Set TXT record(s) on GoDaddy. Replaces existing records for that name."""
	url = f"https://api.godaddy.com/v1/domains/{root_domain}/records/TXT/{name}"
	headers = _godaddy_headers(api_key, api_secret)
	body = [{"data": v, "ttl": 600} for v in values]
	resp = requests.put(url, json=body, headers=headers, timeout=30)
	if resp.status_code not in (200, 204):
		frappe.throw(f"GoDaddy API error setting TXT record: {resp.status_code} {resp.text}")


def _delete_txt_record(api_key: str, api_secret: str, root_domain: str, name: str) -> None:
	"""Delete TXT record from GoDaddy."""
	url = f"https://api.godaddy.com/v1/domains/{root_domain}/records/TXT/{name}"
	headers = _godaddy_headers(api_key, api_secret)
	requests.delete(url, headers=headers, timeout=30)


def _wait_for_txt(name: str, root_domain: str, expected_values: list[str], timeout: int = 120) -> bool:
	"""Poll DNS until TXT record contains all expected values."""
	import dns.resolver

	fqdn = f"{name}.{root_domain}"
	deadline = time.time() + timeout
	while time.time() < deadline:
		try:
			answers = dns.resolver.resolve(fqdn, "TXT", lifetime=10)
			found = {r.strings[0].decode() for r in answers}
			if all(v in found for v in expected_values):
				return True
		except Exception:
			pass
		time.sleep(10)
	return False


def _run_certbot_with_hook(base_domain: str, pre_hook_script: str, post_hook_script: str) -> str:
	"""Run certbot with manual-auth-hook scripts."""
	result = subprocess.run(
		[
			"sudo", "certbot", "certonly",
			"--manual",
			"--preferred-challenges", "dns",
			"--manual-auth-hook", pre_hook_script,
			"--manual-cleanup-hook", post_hook_script,
			"--non-interactive",
			"--agree-tos",
			"--email", frappe.db.get_value("User", "Administrator", "email") or f"admin@{base_domain}",
			"-d", f"*.{base_domain}",
			"-d", base_domain,
		],
		capture_output=True,
		text=True,
		timeout=300,
	)
	return result.stdout + result.stderr


def issue_wildcard_cert() -> dict:
	"""
	Issue a wildcard SSL cert for *.base_domain using GoDaddy API for DNS challenge.
	Uses certbot manual hooks to set/clean TXT records automatically.
	"""
	api_key, api_secret, base_domain = _get_settings()
	subdomain, root_domain = _get_domain_parts(base_domain)
	txt_name = f"_acme-challenge.{subdomain}" if subdomain else "_acme-challenge"

	python_bin = subprocess.run(["which", "python3"], capture_output=True, text=True).stdout.strip()

	# Write hook scripts that use GoDaddy API via Python for reliable JSON handling
	# The auth hook is called once per challenge — it must APPEND to existing TXT records
	auth_hook = f"""\
#!/bin/bash
{python_bin} - "$CERTBOT_VALIDATION" << 'PYEOF'
import sys, json, urllib.request, urllib.error

validation = sys.argv[1]
api_key = "{api_key}"
api_secret = "{api_secret}"
root_domain = "{root_domain}"
txt_name = "{txt_name}"
url = f"https://api.godaddy.com/v1/domains/{{root_domain}}/records/TXT/{{txt_name}}"
headers = {{
    "Authorization": f"sso-key {{api_key}}:{{api_secret}}",
    "Content-Type": "application/json",
}}

# Fetch existing records
try:
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req) as r:
        existing = json.loads(r.read())
except Exception:
    existing = []

# Keep existing + add new
records = [r for r in existing if r.get("data") != validation]
records.append({{"data": validation, "ttl": 600}})

body = json.dumps(records).encode()
req = urllib.request.Request(url, data=body, headers=headers, method="PUT")
try:
    with urllib.request.urlopen(req) as r:
        print("GoDaddy TXT updated:", r.status)
except urllib.error.HTTPError as e:
    print("GoDaddy error:", e.read().decode())
    sys.exit(1)
PYEOF

# Wait for DNS propagation
sleep 60
"""

	cleanup_hook = f"""\
#!/bin/bash
{python_bin} - << 'PYEOF'
import urllib.request

url = "https://api.godaddy.com/v1/domains/{root_domain}/records/TXT/{txt_name}"
headers = {{
    "Authorization": "sso-key {api_key}:{api_secret}",
    "Content-Type": "application/json",
}}
req = urllib.request.Request(url, headers=headers, method="DELETE")
try:
    with urllib.request.urlopen(req) as r:
        print("Cleaned up TXT records")
except Exception as e:
    print("Cleanup error:", e)
PYEOF
"""

	auth_path = "/tmp/_bp_certbot_auth.sh"
	cleanup_path = "/tmp/_bp_certbot_cleanup.sh"

	for path, content in [(auth_path, auth_hook), (cleanup_path, cleanup_hook)]:
		result = subprocess.run(["sudo", "tee", path], input=content, capture_output=True, text=True)
		if result.returncode != 0:
			frappe.throw(f"Failed to write hook script: {result.stderr}")
		subprocess.run(["sudo", "chmod", "+x", path], check=True)

	output = _run_certbot_with_hook(base_domain, auth_path, cleanup_path)

	if "Successfully received certificate" in output or "Certificate not yet due for renewal" in output:
		# Upgrade all active sites to HTTPS now that cert exists
		try:
			from benchpress.nginx_manager import sync_all_sites
			sync_all_sites()
		except Exception:
			frappe.log_error(title="nginx sync after SSL failed", message=frappe.get_traceback())
		return {"message": f"Wildcard SSL certificate issued for *.{base_domain}. All sites upgraded to HTTPS."}

	frappe.log_error(title="certbot output", message=output)
	frappe.throw(f"Certificate issuance failed. Check Error Log for details.\n\n{output[-500:]}")
