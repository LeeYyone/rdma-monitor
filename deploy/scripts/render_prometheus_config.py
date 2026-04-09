#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
from pathlib import Path


def render(topology: dict) -> str:
    node_targets = []
    dcgm_targets = []
    rdma_blocks = []
    for node in topology.get("nodes", []):
        host = node.get("host")
        node_id = node.get("id")
        if not host or not node_id:
            continue
        node_targets.append(f"          - {host}:9100")
        dcgm_targets.append(f"          - {host}:9400")
        rdma_blocks.append(
            "\n".join(
                [
                    "      - targets:",
                    f"          - {host}:9600",
                    "        labels:",
                    f"          node: {node_id}",
                ]
            )
        )
    return "\n".join(
        [
            "global:",
            "  scrape_interval: 2s",
            "  evaluation_interval: 2s",
            "",
            "scrape_configs:",
            "  - job_name: node_exporter",
            "    static_configs:",
            "      - targets:",
            *node_targets,
            "",
            "  - job_name: dcgm_exporter",
            "    static_configs:",
            "      - targets:",
            *dcgm_targets,
            "",
            "  - job_name: rdma_exporter",
            "    static_configs:",
            *rdma_blocks,
            "",
        ]
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Render a Prometheus config from the topology file.")
    parser.add_argument("--topology", required=True, help="Path to topology JSON")
    parser.add_argument("--output", default="", help="Optional output file path")
    args = parser.parse_args()
    topology = json.loads(Path(args.topology).read_text(encoding="utf-8"))
    output = render(topology)
    if args.output:
      Path(args.output).write_text(output, encoding="utf-8")
    else:
      print(output)


if __name__ == "__main__":
    main()
