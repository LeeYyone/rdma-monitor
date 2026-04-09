#!/usr/bin/env bash
set -euo pipefail

if [[ "${EUID}" -ne 0 ]]; then
  echo "Run this script as root." >&2
  exit 1
fi

DCGM_IMAGE="${DCGM_IMAGE:-nvcr.io/nvidia/k8s/dcgm-exporter:3.3.9-3.6.1-ubuntu22.04}"

echo "[1/6] Checking NVIDIA driver"
nvidia-smi >/dev/null

echo "[2/6] Installing Docker"
apt update
apt install -y docker.io iptables ca-certificates curl gnupg
systemctl enable --now docker

echo "[3/6] Installing NVIDIA container toolkit repository"
mkdir -p /usr/share/keyrings
curl -fsSL https://nvidia.github.io/libnvidia-container/gpgkey | \
  gpg --dearmor -o /usr/share/keyrings/nvidia-container-toolkit-keyring.gpg
curl -s -L https://nvidia.github.io/libnvidia-container/stable/deb/nvidia-container-toolkit.list | \
  sed 's#deb https://#deb [signed-by=/usr/share/keyrings/nvidia-container-toolkit-keyring.gpg] https://#g' > /etc/apt/sources.list.d/nvidia-container-toolkit.list

echo "[4/6] Installing NVIDIA container toolkit"
apt update
apt install -y nvidia-container-toolkit

echo "[5/6] Configuring Docker to expose GPUs"
nvidia-ctk runtime configure --runtime=docker
systemctl restart docker

echo "[6/6] Starting dcgm-exporter"
docker rm -f dcgm-exporter >/dev/null 2>&1 || true
docker run -d \
  --name dcgm-exporter \
  --restart unless-stopped \
  --gpus all \
  --cap-add SYS_ADMIN \
  -p 9400:9400 \
  "${DCGM_IMAGE}"

echo
echo "dcgm-exporter is ready."
echo "Verify:"
echo "  docker ps"
echo "  curl http://127.0.0.1:9400/metrics | grep DCGM_FI_DEV_GPU_UTIL"
