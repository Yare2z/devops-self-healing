#!/bin/bash
# Однократная установка службы на учебной Ubuntu.
set -euo pipefail
cd "$(dirname "$0")"
test "$(id -u)" -eq 0 || { echo 'Run sudo bash install.sh'; exit 1; }
id jenkins
getent group docker >/dev/null
python3 -c 'import sys; assert sys.version_info >= (3, 10)'
install -d -m 755 /opt/heal07
install -d -o jenkins -g jenkins -m 755 /var/lib/heal07 /var/lib/heal07/control
install -m 644 monitor.py /opt/heal07/monitor.py
install -m 644 heal07.service /etc/systemd/system/heal07.service
systemctl daemon-reload
systemctl enable heal07.service
systemctl restart heal07.service
systemctl is-active heal07.service
