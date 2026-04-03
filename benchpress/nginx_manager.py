# Copyright (c) 2026, Venkatesh and contributors
# For license information, please see license.txt

import os
import subprocess

import frappe

NGINX_SITES_DIR = "/etc/nginx/sites-available"
NGINX_ENABLED_DIR = "/etc/nginx/sites-enabled"
BENCHPRESS_CONF_DIR = "/etc/nginx/benchpress.d"


def _site_conf_name(site_name: str) -> str:
	"""Nginx config filename for a site."""
	return site_name.replace("/", "_")


def _container_ip(bench_name: str) -> str:
	"""Get the container IP for a bench instance."""
	return frappe.db.get_value("Bench Instance", bench_name, "container_ip") or ""


def generate_nginx_config(site_name: str, container_ip: str, ssl: bool = False) -> str:
	"""Generate nginx server block for a bench site."""
	if ssl:
		cert = f"/etc/letsencrypt/live/{site_name}/fullchain.pem"
		key = f"/etc/letsencrypt/live/{site_name}/privkey.pem"
		# Check for wildcard cert (base domain)
		base_domain = _get_base_domain_from_site(site_name)
		wildcard_cert = f"/etc/letsencrypt/live/{base_domain}/fullchain.pem"
		wildcard_key = f"/etc/letsencrypt/live/{base_domain}/privkey.pem"
		if os.path.exists(wildcard_cert):
			cert = wildcard_cert
			key = wildcard_key

		return f"""server {{
    listen 80;
    server_name {site_name};
    return 301 https://$host$request_uri;
}}

server {{
    listen 443 ssl;
    server_name {site_name};

    ssl_certificate {cert};
    ssl_certificate_key {key};
    include /etc/letsencrypt/options-ssl-nginx.conf;
    ssl_dhparam /etc/letsencrypt/ssl-dhparams.pem;

    location / {{
        proxy_pass http://{container_ip}:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_http_version 1.1;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection "upgrade";
        proxy_read_timeout 120;
    }}

    location /assets {{
        proxy_pass http://{container_ip}:8000;
        proxy_set_header Host $host;
        expires 1d;
        add_header Cache-Control "public";
    }}

    location /socket.io {{
        proxy_pass http://{container_ip}:9000;
        proxy_set_header Host $host;
        proxy_http_version 1.1;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection "upgrade";
    }}
}}
"""
	else:
		return f"""server {{
    listen 80;
    server_name {site_name};

    location / {{
        proxy_pass http://{container_ip}:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_http_version 1.1;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection "upgrade";
        proxy_read_timeout 120;
    }}

    location /socket.io {{
        proxy_pass http://{container_ip}:9000;
        proxy_set_header Host $host;
        proxy_http_version 1.1;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection "upgrade";
    }}
}}
"""


def _get_base_domain_from_site(site_name: str) -> str:
	"""Extract base domain — e.g. 'crm.cloud.dexciss.tech' → 'cloud.dexciss.tech'."""
	parts = site_name.split(".", 1)
	return parts[1] if len(parts) > 1 else site_name


def _wildcard_cert_exists(base_domain: str) -> bool:
	return os.path.exists(f"/etc/letsencrypt/live/{base_domain}/fullchain.pem")


def _site_cert_exists(site_name: str) -> bool:
	return os.path.exists(f"/etc/letsencrypt/live/{site_name}/fullchain.pem")


def setup_site_nginx(bench_site_name: str) -> None:
	"""Write nginx config for a Bench Site and reload nginx."""
	site = frappe.get_doc("Bench Site", bench_site_name)
	bench = frappe.get_doc("Bench Instance", site.bench)

	domain = site.full_domain or site.site_name
	container_ip = bench.container_ip
	if not container_ip:
		frappe.throw(f"Bench {bench.name} has no container IP yet.")

	base_domain = _get_base_domain_from_site(domain)
	ssl = _wildcard_cert_exists(base_domain) or _site_cert_exists(domain)

	config = generate_nginx_config(domain, container_ip, ssl=ssl)
	conf_name = _site_conf_name(domain)
	available_path = os.path.join(NGINX_SITES_DIR, conf_name)
	enabled_path = os.path.join(NGINX_ENABLED_DIR, conf_name)

	# Write config via sudo tee (frappe user may not own /etc/nginx)
	_write_file(available_path, config)

	# Enable site
	if not os.path.exists(enabled_path):
		subprocess.run(["sudo", "ln", "-sf", available_path, enabled_path], check=True)

	_reload_nginx()

	site.reload()
	site.save(ignore_permissions=True)
	frappe.db.commit()


def remove_site_nginx(domain: str) -> None:
	"""Remove nginx config for a site and reload."""
	conf_name = _site_conf_name(domain)
	enabled_path = os.path.join(NGINX_ENABLED_DIR, conf_name)
	available_path = os.path.join(NGINX_SITES_DIR, conf_name)

	for path in (enabled_path, available_path):
		try:
			subprocess.run(["sudo", "rm", "-f", path], check=True)
		except Exception:
			pass

	_reload_nginx()


def _write_file(path: str, content: str) -> None:
	"""Write a file using sudo tee (works even if the path is owned by root)."""
	result = subprocess.run(
		["sudo", "tee", path],
		input=content,
		capture_output=True,
		text=True,
	)
	if result.returncode != 0:
		raise Exception(f"Failed to write {path}: {result.stderr}")


def _reload_nginx() -> None:
	result = subprocess.run(["sudo", "nginx", "-t"], capture_output=True, text=True)
	if result.returncode != 0:
		raise Exception(f"nginx config test failed:\n{result.stderr}")
	subprocess.run(["sudo", "systemctl", "reload", "nginx"], check=True)


def sync_all_sites() -> None:
	"""Regenerate nginx configs for all active Bench Sites (e.g. after cert renewal)."""
	sites = frappe.get_all(
		"Bench Site",
		filters={"status": "Active"},
		fields=["name"],
	)
	for s in sites:
		try:
			setup_site_nginx(s.name)
		except Exception:
			frappe.log_error(
				title=f"nginx sync failed for site {s.name}",
				message=frappe.get_traceback(),
			)
