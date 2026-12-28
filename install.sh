#!/bin/bash
set -eu
cd "$(dirname "$0")"
python3 demo.py
if systemctl is-active --quiet tunnel-live.service; then
  echo 'Another live controller is running. Stop it before installing.'
  exit 1
fi
if ! systemctl is-active --quiet airquality.service; then
  python3 - <<'PY'
import socket
with socket.socket() as s:
    s.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
    try: s.bind(('127.0.0.1',8000))
    except OSError: raise SystemExit('VM port 8000 is occupied. Check sudo ss -ltnp | grep :8000')
PY
fi
sudo apt-get update
sudo apt-get install -y python3-venv
python3 -m venv .venv
.venv/bin/python -m pip install paho-mqtt==2.1.0
umask 077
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
  echo 'Stored readings only. Run bash install.sh again with the backend password for live data.'
fi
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
python3 - <<'PY'
import time,urllib.request,json,subprocess
for _ in range(15):
    try:
        data=json.load(urllib.request.urlopen('http://127.0.0.1:8000/api',timeout=2))
        if 'rows' in data and 'high' in data:
            print('Dashboard ready on VM port 8000. Live records returned:',len(data['rows']))
            break
    except (OSError,ValueError): pass
    time.sleep(1)
else:
    subprocess.run(['sudo','journalctl','-u','airquality','-n','20','--no-pager'])
    raise SystemExit('Dashboard did not start.')
PY
sudo journalctl -u airquality -n 6 --no-pager
