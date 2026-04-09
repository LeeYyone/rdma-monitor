#!/usr/bin/env bash
set -euo pipefail

if [[ "${EUID}" -ne 0 ]]; then
  echo "Run this script as root." >&2
  exit 1
fi

NODE_ID="${NODE_ID:-${1:-}}"
NODE_NAME="${NODE_NAME:-${2:-${NODE_ID}}}"
APP_USER="${APP_USER:-dell}"
REPO_ROOT="${REPO_ROOT:-/home/${APP_USER}/rdma-monitor}"
TOPOLOGY_PATH="${TOPOLOGY_PATH:-${REPO_ROOT}/backend/config/topology.example.json}"
EXPORTER_PORT="${EXPORTER_PORT:-9600}"

if [[ -z "${NODE_ID}" ]]; then
  echo "Usage: NODE_ID=node2 [NODE_NAME=node2] $0" >&2
  exit 1
fi

echo "[1/4] Installing node monitoring dependencies"
apt update
apt install -y python3 python3-prometheus-client curl ca-certificates iptables prometheus-node-exporter

echo "[2/4] Enabling node_exporter"
systemctl enable --now prometheus-node-exporter

echo "[3/4] Installing rdma-exporter systemd service"
cat >/etc/systemd/system/rdma-exporter.service <<EOF
[Unit]
Description=RDMA Exporter
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=${APP_USER}
WorkingDirectory=${REPO_ROOT}/collectors/rdma_exporter
ExecStart=/usr/bin/python3 ${REPO_ROOT}/collectors/rdma_exporter/exporter.py --host 0.0.0.0 --port ${EXPORTER_PORT} --topology ${TOPOLOGY_PATH} --node-id ${NODE_ID} --node-name ${NODE_NAME} --high-frequency-interval-ms 1 --high-frequency-history-ms 5000
Restart=always
RestartSec=1

[Install]
WantedBy=multi-user.target
EOF

echo "[4/4] Starting rdma-exporter"
systemctl daemon-reload
systemctl enable --now rdma-exporter

echo
echo "rdma-exporter is ready."
echo "Verify:"
echo "  systemctl status rdma-exporter --no-pager"
echo "  curl http://127.0.0.1:${EXPORTER_PORT}/metrics | head"
echo "  curl http://127.0.0.1:${EXPORTER_PORT}/api/v1/high-frequency/ports"
