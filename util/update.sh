#!/bin/bash
set -eu
cd "$(dirname "$0")"
ROOT_DIR=$(cd .. && pwd)
cd "$ROOT_DIR"
# Define the files included in a controlled service update.
files=(server.py storage.py control.py constants/__init__.py constants/BackendConstants.py constants/DashboardConstants.js constants/FirmwareConstants.h constants/constants.json constants/constants.h index/index.html index/style.css index/script.js util/__init__.py util/settings.py util/checks.py util/demo.py util/generate_firmware.py util/healthcheck.py util/test_control.py util/test_storage.py util/test_traffic.py util/update.sh)
for f in "${files[@]}"; do
  [ -f "$f" ] || { echo "Missing update file: $f" >&2; exit 1; }
done
# Validate the candidate code before stopping the service.
python3 -m util.checks pre
# Select exactly one active service to update.
unit=
for name in AirQuality airquality; do
  if systemctl is-active --quiet "$name.service"; then
    [ -z "$unit" ] || { echo 'Two active services. Check both before updating.'; exit 1; }
    unit="$name.service"
  fi
done
[ -n "$unit" ] || { echo 'Start the existing AirQuality service first.'; exit 1; }
# Confirm the service points to this project directory.
dest=$(systemctl show "$unit" -p WorkingDirectory --value)
[ -n "$dest" ] && [ "$dest" != "$PWD" ] && [ -f "$dest/server.py" ] && [ -f "$dest/control.py" ] || { echo 'Check the service directory and extract into a separate folder.'; exit 1; }
backup=$(mktemp -d "$dest/backup-XXXXXXXX")
# Back up deployable files before replacing them.
echo "Service $unit in $dest. Previous files saved under $backup"
for f in "${files[@]}"; do
  if [ -f "$dest/$f" ]; then
    mkdir -p "$backup/$(dirname "$f")"
    cp -p "$dest/$f" "$backup/$f"
  fi
done
sudo -v
# Copy a SQLite database without exposing a partially written backup.
copy_db(){
  python3 - "$1" "$2" <<'PY'
import sqlite3, sys
source = sqlite3.connect(sys.argv[1])
source.backup(sqlite3.connect(sys.argv[2]))
PY
}
database="$dest/airquality_utc.db"
# Restore the backup and restart the service if an update fails.
restore(){
  sudo systemctl stop "$unit"
  if [ -f "$backup/ready" ]; then
    copy_db "$backup/airquality_utc.db" "$database" || exit 1
  fi
  for f in "${files[@]}"; do
    if [ -f "$backup/$f" ]; then cp -p "$backup/$f" "$dest/$f"; else rm -f "$dest/$f"; fi
  done
  sudo systemctl restart "$unit"
  echo 'Restored previous code.'
}
trap restore ERR
sudo systemctl stop "$unit"
if [ -f "$database" ]; then
  copy_db "$database" "$backup/airquality_utc.db"
  touch "$backup/ready"
  # Verify the existing UTC schema before starting the service.
  python3 -c 'import sqlite3, sys, storage; storage.initialize(sqlite3.connect(sys.argv[1]))' "$database"
fi
mkdir -p "$dest/constants" "$dest/index" "$dest/util"
cp --parents "${files[@]}" "$dest/"
sudo systemctl restart "$unit"
python3 -m util.healthcheck
trap - ERR
sudo journalctl -u "$unit" -n 6 --no-pager
