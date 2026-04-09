from __future__ import annotations

import math
import time


def _wave(seed: int, minimum: float, maximum: float, period: float = 60.0) -> float:
    span = maximum - minimum
    phase = (time.time() / period) + seed * 0.37
    return minimum + (math.sin(phase) + 1.0) * 0.5 * span


def _gpu_list(node_index: int, gpu_count: int) -> list[dict[str, float | int | str]]:
    gpus = []
    for gpu_index in range(gpu_count):
        utilization = round(_wave(node_index * 10 + gpu_index, 18.0, 93.0, 35.0), 1)
        memory_total = 81920
        memory_used = round(_wave(node_index * 11 + gpu_index, 6000.0, 76000.0, 48.0), 1)
        gpus.append(
            {
                "id": str(gpu_index),
                "name": f"GPU {gpu_index}",
                "utilization_percent": utilization,
                "memory_total_mib": memory_total,
                "memory_used_mib": memory_used,
                "temperature_c": round(_wave(node_index * 12 + gpu_index, 42.0, 79.0, 40.0), 1),
                "power_w": round(_wave(node_index * 13 + gpu_index, 110.0, 295.0, 44.0), 1),
                "xid_errors": 0,
            }
        )
    return gpus


def _port_status(node_index: int, port_index: int) -> dict[str, float | int | str]:
    rx = round(_wave(node_index * 21 + port_index, 18000.0, 98000.0, 18.0), 1)
    tx = round(_wave(node_index * 22 + port_index, 16000.0, 97000.0, 20.0), 1)
    return {
        "status": "up",
        "state": "ACTIVE",
        "rate_gbps": 200.0,
        "width_lanes": 4,
        "rx_mbps": rx,
        "tx_mbps": tx,
        "errors": {
            "symbol_error": 0,
            "link_downed": 0,
            "port_xmit_wait": int(_wave(node_index * 23 + port_index, 0.0, 120.0, 55.0)),
        },
    }


def generate_cluster(topology: dict) -> dict[str, object]:
    cluster_name = topology.get("cluster_name", "rdma-lab")
    refresh_seconds = topology.get("refresh_seconds", 2)
    nodes_payload = []
    link_metrics: dict[str, dict[str, float | int | str]] = {}
    port_lookup: dict[tuple[str, str], dict[str, object]] = {}

    for node_index, node in enumerate(topology.get("nodes", [])):
        gpus = _gpu_list(node_index, max(1, len(node.get("gpus", [])) or 2))
        rdma_ports = []
        for port_index, port in enumerate(node.get("rdma_ports", [])):
            status = _port_status(node_index, port_index)
            rdma_ports.append(
                {
                    "id": port.get("id"),
                    "device": port.get("device"),
                    "port": port.get("port"),
                    "netdev": port.get("netdev"),
                    "peer_link_id": port.get("peer_link_id"),
                    **status,
                }
            )
            port_lookup[(node.get("id"), port.get("id"))] = rdma_ports[-1]

        gpu_memory_used = round(sum(float(gpu["memory_used_mib"]) for gpu in gpus), 1)
        gpu_util_avg = round(sum(float(gpu["utilization_percent"]) for gpu in gpus) / len(gpus), 1)
        gpu_temp_avg = round(sum(float(gpu["temperature_c"]) for gpu in gpus) / len(gpus), 1)
        total_rx = round(sum(float(port["rx_mbps"]) for port in rdma_ports), 1)
        total_tx = round(sum(float(port["tx_mbps"]) for port in rdma_ports), 1)
        up_ports = sum(1 for port in rdma_ports if port["status"] == "up")
        cpu_usage = round(_wave(node_index, 18.0, 89.0, 22.0), 1)
        memory_usage = round(_wave(node_index + 5, 25.0, 92.0, 27.0), 1)
        alerts = []
        if gpu_temp_avg > 76:
            alerts.append(f"{node.get('name')} GPU temperature is high")
        if cpu_usage > 85:
            alerts.append(f"{node.get('name')} CPU usage is high")

        nodes_payload.append(
            {
                "id": node.get("id"),
                "name": node.get("name"),
                "host": node.get("host"),
                "status": "healthy" if up_ports == len(rdma_ports) else "degraded",
                "cpu_summary": {
                    "usage_percent": cpu_usage,
                    "load1": round(_wave(node_index + 9, 0.4, 18.0, 24.0), 2),
                    "memory_usage_percent": memory_usage,
                },
                "gpu_summary": {
                    "utilization_percent": gpu_util_avg,
                    "memory_used_mib": gpu_memory_used,
                    "temperature_c": gpu_temp_avg,
                },
                "rdma_summary": {
                    "up_ports": up_ports,
                    "total_ports": len(rdma_ports),
                    "total_rx_mbps": total_rx,
                    "total_tx_mbps": total_tx,
                },
                "gpus": gpus,
                "rdma_ports": rdma_ports,
                "alerts": alerts,
            }
        )

    links_payload = []
    for link_index, link in enumerate(topology.get("links", [])):
        a = port_lookup.get((link.get("a", {}).get("node_id"), link.get("a", {}).get("port_id")), {})
        b = port_lookup.get((link.get("b", {}).get("node_id"), link.get("b", {}).get("port_id")), {})
        rx = round(max(float(a.get("rx_mbps", 0.0)), float(b.get("rx_mbps", 0.0))), 1)
        tx = round(max(float(a.get("tx_mbps", 0.0)), float(b.get("tx_mbps", 0.0))), 1)
        link_metrics[link["id"]] = {
            "status": "up" if a.get("status") == "up" and b.get("status") == "up" else "down",
            "rate_gbps": max(float(a.get("rate_gbps", 0.0)), float(b.get("rate_gbps", 0.0))),
            "width_lanes": max(int(a.get("width_lanes", 0)), int(b.get("width_lanes", 0))),
            "rx_mbps": rx,
            "tx_mbps": tx,
            "errors": {
                "symbol_error": int(a.get("errors", {}).get("symbol_error", 0)) + int(b.get("errors", {}).get("symbol_error", 0)),
                "link_downed": int(a.get("errors", {}).get("link_downed", 0)) + int(b.get("errors", {}).get("link_downed", 0)),
                "port_xmit_wait": int(a.get("errors", {}).get("port_xmit_wait", 0)) + int(b.get("errors", {}).get("port_xmit_wait", 0)),
            },
        }
        links_payload.append(
            {
                "id": link.get("id"),
                "name": link.get("name"),
                "a": link.get("a"),
                "b": link.get("b"),
                **link_metrics[link["id"]],
            }
        )

    return {
        "cluster_name": cluster_name,
        "refresh_seconds": refresh_seconds,
        "source": "sample",
        "generated_at": int(time.time()),
        "nodes": nodes_payload,
        "links": links_payload,
        "link_metrics": link_metrics,
    }


def generate_link_timeseries(link_id: str, lookback_seconds: int, step_seconds: int) -> dict[str, object]:
    step_seconds = max(1, step_seconds)
    end = int(time.time())
    start = end - lookback_seconds
    points = []
    seed = sum(ord(ch) for ch in link_id)
    current = start
    while current <= end:
        phase = current / 12.0 + seed * 0.03
        rx = 30000 + (math.sin(phase) + 1.0) * 28000
        tx = 26000 + (math.cos(phase * 0.9) + 1.0) * 25000
        points.append({"ts": current, "rx_mbps": round(rx, 1), "tx_mbps": round(tx, 1)})
        current += step_seconds
    return {"link_id": link_id, "source": "sample", "points": points}
