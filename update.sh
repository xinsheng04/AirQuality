#!/bin/bash
set -eu
cd "$(dirname "$0")"
python3 demo.py
unit=
for name in AirQuality airquality; do
  if systemctl is-active --quiet "$name.service"; then
    [ -z "$unit" ] || { echo 'Two active services. Check both before updating.'; exit 1; }
    unit="$name.service"
  fi
done
[ -n "$unit" ] || { echo 'Start the existing AirQuality service first.'; exit 1; }
dest=$(systemctl show "$unit" -p WorkingDirectory --value)
[ -n "$dest" ] && [ "$dest" != "$PWD" ] && [ -f "$dest/server.py" ] && [ -f "$dest/control.py" ] || { echo 'Check the service directory and extract into a separate folder.'; exit 1; }
backup=$(mktemp -d "$dest/backup-XXXXXXXX")
echo "Service $unit in $dest. Previous files saved under $backup"
files=(server.py control.py index/index.html index/style.css index/script.js demo.py)
mkdir -p "$backup/index" "$dest/index"
for f in "${files[@]}"; do
  if [ -f "$dest/$f" ]; then cp -p "$dest/$f" "$backup/$f"; fi
done
sudo -v
restore(){
  for f in "${files[@]}"; do
    if [ -f "$backup/$f" ]; then cp -p "$backup/$f" "$dest/$f"; else rm -f "$dest/$f"; fi
  done
  sudo systemctl restart "$unit"
  echo 'Restored previous code.'
}
trap restore ERR
cp --parents "${files[@]}" "$dest/"
sudo systemctl restart "$unit"
python3 - <<'PY'
import time,json,urllib.request
for _ in range(15):
    try:
        data=json.load(urllib.request.urlopen('http://127.0.0.1:8000/api',timeout=2))
        if data.get('protocol')==3:
            print('AirQuality update verified on port 8000.')
            break
    except (OSError,ValueError,KeyError): pass
    time.sleep(1)
else: raise SystemExit('Could not verify the new dashboard.')
PY
trap - ERR
sudo journalctl -u "$unit" -n 6 --no-pager
