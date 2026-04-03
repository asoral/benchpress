#!/bin/bash

echo "[*] Starting Redis..."
redis-server --daemonize yes

echo "[*] Starting SSH..."
mkdir -p /var/run/sshd
service ssh start || /usr/sbin/sshd

if [ -f "/etc/wireguard/wg0.conf" ]; then
    echo "[*] Starting WireGuard VPN..."
    wg-quick up wg0 || true
fi

echo "[*] Services ready."

# Start bench services if a site exists
BENCH_DIR="/home/frappe/frappe-bench"
if [ -f "$BENCH_DIR/Procfile" ] && [ -d "$BENCH_DIR/sites" ]; then
    SITE_COUNT=$(find "$BENCH_DIR/sites" -maxdepth 1 -mindepth 1 -type d ! -name assets | wc -l)
    if [ "$SITE_COUNT" -gt 0 ]; then
        echo "[*] Starting bench services..."
        su -s /bin/bash frappe -c "cd $BENCH_DIR && bench serve --port 8000 >> logs/web.log 2>&1" &
        su -s /bin/bash frappe -c "cd $BENCH_DIR && node apps/frappe/socketio.js >> logs/socketio.log 2>&1" &
        su -s /bin/bash frappe -c "cd $BENCH_DIR && bench worker >> logs/worker.log 2>&1" &
        su -s /bin/bash frappe -c "cd $BENCH_DIR && bench schedule >> logs/schedule.log 2>&1" &
    fi
fi

exec tail -f /dev/null
