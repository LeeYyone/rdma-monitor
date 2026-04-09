# RDMA Monitor

RDMA cluster monitoring dashboard for a 4-node congestion-control lab.

## What Is Included

- `backend/`: FastAPI service that serves the UI and the monitoring API
- `collectors/rdma_exporter/`: Prometheus exporter for RDMA sysfs counters
- `deploy/prometheus/prometheus.yml`: sample Prometheus scrape config
- `docs/metrics-map.md`: metric definitions and topology mapping rules

## Features In This MVP

- Cluster overview page
- Node detail page for GPU, CPU, and RDMA ports
- Link page with high-frequency RX/TX chart
- Sample-data fallback when Prometheus is not configured
- Best-effort 1 ms RDMA link sampler for short-window troubleshooting

## Quick Start

### 1. Install backend dependencies

```bash
cd /home/dell/rdma-monitor/backend
python3 -m pip install --user -r requirements.txt
```

### 2. Start the dashboard

```bash
cd /home/dell/rdma-monitor/backend
python3 -m uvicorn app.main:app --host 0.0.0.0 --port 8008
```

Open `http://<management-node>:8008`.

If `PROMETHEUS_URL` is not set, the UI still works in sample mode so you can validate layout and interactions first.

## Run As A Service

If you want the dashboard to survive logout and reboot, use the provided `systemd` template.

### 1. Prepare the environment file

```bash
sudo mkdir -p /etc/rdma-monitor
sudo cp /home/dell/rdma-monitor/deploy/systemd/rdma-monitor.env.example /etc/rdma-monitor/rdma-monitor.env
sudo nano /etc/rdma-monitor/rdma-monitor.env
```

Important fields:

- `UVICORN_HOST=0.0.0.0` means listen on all server IPs
- `UVICORN_HOST=<your-server-ip>` means only listen on one specific IP
- `UVICORN_PORT=8008` is the web port
- `PROMETHEUS_URL` enables live mode
- `RDMA_MONITOR_TOPOLOGY_PATH` points to your actual topology file

### 2. Install the service

```bash
sudo cp /home/dell/rdma-monitor/deploy/systemd/rdma-monitor.service /etc/systemd/system/rdma-monitor.service
sudo systemctl daemon-reload
sudo systemctl enable rdma-monitor
```

### 3. Start, stop, restart

```bash
sudo systemctl start rdma-monitor
sudo systemctl stop rdma-monitor
sudo systemctl restart rdma-monitor
```

### 4. Check status and logs

```bash
sudo systemctl status rdma-monitor
sudo journalctl -u rdma-monitor -f
```

### 5. Change server IP or bind address later

Edit:

```bash
sudo nano /etc/rdma-monitor/rdma-monitor.env
```

Then restart:

```bash
sudo systemctl restart rdma-monitor
```

If you changed `UVICORN_HOST`, open the page with:

```text
http://<new-server-ip>:8008
```

## Enable Live Metrics

### 1. Fill in the topology file

Use `backend/config/topology.example.json` as the template and replace:

- node names
- management IPs
- GPU counts
- RDMA devices and Linux interface names
- `peer_link_id` mapping for each physical cable

Set:

```bash
export RDMA_MONITOR_TOPOLOGY_PATH=/path/to/topology.json
```

### 2. Deploy exporters on each node

- `node_exporter` on `:9100`
- `dcgm-exporter` on `:9400`
- `collectors/rdma_exporter/exporter.py` on `:9600`

Example:

```bash
python3 /opt/rdma-monitor/collectors/rdma_exporter/exporter.py \
  --port 9600 \
  --topology /opt/rdma-monitor/backend/config/topology.json \
  --node-id node1 \
  --node-name node1
```

### 3. Start Prometheus

Use `deploy/prometheus/prometheus.yml` as the starting point and update the node IPs if needed.

You can also render it directly from the topology file:

```bash
python3 /home/dell/rdma-monitor/deploy/scripts/render_prometheus_config.py \
  --topology /home/dell/rdma-monitor/backend/config/topology.example.json \
  --output /etc/prometheus/prometheus.yml
```

### 4. Point the backend to Prometheus

```bash
export PROMETHEUS_URL=http://<prometheus-host>:9090
python3 -m uvicorn app.main:app --host 0.0.0.0 --port 8008
```

## Cluster Rollout

For the full multi-node installation process, including:

- node-side monitoring installation
- GPU monitoring with Docker and `dcgm-exporter`
- management-node deployment
- common failure cases encountered during rollout

see `docs/cluster-rollout.md`.

## Main API Endpoints

- `GET /api/cluster/overview`
- `GET /api/nodes`
- `GET /api/nodes/{id}`
- `GET /api/links`
- `GET /api/links/{id}/timeseries?range=300&step=2`

## Validation Performed

- Python syntax compilation with `python3 -m compileall`
- FastAPI smoke tests for overview, node detail, and link timeseries endpoints
