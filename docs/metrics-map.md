# RDMA Monitor Metrics Map

## Scope

This document defines the first-stage metrics and the static mapping data that the dashboard expects for a 4-node RDMA cluster.

## Data Sources

### GPU

Source: `dcgm-exporter`

Primary metrics:

- `DCGM_FI_DEV_GPU_UTIL`: GPU utilization percentage
- `DCGM_FI_DEV_FB_USED`: used framebuffer memory in MiB
- `DCGM_FI_DEV_FB_FREE`: free framebuffer memory in MiB
- `DCGM_FI_DEV_GPU_TEMP`: GPU temperature in Celsius
- `DCGM_FI_DEV_POWER_USAGE`: power draw in watts
- `DCGM_FI_DEV_XID_ERRORS`: GPU error counter

### CPU / Host

Source: `node_exporter`

Primary metrics:

- `up`: target availability
- `node_load1`: 1-minute load average
- `node_memory_MemTotal_bytes`: total memory
- `node_memory_MemAvailable_bytes`: available memory
- `node_cpu_seconds_total{mode="idle"}`: CPU idle time for utilization calculation

Derived fields:

- `cpu_usage_percent = 100 - avg(irate(node_cpu_seconds_total{mode="idle"}[2m])) * 100`
- `memory_usage_percent = (1 - node_memory_MemAvailable_bytes / node_memory_MemTotal_bytes) * 100`

### RDMA / Link

Source: custom `rdma_exporter`

Primary metrics:

- `rdma_port_state`: numeric state of the port
- `rdma_link_up`: `1` when the port is active, `0` otherwise
- `rdma_port_rate_gbps`: negotiated port rate
- `rdma_port_width_lanes`: negotiated width
- `rdma_counter_value{counter="port_rcv_data"}`: receive data counter
- `rdma_counter_value{counter="port_xmit_data"}`: transmit data counter
- `rdma_counter_value{counter="port_rcv_packets"}`: receive packets
- `rdma_counter_value{counter="port_xmit_packets"}`: transmit packets
- `rdma_counter_value{counter="symbol_error"}`: symbol error counter
- `rdma_counter_value{counter="link_downed"}`: link down counter
- `rdma_counter_value{counter="port_xmit_wait"}`: transmit wait counter

Derived fields:

- `rx_mbps = rate(rdma_counter_value{counter="port_rcv_data"}[1m]) * 4 * 8 / 1e6`
- `tx_mbps = rate(rdma_counter_value{counter="port_xmit_data"}[1m]) * 4 * 8 / 1e6`

Notes:

- On InfiniBand, `port_rcv_data` and `port_xmit_data` are typically counted in 32-bit words, so the dashboard converts them to bytes with `* 4`.
- Hardware counter names vary across NIC families. The exporter exposes whatever the kernel exports and normalizes labels, not every counter name.

## Static Mapping Model

The dashboard uses a topology file to resolve machine names and link relationships. Each node should declare:

- `id`: stable dashboard ID, for example `node1`
- `name`: display name, for example `rdma-node-1`
- `host`: management IP or DNS name
- `prometheus_matchers`: label matchers for `node`, `gpu`, and `rdma` queries
- `gpus`: optional display metadata
- `rdma_ports`: RDMA devices and Linux netdev mappings

Each RDMA port should declare:

- `id`: stable ID, for example `mlx5_0:1`
- `device`: RDMA device, for example `mlx5_0`
- `port`: port index
- `netdev`: Linux network interface name
- `peer_link_id`: link ID to join both ends of the cable

Each link should declare:

- `id`: stable link ID, for example `link-node1-node2-p1`
- `name`: display label
- `a.node_id` and `a.port_id`
- `b.node_id` and `b.port_id`

## Label Conventions

The custom RDMA exporter emits these labels for every metric:

- `node`
- `device`
- `port`
- `netdev`
- `peer_link_id`
- `state`

This allows the backend to aggregate metrics by node or by physical link without guessing interface names.

## API Fields Expected By The Frontend

### Node Card

- `status`
- `gpu_summary.utilization_percent`
- `gpu_summary.memory_used_mib`
- `gpu_summary.temperature_c`
- `cpu_summary.usage_percent`
- `cpu_summary.load1`
- `rdma_summary.up_ports`
- `rdma_summary.total_ports`
- `rdma_summary.total_rx_mbps`
- `rdma_summary.total_tx_mbps`

### Node Detail

- `gpus[]`
- `rdma_ports[]`
- `alerts[]`

### Link View

- `status`
- `rate_gbps`
- `width_lanes`
- `rx_mbps`
- `tx_mbps`
- `errors.symbol_error`
- `errors.link_downed`
- `errors.port_xmit_wait`

## Deployment Checklist

- Confirm every node exposes `dcgm-exporter`
- Confirm every node exposes `node_exporter`
- Confirm every node exposes `rdma_exporter`
- Fill in `backend/config/topology.example.json` with real node and port IDs
- Point the backend to Prometheus with `PROMETHEUS_URL`
