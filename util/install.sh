#!/bin/bash
set -eu
cd "$(dirname "$0")"
ROOT_DIR=$(cd .. && pwd)
cd "$ROOT_DIR"
# Run offline checks before changing the service installation.
python3 -m util.checks pre
# Refuse installation while the older live controller is active.
if systemctl is-active --quiet tunnel-live.service; then
  echo 'Another live controller is running. Stop it before installing.'
  exit 1
fi
# Ensure the HTTP port is available when no service is running.
if ! systemctl is-active --quiet airquality.service; then
  python3 - <<'PY'
import socket
from constants.BackendConstants import SERVER
port = SERVER["http_port"]
with socket.socket() as s:
    s.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
    try: s.bind(('127.0.0.1', port))
    except OSError: raise SystemExit(f'VM port {port} is occupied. Check sudo ss -ltnp | grep :{port}')
PY
fi
# Install the runtime and Python dependency.
sudo apt-get update
sudo apt-get install -y python3-venv
python3 -m venv .venv
.venv/bin/python -m pip install paho-mqtt==2.1.0
umask 077
# Create and verify the UTC schema before registering the service.
.venv/bin/python -m storage
python3 - <<'PY'
import getpass,os
p=getpass.getpass('Mosquitto backend password (Enter to keep existing or show stored readings only): ')
if p:
    with open('.mqtt.env.new','w') as f:
        os.fchmod(f.fileno(),0o600)
        f.write('MQTT_PASSWORD="'+p.replace('\\','\\\\').replace('"','\\"')+'"\n')
    os.replace('.mqtt.env.new','.mqtt.env')
elif not os.path.isfile('.mqtt.env'):
    open('.mqtt.env','x').close()
PY
# Add the broker ACL only when its configured path is known.
if [ -s .mqtt.env ]; then
  acl=/etc/mosquitto/acl
  if ! sudo test -f "$acl" || ! sudo grep -Eq '^[[:space:]]*acl_file[[:space:]]+/etc/mosquitto/acl[[:space:]]*$' /etc/mosquitto/mosquitto.conf /etc/mosquitto/conf.d/*.conf; then
    echo 'Broker ACL path differs. Check live.acl against your broker permissions. No broker changes made.'
  elif ! sudo grep -Fxq '# TunnelAirQuality v1' "$acl"; then
    backup="$acl.before-airquality-$(date +%s)"
    sudo cp -p "$acl" "$backup"
    echo "ACL backup at $backup"
    if ! sudo tee -a "$acl" <live.acl >/dev/null || ! sudo systemctl reload mosquitto; then
      sudo cp -p "$backup" "$acl"
      sudo systemctl reload mosquitto || true
      echo 'Restored ACL. Check Mosquitto before using live mode.'
    fi
  fi
else
  echo 'Stored readings only. Run bash util/install.sh again with the backend password for live data.'
fi
# Install and restart the systemd service, then verify its health.
if sudo test -f /etc/systemd/system/airquality.service; then
  sudo cp -p /etc/systemd/system/airquality.service "/etc/systemd/system/airquality.service.before-install-$(date +%s)"
fi
sudo tee /etc/systemd/system/airquality.service >/dev/null <<UNIT
[Unit]
Description=Preventive ventilation
After=network.target mosquitto.service
[Service]
User=$(id -un)
WorkingDirectory=$PWD
EnvironmentFile=$PWD/.mqtt.env
ExecStart=$PWD/.venv/bin/python -u $PWD/server.py
Restart=on-failure
RestartSec=5
NoNewPrivileges=true
UMask=0077
[Install]
WantedBy=multi-user.target
UNIT
sudo systemctl daemon-reload
sudo systemctl enable airquality
sudo systemctl restart airquality
if ! python3 -m util.checks post; then
  sudo journalctl -u airquality -n 20 --no-pager
  exit 1
fi
sudo journalctl -u airquality -n 6 --no-pager
