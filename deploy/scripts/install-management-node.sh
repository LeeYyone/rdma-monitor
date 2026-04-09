#!/usr/bin/env bash
set -euo pipefail

if [[ "${EUID}" -ne 0 ]]; then
  echo "Run this script as root." >&2
  exit 1
fi

APP_USER="${APP_USER:-dell}"
REPO_ROOT="${REPO_ROOT:-/home/${APP_USER}/rdma-monitor}"
TOPOLOGY_PATH="${TOPOLOGY_PATH:-${REPO_ROOT}/backend/config/topology.example.json}"
PROMETHEUS_CONFIG_PATH="${PROMETHEUS_CONFIG_PATH:-/etc/prometheus/prometheus.yml}"

echo "[1/6] Installing Prometheus"
apt update
apt install -y prometheus python3 python3-pip

echo "[2/6] Installing backend Python dependencies"
su - "${APP_USER}" -c "cd '${REPO_ROOT}/backend' && python3 -m pip install --user -r requirements.txt"

echo "[3/6] Rendering Prometheus config from topology"
python3 "${REPO_ROOT}/deploy/scripts/render_prometheus_config.py" --topology "${TOPOLOGY_PATH}" --output "${PROMETHEUS_CONFIG_PATH}"

echo "[4/6] Preparing dashboard environment file"
mkdir -p /etc/rdma-monitor
cp "${REPO_ROOT}/deploy/systemd/rdma-monitor.env.example" /etc/rdma-monitor/rdma-monitor.env
sed -i "s|^PROMETHEUS_URL=.*|PROMETHEUS_URL=http://127.0.0.1:9090|" /etc/rdma-monitor/rdma-monitor.env
sed -i "s|^RDMA_MONITOR_TOPOLOGY_PATH=.*|RDMA_MONITOR_TOPOLOGY_PATH=${TOPOLOGY_PATH}|" /etc/rdma-monitor/rdma-monitor.env

echo "[5/6] Installing rdma-monitor systemd service"
cp "${REPO_ROOT}/deploy/systemd/rdma-monitor.service" /etc/systemd/system/rdma-monitor.service

echo "[6/6] Starting services"
systemctl daemon-reload
systemctl enable --now prometheus
systemctl restart prometheus
systemctl enable --now rdma-monitor

echo
echo "Management node is ready."
echo "Verify:"
echo "  systemctl status prometheus --no-pager"
echo "  systemctl status rdma-monitor --no-pager"
echo "  curl http://127.0.0.1:9090/api/v1/targets"
