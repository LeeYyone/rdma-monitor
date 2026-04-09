from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlencode
from urllib.request import urlopen

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .sample_data import generate_cluster, generate_link_timeseries


PROJECT_ROOT = Path(__file__).resolve().parents[2]
STATIC_DIR = PROJECT_ROOT / "backend" / "app" / "static"
DEFAULT_TOPOLOGY_PATH = PROJECT_ROOT / "backend" / "config" / "topology.example.json"


def clamp(value: float, minimum: float = 0.0, maximum: float = 100.0) -> float:
    return max(minimum, min(maximum, value))


def load_topology() -> dict[str, Any]:
    topology_path = Path(os.getenv("RDMA_MONITOR_TOPOLOGY_PATH", str(DEFAULT_TOPOLOGY_PATH)))
    try:
        return json.loads(topology_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return json.loads(DEFAULT_TOPOLOGY_PATH.read_text(encoding="utf-8"))


def build_selector(labels: dict[str, Any] | None, extra: dict[str, Any] | None = None) -> str:
    merged: dict[str, Any] = {}
    for source in (labels or {}, extra or {}):
        merged.update({str(key): str(value) for key, value in source.items() if value not in (None, "")})
    if not merged:
        return ""
    parts = [f'{key}="{value}"' for key, value in sorted(merged.items())]
    return "{" + ",".join(parts) + "}"


def first_value(result: list[dict[str, Any]], default: float = 0.0) -> float:
    if not result:
        return default
    item = result[0]
    if "value" in item and len(item["value"]) >= 2:
        return float(item["value"][1])
    return default


class PrometheusAPI:
    def __init__(self, base_url: str) -> None:
        self.base_url = base_url.rstrip("/")

    def _get(self, path: str, params: dict[str, Any]) -> dict[str, Any]:
        query = urlencode(params)
        url = f"{self.base_url}{path}?{query}"
        with urlopen(url, timeout=3.0) as response:  # noqa: S310 - controlled config URL
            payload = json.loads(response.read().decode("utf-8"))
        if payload.get("status") != "success":
            raise RuntimeError(f"Prometheus query failed: {payload}")
        return payload["data"]

    def query(self, expr: str) -> list[dict[str, Any]]:
        return self._get("/api/v1/query", {"query": expr}).get("result", [])

    def query_range(self, expr: str, start: int, end: int, step: int) -> list[dict[str, Any]]:
        return self._get(
            "/api/v1/query_range",
            {"query": expr, "start": start, "end": end, "step": step},
        ).get("result", [])


class DashboardService:
    def __init__(self, topology: dict[str, Any], prometheus_url: str | None) -> None:
        self.topology = topology
        self.prom = PrometheusAPI(prometheus_url) if prometheus_url else None
        self.exporter_port = int(os.getenv("RDMA_EXPORTER_PORT", "9600"))
        self.high_frequency_window_ms = int(os.getenv("RDMA_MONITOR_HF_WINDOW_MS", "2000"))
        self.high_frequency_resolution_ms = int(os.getenv("RDMA_MONITOR_HF_RESOLUTION_MS", "1"))
        self.high_frequency_refresh_ms = int(os.getenv("RDMA_MONITOR_HF_REFRESH_MS", "250"))

    def _sample_cluster(self) -> dict[str, Any]:
        return generate_cluster(self.topology)

    def _node_by_id(self, node_id: str) -> dict[str, Any] | None:
        for node in self.topology.get("nodes", []):
            if node.get("id") == node_id:
                return node
        return None

    def _link_by_id(self, link_id: str) -> dict[str, Any] | None:
        for link in self.topology.get("links", []):
            if link.get("id") == link_id:
                return link
        return None

    def _gpu_metrics(self, node: dict[str, Any]) -> list[dict[str, Any]]:
        if not self.prom:
            return []
        selector = build_selector(node.get("prometheus_matchers", {}).get("gpu"))
        series_map: dict[str, dict[str, Any]] = {}
        metrics = {
            "utilization_percent": f"DCGM_FI_DEV_GPU_UTIL{selector}",
            "memory_used_mib": f"DCGM_FI_DEV_FB_USED{selector}",
            "temperature_c": f"DCGM_FI_DEV_GPU_TEMP{selector}",
            "power_w": f"DCGM_FI_DEV_POWER_USAGE{selector}",
            "xid_errors": f"DCGM_FI_DEV_XID_ERRORS{selector}",
        }
        for field, expr in metrics.items():
            for item in self.prom.query(expr):
                labels = item.get("metric", {})
                gpu_id = str(labels.get("gpu") or labels.get("minor_number") or labels.get("UUID") or len(series_map))
                gpu = series_map.setdefault(gpu_id, {"id": gpu_id, "name": f"GPU {gpu_id}"})
                gpu[field] = float(item["value"][1])
        return list(series_map.values())

    def _rdma_ports(self, node: dict[str, Any]) -> list[dict[str, Any]]:
        if not self.prom:
            return []
        selector = build_selector(node.get("prometheus_matchers", {}).get("rdma"))
        ports: dict[str, dict[str, Any]] = {}
        base_ports = node.get("rdma_ports", [])
        for port in base_ports:
            key = f"{port.get('device')}:{port.get('port')}"
            ports[key] = {
                "id": port.get("id"),
                "device": port.get("device"),
                "port": port.get("port"),
                "netdev": port.get("netdev"),
                "peer_link_id": port.get("peer_link_id"),
                "status": "down",
                "state": "UNKNOWN",
                "rate_gbps": 0.0,
                "width_lanes": 0,
                "rx_mbps": 0.0,
                "tx_mbps": 0.0,
                "errors": {"symbol_error": 0, "link_downed": 0, "port_xmit_wait": 0},
            }

        def merge_vector(expr: str, field: str, transform=None) -> None:
            for item in self.prom.query(expr):
                labels = item.get("metric", {})
                key = f"{labels.get('device')}:{labels.get('port')}"
                port = ports.setdefault(
                    key,
                    {
                        "id": key,
                        "device": labels.get("device"),
                        "port": labels.get("port"),
                        "netdev": labels.get("netdev", ""),
                        "peer_link_id": labels.get("peer_link_id", ""),
                        "status": "down",
                        "state": "UNKNOWN",
                        "rate_gbps": 0.0,
                        "width_lanes": 0,
                        "rx_mbps": 0.0,
                        "tx_mbps": 0.0,
                        "errors": {"symbol_error": 0, "link_downed": 0, "port_xmit_wait": 0},
                    },
                )
                value = float(item["value"][1])
                port[field] = transform(value, labels) if transform else value

        merge_vector(f"rdma_link_up{selector}", "status", lambda value, _: "up" if value >= 1 else "down")
        merge_vector(f"rdma_port_rate_gbps{selector}", "rate_gbps")
        merge_vector(f"rdma_port_width_lanes{selector}", "width_lanes", lambda value, _: int(value))
        merge_vector(
            f"rdma_port_state{selector}",
            "state",
            lambda _value, labels: labels.get("state", "UNKNOWN"),
        )
        merge_vector(
            f'rate(rdma_counter_value{build_selector(node.get("prometheus_matchers", {}).get("rdma"), {"counter": "port_rcv_data"})}[1m]) * 32 / 1e6',
            "rx_mbps",
        )
        merge_vector(
            f'rate(rdma_counter_value{build_selector(node.get("prometheus_matchers", {}).get("rdma"), {"counter": "port_xmit_data"})}[1m]) * 32 / 1e6',
            "tx_mbps",
        )
        for counter_name in ("symbol_error", "link_downed", "port_xmit_wait"):
            for item in self.prom.query(
                f'rdma_counter_value{build_selector(node.get("prometheus_matchers", {}).get("rdma"), {"counter": counter_name})}'
            ):
                labels = item.get("metric", {})
                key = f"{labels.get('device')}:{labels.get('port')}"
                if key in ports:
                    ports[key]["errors"][counter_name] = int(float(item["value"][1]))
        return list(ports.values())

    def _build_live_cluster(self) -> dict[str, Any]:
        if not self.prom:
            return self._sample_cluster()
        nodes_payload = []
        links_payload = []

        for node in self.topology.get("nodes", []):
            node_selector = build_selector(node.get("prometheus_matchers", {}).get("node"))
            gpu_metrics = self._gpu_metrics(node)
            rdma_ports = self._rdma_ports(node)
            up_value = first_value(self.prom.query(f"up{node_selector}"), 0.0)
            cpu_usage = clamp(
                first_value(
                    self.prom.query(
                        f'100 - (avg(irate(node_cpu_seconds_total{build_selector(node.get("prometheus_matchers", {}).get("node"), {"mode": "idle"})}[2m])) * 100)'
                    ),
                    0.0,
                )
            )
            load1 = first_value(self.prom.query(f"node_load1{node_selector}"), 0.0)
            memory_usage = clamp(
                first_value(
                    self.prom.query(
                        f'(1 - (node_memory_MemAvailable_bytes{node_selector} / node_memory_MemTotal_bytes{node_selector})) * 100'
                    ),
                    0.0,
                )
            )
            gpu_util = round(
                sum(float(item.get("utilization_percent", 0.0)) for item in gpu_metrics) / max(1, len(gpu_metrics)),
                1,
            )
            gpu_memory_used = round(sum(float(item.get("memory_used_mib", 0.0)) for item in gpu_metrics), 1)
            gpu_temp = round(
                sum(float(item.get("temperature_c", 0.0)) for item in gpu_metrics) / max(1, len(gpu_metrics)),
                1,
            )
            total_rx = round(sum(float(item.get("rx_mbps", 0.0)) for item in rdma_ports), 1)
            total_tx = round(sum(float(item.get("tx_mbps", 0.0)) for item in rdma_ports), 1)
            up_ports = sum(1 for item in rdma_ports if item.get("status") == "up")
            total_ports = len(rdma_ports)
            status = "offline" if up_value < 1 else "healthy"
            if up_value >= 1 and total_ports and up_ports < total_ports:
                status = "degraded"
            alerts = []
            if gpu_temp >= 80:
                alerts.append(f"{node.get('name')} GPU temperature is high")
            if cpu_usage >= 85:
                alerts.append(f"{node.get('name')} CPU usage is high")
            if status != "healthy":
                alerts.append(f"{node.get('name')} host or RDMA connectivity is degraded")

            nodes_payload.append(
                {
                    "id": node.get("id"),
                    "name": node.get("name"),
                    "host": node.get("host"),
                    "status": status,
                    "cpu_summary": {
                        "usage_percent": round(cpu_usage, 1),
                        "load1": round(load1, 2),
                        "memory_usage_percent": round(memory_usage, 1),
                    },
                    "gpu_summary": {
                        "utilization_percent": gpu_util,
                        "memory_used_mib": gpu_memory_used,
                        "temperature_c": gpu_temp,
                    },
                    "rdma_summary": {
                        "up_ports": up_ports,
                        "total_ports": total_ports,
                        "total_rx_mbps": total_rx,
                        "total_tx_mbps": total_tx,
                    },
                    "gpus": gpu_metrics,
                    "rdma_ports": rdma_ports,
                    "alerts": alerts,
                }
            )

        for link in self.topology.get("links", []):
            selector = build_selector({"peer_link_id": link.get("id")})
            status = "up" if first_value(self.prom.query(f"avg(rdma_link_up{selector})"), 0.0) >= 1 else "down"
            latest_high_frequency = self._high_frequency_link_timeseries(str(link.get("id")), 1000, 1)
            latest_point = latest_high_frequency["points"][-1] if latest_high_frequency and latest_high_frequency.get("points") else None
            rx_mbps = (
                float(latest_point["rx_mbps"])
                if latest_point
                else first_value(
                    self.prom.query(f'max(rate(rdma_counter_value{build_selector({"peer_link_id": link.get("id"), "counter": "port_rcv_data"})}[1m])) * 32 / 1e6'),
                    0.0,
                )
            )
            tx_mbps = (
                float(latest_point["tx_mbps"])
                if latest_point
                else first_value(
                    self.prom.query(f'max(rate(rdma_counter_value{build_selector({"peer_link_id": link.get("id"), "counter": "port_xmit_data"})}[1m])) * 32 / 1e6'),
                    0.0,
                )
            )
            links_payload.append(
                {
                    "id": link.get("id"),
                    "name": link.get("name"),
                    "a": link.get("a"),
                    "b": link.get("b"),
                    "status": status,
                    "rate_gbps": round(first_value(self.prom.query(f"avg(rdma_port_rate_gbps{selector})"), 0.0), 1),
                    "width_lanes": int(first_value(self.prom.query(f"avg(rdma_port_width_lanes{selector})"), 0.0)),
                    "rx_mbps": round(rx_mbps, 1),
                    "tx_mbps": round(tx_mbps, 1),
                    "errors": {
                        "symbol_error": int(first_value(self.prom.query(f'sum(rdma_counter_value{build_selector({"peer_link_id": link.get("id"), "counter": "symbol_error"})})'), 0.0)),
                        "link_downed": int(first_value(self.prom.query(f'sum(rdma_counter_value{build_selector({"peer_link_id": link.get("id"), "counter": "link_downed"})})'), 0.0)),
                        "port_xmit_wait": int(first_value(self.prom.query(f'sum(rdma_counter_value{build_selector({"peer_link_id": link.get("id"), "counter": "port_xmit_wait"})})'), 0.0)),
                    },
                }
            )

        return {
            "cluster_name": self.topology.get("cluster_name", "rdma-lab"),
            "refresh_seconds": self.topology.get("refresh_seconds", 2),
            "source": "live",
            "generated_at": int(__import__("time").time()),
            "nodes": nodes_payload,
            "links": links_payload,
        }

    def cluster(self) -> dict[str, Any]:
        try:
            return self._build_live_cluster()
        except Exception:
            return self._sample_cluster()

    def config(self) -> dict[str, Any]:
        return {
            "cluster_name": self.topology.get("cluster_name", "rdma-lab"),
            "refresh_seconds": self.topology.get("refresh_seconds", 2),
            "prometheus_url": os.getenv("PROMETHEUS_URL", ""),
            "high_frequency_window_ms": self.high_frequency_window_ms,
            "high_frequency_resolution_ms": self.high_frequency_resolution_ms,
            "high_frequency_refresh_ms": self.high_frequency_refresh_ms,
        }

    def overview(self) -> dict[str, Any]:
        cluster = self.cluster()
        nodes = []
        for node in cluster.get("nodes", []):
            nodes.append(
                {
                    "id": node["id"],
                    "name": node["name"],
                    "host": node["host"],
                    "status": node["status"],
                    "cpu_summary": node["cpu_summary"],
                    "gpu_summary": node["gpu_summary"],
                    "rdma_summary": node["rdma_summary"],
                    "alerts": node["alerts"],
                }
            )
        return {
            "cluster_name": cluster["cluster_name"],
            "refresh_seconds": cluster["refresh_seconds"],
            "source": cluster["source"],
            "generated_at": cluster["generated_at"],
            "nodes": nodes,
        }

    def nodes(self) -> list[dict[str, Any]]:
        return self.cluster().get("nodes", [])

    def node_detail(self, node_id: str) -> dict[str, Any]:
        for node in self.cluster().get("nodes", []):
            if node["id"] == node_id:
                return node
        raise HTTPException(status_code=404, detail=f"Unknown node: {node_id}")

    def links(self) -> list[dict[str, Any]]:
        return self.cluster().get("links", [])

    def _high_frequency_link_timeseries(self, link_id: str, window_ms: int, resolution_ms: int) -> dict[str, Any] | None:
        link = self._link_by_id(link_id)
        if not link:
            return None
        max_points = max(1, min(10000, window_ms // max(1, resolution_ms) + 2))
        for endpoint_name in ("a", "b"):
            endpoint = link.get(endpoint_name, {})
            node = self._node_by_id(str(endpoint.get("node_id", "")))
            if not node or not node.get("host"):
                continue
            url = (
                f"http://{node['host']}:{self.exporter_port}/api/v1/high-frequency/links/{quote(link_id)}"
                f"?window_ms={window_ms}&max_points={max_points}"
            )
            try:
                with urlopen(url, timeout=max(2.0, window_ms / 1000.0 + 1.0)) as response:  # noqa: S310
                    payload = json.loads(response.read().decode("utf-8"))
            except Exception:
                continue
            points = payload.get("points", [])
            if points:
                return {
                    "link_id": link_id,
                    "source": "live-high-frequency",
                    "interval_ms": int(payload.get("interval_ms", resolution_ms)),
                    "points": points,
                }
        return None

    def link_timeseries(
        self,
        link_id: str,
        range_seconds: int,
        step_seconds: int,
        range_ms: int | None = None,
        resolution_ms: int | None = None,
    ) -> dict[str, Any]:
        cluster = self.cluster()
        if not any(link["id"] == link_id for link in cluster.get("links", [])):
            raise HTTPException(status_code=404, detail=f"Unknown link: {link_id}")
        requested_window_ms = max(1, range_ms or range_seconds * 1000)
        requested_resolution_ms = max(1, resolution_ms or self.high_frequency_resolution_ms)
        high_frequency_payload = self._high_frequency_link_timeseries(link_id, requested_window_ms, requested_resolution_ms)
        if high_frequency_payload:
            return high_frequency_payload
        if not self.prom or cluster.get("source") != "live":
            return generate_link_timeseries(link_id, range_seconds, step_seconds)
        end = int(__import__("time").time())
        start = end - range_seconds
        rx = self.prom.query_range(
            f'max(rate(rdma_counter_value{build_selector({"peer_link_id": link_id, "counter": "port_rcv_data"})}[1m])) * 32 / 1e6',
            start,
            end,
            step_seconds,
        )
        tx = self.prom.query_range(
            f'max(rate(rdma_counter_value{build_selector({"peer_link_id": link_id, "counter": "port_xmit_data"})}[1m])) * 32 / 1e6',
            start,
            end,
            step_seconds,
        )
        rx_values = rx[0]["values"] if rx else []
        tx_values = tx[0]["values"] if tx else []
        points = []
        for index, item in enumerate(rx_values):
            tx_value = tx_values[index][1] if index < len(tx_values) else "0"
            points.append({"ts": int(float(item[0])), "rx_mbps": round(float(item[1]), 1), "tx_mbps": round(float(tx_value), 1)})
        return {"link_id": link_id, "source": "live", "points": points}


app = FastAPI(title="RDMA Monitor")
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
service = DashboardService(load_topology(), os.getenv("PROMETHEUS_URL"))


@app.get("/healthz")
def healthz() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/api/config")
def api_config() -> dict[str, Any]:
    return service.config()


@app.get("/api/cluster/overview")
def api_overview() -> dict[str, Any]:
    return service.overview()


@app.get("/api/nodes")
def api_nodes() -> list[dict[str, Any]]:
    return service.nodes()


@app.get("/api/nodes/{node_id}")
def api_node_detail(node_id: str) -> dict[str, Any]:
    return service.node_detail(node_id)


@app.get("/api/links")
def api_links() -> list[dict[str, Any]]:
    return service.links()


@app.get("/api/links/{link_id}/timeseries")
def api_link_timeseries(
    link_id: str,
    range_seconds: int = Query(default=300, alias="range"),
    step_seconds: int = Query(default=2, alias="step"),
    range_ms: int | None = Query(default=None, alias="range_ms"),
    resolution_ms: int | None = Query(default=None, alias="resolution_ms"),
) -> dict[str, Any]:
    return service.link_timeseries(link_id, range_seconds, step_seconds, range_ms, resolution_ms)


@app.get("/")
def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")
