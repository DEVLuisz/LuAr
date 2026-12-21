#!/usr/bin/env bash
# Remove o LuAr do Ubuntu Server: serviço "luar", /opt/luar (código, .env, unidade) e, se pedir, os logs.
#   sudo bash desinstalar.sh            mantém /var/log/luar
#   sudo bash desinstalar.sh --logs     apaga também os logs
# O cadastro da máquina e o histórico no banco NÃO são apagados.
set -euo pipefail
if [ "$(id -u)" -ne 0 ]; then echo "Rode como root: sudo bash $0"; exit 1; fi
systemctl disable --now luar 2>/dev/null || true
rm -f /etc/systemd/system/luar.service
systemctl daemon-reload
rm -rf /opt/luar
if [ "${1:-}" = "--logs" ]; then rm -rf /var/log/luar; fi
echo "LuAr removido."
