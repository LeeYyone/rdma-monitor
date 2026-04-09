# RDMA Exporter

This exporter reads RDMA port metadata and counters from Linux sysfs and exposes them as Prometheus metrics on `/metrics`.

It also maintains a best-effort high-frequency in-memory sampler for short-window link troubleshooting.

## What It Collects

- RDMA port state
- Link up/down status
- Negotiated rate and width
- Raw counters from `counters/` and `hw_counters/`
- Optional `netdev` and `peer_link_id` labels from the shared topology file

## Run

```bash
python3 exporter.py \
  --host 0.0.0.0 \
  --port 9600 \
  --topology /opt/rdma-monitor/backend/config/topology.json \
  --node-id node1 \
  --node-name node1 \
  --high-frequency-interval-ms 1 \
  --high-frequency-history-ms 5000
```

## Suggested Systemd Unit

```ini
[Unit]
Description=RDMA Prometheus Exporter
After=network-online.target

[Service]
Type=simple
WorkingDirectory=/opt/rdma-monitor/collectors/rdma_exporter
ExecStart=/usr/bin/python3 /opt/rdma-monitor/collectors/rdma_exporter/exporter.py --port 9600 --topology /opt/rdma-monitor/backend/config/topology.json --node-id node1 --node-name node1
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
```

## Exposed Metrics

- `rdma_port_info`
- `rdma_port_state`
- `rdma_link_up`
- `rdma_port_rate_gbps`
- `rdma_port_width_lanes`
- `rdma_counter_value`

## High-Frequency Endpoints

- `GET /api/v1/high-frequency/ports`
- `GET /api/v1/high-frequency/links/<peer_link_id>?window_ms=2000&max_points=2002`

The link endpoint returns a short in-memory ring buffer sampled at the configured interval. It is intended for millisecond-level troubleshooting and should not be treated as durable history.

## Notes

- The exporter does not guess the physical topology. It uses the shared JSON topology file to attach `peer_link_id`.
- If a counter does not exist on a given NIC family, it is simply absent from the scrape.
