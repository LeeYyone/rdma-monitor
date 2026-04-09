#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import socket
import threading
import time
from collections import defaultdict, deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

from prometheus_client import REGISTRY, generate_latest
from prometheus_client.core import GaugeMetricFamily
from prometheus_client.exposition import CONTENT_TYPE_LATEST


STATE_NAME_TO_VALUE = {
    "DOWN": 0,
    "INIT": 1,
    "ARMED": 2,
    "ACTIVE": 3,
    "ACTIVE_DEFER": 4,
}


def read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def safe_int(value: str) -> int:
    try:
        return int(value.strip())
    except (TypeError, ValueError, AttributeError):
        return 0


def parse_state(value: str) -> tuple[int, str]:
    if not value:
        return 0, "UNKNOWN"
    parts = value.split(":", 1)
    if len(parts) == 2:
        numeric = safe_int(parts[0])
        name = parts[1].strip().upper().replace(" ", "_")
        if numeric:
            return numeric, name
        return STATE_NAME_TO_VALUE.get(name, 0), name
    name = value.strip().upper().replace(" ", "_")
    return STATE_NAME_TO_VALUE.get(name, 0), name


def parse_rate_gbps(value: str) -> float:
    if not value:
        return 0.0
    head = value.split(" ", 1)[0]
    try:
        return float(head)
    except ValueError:
        return 0.0


def parse_width_lanes(value: str) -> int:
    if "(" in value and "X" in value:
        segment = value[value.find("(") + 1 : value.find(")")]
        if segment.endswith("X"):
            return safe_int(segment[:-1])
    if value.endswith("X"):
        return safe_int(value[:-1])
    return 0


def load_topology_port_metadata(topology_path: str | None, node_id: str | None) -> dict[tuple[str, str], dict[str, str]]:
    if not topology_path or not node_id:
        return {}
    try:
        payload = json.loads(Path(topology_path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    for node in payload.get("nodes", []):
        if node.get("id") != node_id:
            continue
        result: dict[tuple[str, str], dict[str, str]] = {}
        for port in node.get("rdma_ports", []):
            key = (str(port.get("device", "")), str(port.get("port", "")))
            result[key] = {
                "netdev": str(port.get("netdev", "")),
                "peer_link_id": str(port.get("peer_link_id", "")),
            }
        return result
    return {}


def discover_ports(sysfs_root: Path, metadata: dict[tuple[str, str], dict[str, str]], node_name: str) -> list[dict[str, object]]:
    ports: list[dict[str, object]] = []
    for device_dir in sorted(sysfs_root.iterdir() if sysfs_root.exists() else []):
        ports_dir = device_dir / "ports"
        if not ports_dir.is_dir():
            continue
        for port_dir in sorted(ports_dir.iterdir()):
            if not port_dir.is_dir():
                continue
            device = device_dir.name
            port = port_dir.name
            port_metadata = metadata.get((device, port), {})
            state_value, state_name = parse_state(read_text(port_dir / "state"))
            physical_value, physical_name = parse_state(read_text(port_dir / "phys_state"))
            rate_text = read_text(port_dir / "rate")
            link_layer = read_text(device_dir / "ports" / port / "link_layer")
            counters: dict[str, int] = {}
            for counter_dir in (port_dir / "counters", port_dir / "hw_counters"):
                if not counter_dir.is_dir():
                    continue
                for counter_path in sorted(counter_dir.iterdir()):
                    if counter_path.is_file():
                        counters[counter_path.name] = safe_int(read_text(counter_path))
            ports.append(
                {
                    "node": node_name,
                    "device": device,
                    "port": port,
                    "netdev": str(port_metadata.get("netdev", "")),
                    "peer_link_id": str(port_metadata.get("peer_link_id", "")),
                    "state_value": state_value,
                    "state_name": state_name,
                    "physical_value": physical_value,
                    "physical_name": physical_name,
                    "rate_gbps": parse_rate_gbps(rate_text),
                    "width_lanes": parse_width_lanes(rate_text),
                    "link_layer": link_layer,
                    "counters": counters,
                }
            )
    return ports


def encode_port(item: dict[str, object]) -> dict[str, Any]:
    counters = dict(item.get("counters", {}))
    return {
        "node": str(item["node"]),
        "device": str(item["device"]),
        "port": str(item["port"]),
        "id": f"{item['device']}:{item['port']}",
        "netdev": str(item["netdev"]),
        "peer_link_id": str(item["peer_link_id"]),
        "state": str(item["state_name"]),
        "physical_state": str(item["physical_name"]),
        "link_layer": str(item["link_layer"]),
        "rate_gbps": float(item["rate_gbps"]),
        "width_lanes": int(item["width_lanes"]),
        "counters": counters,
    }


class RDMASysfsCollector:
    def __init__(self, sysfs_root: str, topology_path: str | None, node_id: str | None, node_name: str) -> None:
        self.sysfs_root = Path(sysfs_root)
        self.metadata = load_topology_port_metadata(topology_path, node_id)
        self.node_name = node_name

    def collect(self):  # pragma: no cover - prometheus client callback
        info_metric = GaugeMetricFamily(
            "rdma_port_info",
            "Static RDMA port information",
            labels=["node", "device", "port", "netdev", "peer_link_id", "state", "physical_state", "link_layer"],
        )
        state_metric = GaugeMetricFamily(
            "rdma_port_state",
            "Current RDMA port state value",
            labels=["node", "device", "port", "netdev", "peer_link_id", "state"],
        )
        up_metric = GaugeMetricFamily(
            "rdma_link_up",
            "Whether the RDMA link is active",
            labels=["node", "device", "port", "netdev", "peer_link_id"],
        )
        rate_metric = GaugeMetricFamily(
            "rdma_port_rate_gbps",
            "Negotiated RDMA port rate in Gbps",
            labels=["node", "device", "port", "netdev", "peer_link_id"],
        )
        width_metric = GaugeMetricFamily(
            "rdma_port_width_lanes",
            "Negotiated RDMA port width in lanes",
            labels=["node", "device", "port", "netdev", "peer_link_id"],
        )
        counter_metric = GaugeMetricFamily(
            "rdma_counter_value",
            "Raw RDMA sysfs counter value",
            labels=["node", "device", "port", "netdev", "peer_link_id", "counter"],
        )

        for item in discover_ports(self.sysfs_root, self.metadata, self.node_name):
            labels = [
                str(item["node"]),
                str(item["device"]),
                str(item["port"]),
                str(item["netdev"]),
                str(item["peer_link_id"]),
            ]
            info_metric.add_metric(
                labels + [str(item["state_name"]), str(item["physical_name"]), str(item["link_layer"])],
                1,
            )
            state_metric.add_metric(labels + [str(item["state_name"])], float(item["state_value"]))
            up_metric.add_metric(labels, 1.0 if str(item["state_name"]) == "ACTIVE" else 0.0)
            rate_metric.add_metric(labels, float(item["rate_gbps"]))
            width_metric.add_metric(labels, float(item["width_lanes"]))
            for counter_name, counter_value in dict(item["counters"]).items():
                counter_metric.add_metric(labels + [counter_name], float(counter_value))

        yield info_metric
        yield state_metric
        yield up_metric
        yield rate_metric
        yield width_metric
        yield counter_metric


class HighFrequencySampler:
    def __init__(
        self,
        sysfs_root: str,
        metadata: dict[tuple[str, str], dict[str, str]],
        node_name: str,
        interval_ms: int,
        history_ms: int,
    ) -> None:
        self.sysfs_root = Path(sysfs_root)
        self.metadata = metadata
        self.node_name = node_name
        self.interval_ms = max(1, interval_ms)
        self.history_ms = max(self.interval_ms, history_ms)
        self.lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._last_counters: dict[str, dict[str, float]] = {}
        self._link_points: dict[str, deque[dict[str, Any]]] = defaultdict(deque)
        self._latest_ports: dict[str, dict[str, Any]] = {}

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name="rdma-high-frequency-sampler", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=1.0)

    def _run(self) -> None:
        next_deadline = time.perf_counter()
        while not self._stop.is_set():
            self.sample_once()
            next_deadline += self.interval_ms / 1000.0
            sleep_for = max(0.0, next_deadline - time.perf_counter())
            if self._stop.wait(sleep_for):
                return

    def sample_once(self) -> None:
        wall_ts_ms = time.time_ns() // 1_000_000
        monotonic_ns = time.monotonic_ns()
        ports = discover_ports(self.sysfs_root, self.metadata, self.node_name)
        encoded_ports = {f"{port['device']}:{port['port']}": encode_port(port) for port in ports}
        with self.lock:
            self._latest_ports = encoded_ports
        for port in ports:
            key = f"{port['device']}:{port['port']}"
            counters = dict(port.get("counters", {}))
            prev = self._last_counters.get(key)
            rx_words = float(counters.get("port_rcv_data", 0))
            tx_words = float(counters.get("port_xmit_data", 0))
            self._last_counters[key] = {"ts_ns": float(monotonic_ns), "rx_words": rx_words, "tx_words": tx_words}
            if not prev:
                continue
            elapsed_ns = monotonic_ns - int(prev["ts_ns"])
            if elapsed_ns <= 0:
                continue
            elapsed_s = elapsed_ns / 1_000_000_000.0
            rx_delta_words = max(0.0, rx_words - float(prev["rx_words"]))
            tx_delta_words = max(0.0, tx_words - float(prev["tx_words"]))
            rx_mbps = (rx_delta_words * 32.0) / elapsed_s / 1_000_000.0
            tx_mbps = (tx_delta_words * 32.0) / elapsed_s / 1_000_000.0
            link_id = str(port.get("peer_link_id") or key)
            point = {
                "ts_ms": int(wall_ts_ms),
                "node": str(port["node"]),
                "device": str(port["device"]),
                "port": str(port["port"]),
                "netdev": str(port["netdev"]),
                "peer_link_id": link_id,
                "state": str(port["state_name"]),
                "rx_mbps": round(rx_mbps, 3),
                "tx_mbps": round(tx_mbps, 3),
            }
            with self.lock:
                bucket = self._link_points[link_id]
                bucket.append(point)
                cutoff = wall_ts_ms - self.history_ms
                while bucket and bucket[0]["ts_ms"] < cutoff:
                    bucket.popleft()

    def get_latest_ports(self) -> list[dict[str, Any]]:
        with self.lock:
            return list(self._latest_ports.values())

    def get_link_points(self, link_id: str, window_ms: int, max_points: int) -> list[dict[str, Any]]:
        window_ms = max(self.interval_ms, window_ms)
        max_points = max(1, max_points)
        now_ms = time.time_ns() // 1_000_000
        cutoff = now_ms - window_ms
        with self.lock:
            points = [dict(point) for point in self._link_points.get(link_id, deque()) if point["ts_ms"] >= cutoff]
        if len(points) <= max_points:
            return points
        stride = max(1, len(points) // max_points)
        reduced = points[::stride]
        if reduced[-1]["ts_ms"] != points[-1]["ts_ms"]:
            reduced.append(points[-1])
        return reduced


class ExporterHandler(BaseHTTPRequestHandler):
    collector: RDMASysfsCollector
    sampler: HighFrequencySampler
    exporter_start_time_ms: int

    def log_message(self, format: str, *args: object) -> None:  # noqa: A003
        return

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        if parsed.path == "/metrics":
            payload = generate_latest(REGISTRY)
            self._send_bytes(200, CONTENT_TYPE_LATEST, payload)
            return
        if parsed.path == "/healthz":
            self._send_json(200, {"status": "ok"})
            return
        if parsed.path == "/api/v1/high-frequency/ports":
            self._send_json(
                200,
                {
                    "interval_ms": self.sampler.interval_ms,
                    "history_ms": self.sampler.history_ms,
                    "ports": self.sampler.get_latest_ports(),
                },
            )
            return
        if parsed.path.startswith("/api/v1/high-frequency/links/"):
            link_id = unquote(parsed.path.rsplit("/", 1)[-1])
            query = parse_qs(parsed.query)
            window_ms = safe_int(query.get("window_ms", [str(min(self.sampler.history_ms, 2000))])[0])
            max_points = safe_int(query.get("max_points", [str(window_ms)])[0])
            self._send_json(
                200,
                {
                    "link_id": link_id,
                    "interval_ms": self.sampler.interval_ms,
                    "history_ms": self.sampler.history_ms,
                    "points": self.sampler.get_link_points(link_id, window_ms, max_points),
                },
            )
            return
        self._send_json(404, {"error": "not found"})

    def _send_json(self, status: int, payload: dict[str, Any]) -> None:
        body = json.dumps(payload).encode("utf-8")
        self._send_bytes(status, "application/json; charset=utf-8", body)

    def _send_bytes(self, status: int, content_type: str, body: bytes) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Expose RDMA sysfs counters for Prometheus.")
    parser.add_argument("--host", default="0.0.0.0", help="HTTP listen host")
    parser.add_argument("--port", type=int, default=9600, help="HTTP listen port")
    parser.add_argument("--sysfs-root", default="/sys/class/infiniband", help="RDMA sysfs root")
    parser.add_argument("--topology", default="", help="Path to topology JSON")
    parser.add_argument("--node-id", default="", help="Node ID used in the topology file")
    parser.add_argument("--node-name", default=socket.gethostname(), help="Node label emitted to Prometheus")
    parser.add_argument("--high-frequency-interval-ms", type=int, default=1, help="Best-effort local sampling interval")
    parser.add_argument("--high-frequency-history-ms", type=int, default=5000, help="How much local high-frequency history to retain")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    collector = RDMASysfsCollector(args.sysfs_root, args.topology or None, args.node_id or None, args.node_name)
    sampler = HighFrequencySampler(
        args.sysfs_root,
        collector.metadata,
        args.node_name,
        args.high_frequency_interval_ms,
        args.high_frequency_history_ms,
    )
    REGISTRY.register(collector)
    sampler.start()
    ExporterHandler.collector = collector
    ExporterHandler.sampler = sampler
    ExporterHandler.exporter_start_time_ms = time.time_ns() // 1_000_000
    server = ThreadingHTTPServer((args.host, args.port), ExporterHandler)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        sampler.stop()
        server.server_close()


if __name__ == "__main__":
    main()
