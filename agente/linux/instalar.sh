#!/usr/bin/env bash
# LuAr para Ubuntu Server: instala ou atualiza o agente como serviço systemd "luar".
#
#   sudo bash instalar.sh                 instala/atualiza (pergunta o que faltar)
#   sudo bash instalar.sh --unidade 6     já informa a unidade
#   sudo bash instalar.sh --sem-internet  não mede velocidade de internet (só hardware)
#
# Reexecutar = atualizar: mantém .env e unidade.json, troca o código e reinicia o serviço.
# Não precisa de internet: as bibliotecas Python vão dentro do pacote (pasta lib/).
set -euo pipefail

ORIGEM="$(cd "$(dirname "$0")" && pwd)"
DESTINO="/opt/luar"
SERVICO="/etc/systemd/system/luar.service"
UNIDADE=""
MEDIR_INTERNET=""

while [ $# -gt 0 ]; do
  case "$1" in
    --unidade) UNIDADE="${2:-}"; shift 2 ;;
    --sem-internet) MEDIR_INTERNET="0"; shift ;;
    *) echo "Opção desconhecida: $1"; exit 1 ;;
  esac
done

if [ "$(id -u)" -ne 0 ]; then
  echo "Rode como root: sudo bash $0"; exit 1
fi
if [ "$(uname -m)" != "x86_64" ]; then
  echo "Este pacote é para servidores x86_64 (este é $(uname -m))."; exit 1
fi
if ! command -v python3 >/dev/null 2>&1; then
  echo "python3 não encontrado (sudo apt install python3)."; exit 1
fi
if ! python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 8) else 1)'; then
  echo "Precisa de Python 3.8 ou mais novo (Ubuntu 20.04+). Versão atual: $(python3 -V)"; exit 1
fi

echo "== LuAr $(cat "$ORIGEM/VERSAO" 2>/dev/null || echo '?') para Linux =="

# 1) para o serviço, se já existir (atualização)
if systemctl list-unit-files luar.service >/dev/null 2>&1 && systemctl is-active --quiet luar; then
  echo "Parando o serviço atual..."
  systemctl stop luar
fi

# 2) copia código e bibliotecas
mkdir -p "$DESTINO" /var/log/luar
rm -rf "$DESTINO/app.novo" "$DESTINO/lib.novo"
cp -r "$ORIGEM/app" "$DESTINO/app.novo"
cp -r "$ORIGEM/lib" "$DESTINO/lib.novo"
rm -rf "$DESTINO/app" "$DESTINO/lib"
mv "$DESTINO/app.novo" "$DESTINO/app"
mv "$DESTINO/lib.novo" "$DESTINO/lib"
chmod 755 "$DESTINO" "$DESTINO/app"
chmod 750 /var/log/luar
PY="python3 $DESTINO/app/luar_linux.py"

# 3) .env (conexão com o banco): só pergunta na primeira instalação
ENV="$DESTINO/.env"
if [ ! -f "$ENV" ]; then
  echo
  echo "Conexão com o banco do LuAr (Enter = valor entre colchetes):"
  read -r -p "  Servidor [localhost]: " H; H="${H:-localhost}"
  read -r -p "  Porta [5687]: " P; P="${P:-5687}"
  read -r -p "  Banco [tcc]: " N; N="${N:-tcc}"
  read -r -p "  Usuário [postgres]: " U; U="${U:-postgres}"
  read -r -s -p "  Senha: " S; echo
  if [ -z "$MEDIR_INTERNET" ]; then
    read -r -p "  Medir a velocidade da internet neste servidor? (baixa até ~60 MB a cada 30 min) [S/n]: " R
    case "${R:-S}" in n|N|nao|não) MEDIR_INTERNET="0" ;; *) MEDIR_INTERNET="1" ;; esac
  fi
  umask 077
  cat > "$ENV" <<EOF
DB_HOST=$H
DB_PORT=$P
DB_NAME=$N
DB_USER=$U
DB_PASS=$S
LUAR_MEDIR_INTERNET=$MEDIR_INTERNET
AGENT_INTERVAL_SEC=1800
HARDWARE_INTERVAL_SEC=5
NETWORK_JITTER_SEC=300
AGENT_LOG_DIR=/var/log/luar
EOF
  umask 022
elif [ -n "$MEDIR_INTERNET" ]; then
  sed -i '/^LUAR_MEDIR_INTERNET=/d' "$ENV"
  echo "LUAR_MEDIR_INTERNET=$MEDIR_INTERNET" >> "$ENV"
fi
chmod 600 "$ENV"

# 4) unidade
if [ -n "$UNIDADE" ]; then
  $PY --unidade "$UNIDADE"
elif [ ! -f "$DESTINO/unidade.json" ]; then
  echo
  echo "Unidades:"
  $PY --listar-unidades
  read -r -p "Número da unidade deste servidor: " UNIDADE
  $PY --unidade "$UNIDADE"
fi

# 5) teste: conecta no banco e cadastra o servidor
echo
echo "Testando a conexão com o banco..."
if ! $PY --testar-banco; then
  echo
  echo "A instalação foi feita, mas o teste falhou. Corrija e rode de novo: sudo bash $0"
  echo "(.env em $ENV; log em /var/log/luar/agent.log)"
fi

# 6) serviço systemd (prioridade baixa: não disputa CPU/disco com o banco de dados)
cat > "$SERVICO" <<EOF
[Unit]
Description=LuAr - agente de monitoramento de hardware e rede
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
WorkingDirectory=$DESTINO
ExecStart=/usr/bin/env python3 $DESTINO/app/luar_linux.py --run
Restart=always
RestartSec=60
Nice=10
IOSchedulingClass=idle
Environment=PYTHONUNBUFFERED=1

[Install]
WantedBy=multi-user.target
EOF
systemctl daemon-reload
systemctl enable --now luar >/dev/null
sleep 3
echo
if systemctl is-active --quiet luar; then
  echo "OK: serviço 'luar' rodando e configurado para iniciar com o servidor."
else
  echo "ATENÇÃO: o serviço não ficou ativo. Veja: journalctl -u luar -n 50"
fi
echo "Log: tail -f /var/log/luar/agent.log   |   Status: systemctl status luar"
