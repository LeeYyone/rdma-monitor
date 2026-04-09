const state = {
  route: "overview",
  config: null,
  overview: null,
  nodes: [],
  links: [],
  selectedNode: null,
  selectedLink: null,
  linkChart: null,
  linkChartTimer: null,
};

function formatNumber(value, digits = 1) {
  return Number(value || 0).toFixed(digits);
}

function formatThroughput(mbps) {
  const value = Number(mbps || 0);
  if (value >= 1000) {
    return `${formatNumber(value / 1000, 2)} Gbps`;
  }
  return `${formatNumber(value, 1)} Mbps`;
}

function formatTime(ts) {
  if (!ts) {
    return "Waiting for data...";
  }
  return new Date(ts * 1000).toLocaleTimeString();
}

async function fetchJson(url) {
  const response = await fetch(url);
  if (!response.ok) {
    throw new Error(`Request failed: ${url}`);
  }
  return response.json();
}

function updateHeader() {
  const title = document.getElementById("cluster-title");
  const source = document.getElementById("source-badge");
  const refresh = document.getElementById("refresh-badge");
  const updatedAt = document.getElementById("updated-at");
  title.textContent = state.config?.cluster_name || "RDMA Cluster Monitor";
  source.textContent = `${state.overview?.source || "sample"} data`;
  refresh.textContent = `${state.config?.refresh_seconds || 2}s refresh`;
  updatedAt.textContent = `Updated ${formatTime(state.overview?.generated_at)}`;
}

function setActiveTab() {
  document.querySelectorAll(".tab").forEach((button) => {
    button.classList.toggle("active", button.dataset.route === state.route);
  });
}

function statusClass(status) {
  return `status-${status || "warn"}`;
}

function renderOverview() {
  const nodes = state.overview?.nodes || [];
  const totalRx = nodes.reduce((sum, node) => sum + (node.rdma_summary?.total_rx_mbps || 0), 0);
  const totalTx = nodes.reduce((sum, node) => sum + (node.rdma_summary?.total_tx_mbps || 0), 0);
  const healthyNodes = nodes.filter((node) => node.status === "healthy").length;
  const alerts = nodes.flatMap((node) => node.alerts || []);

  return `
    <section class="stats-grid">
      <article class="stat-card">
        <p class="stat-label">Healthy Nodes</p>
        <div class="stat-value">${healthyNodes} / ${nodes.length}</div>
        <footer>Host health and RDMA port status combined</footer>
      </article>
      <article class="stat-card">
        <p class="stat-label">Aggregate RX</p>
        <div class="stat-value">${formatNumber(totalRx)} Mbps</div>
        <footer>Sum of all node-side RDMA receive rates</footer>
      </article>
      <article class="stat-card">
        <p class="stat-label">Aggregate TX</p>
        <div class="stat-value">${formatNumber(totalTx)} Mbps</div>
        <footer>Sum of all node-side RDMA transmit rates</footer>
      </article>
      <article class="stat-card">
        <p class="stat-label">Active Alerts</p>
        <div class="stat-value">${alerts.length}</div>
        <footer>High temp, high CPU, or degraded connectivity</footer>
      </article>
    </section>
    <section class="panel">
      <div class="section-title-row">
        <div>
          <h2>Cluster Node Cards</h2>
          <p class="section-subtitle">Fast scan of GPU, CPU, and RDMA link health</p>
        </div>
      </div>
      <div class="stats-grid">
        ${nodes
          .map(
            (node) => `
            <article class="detail-card">
              <div class="node-item-top">
                <div>
                  <h3>${node.name}</h3>
                  <p class="muted">${node.host}</p>
                </div>
                <span class="status-pill ${statusClass(node.status)}">${node.status}</span>
              </div>
              <div class="mini-metrics">
                <div class="metric-box">
                  <span class="muted">GPU Util</span>
                  <strong>${formatNumber(node.gpu_summary.utilization_percent)}%</strong>
                </div>
                <div class="metric-box">
                  <span class="muted">GPU Temp</span>
                  <strong>${formatNumber(node.gpu_summary.temperature_c)} C</strong>
                </div>
                <div class="metric-box">
                  <span class="muted">CPU Usage</span>
                  <strong>${formatNumber(node.cpu_summary.usage_percent)}%</strong>
                </div>
                <div class="metric-box">
                  <span class="muted">RDMA Ports</span>
                  <strong>${node.rdma_summary.up_ports}/${node.rdma_summary.total_ports}</strong>
                </div>
              </div>
              ${
                node.alerts?.length
                  ? `<div class="alerts">${node.alerts.map((alert) => `<div class="alert">${alert}</div>`).join("")}</div>`
                  : ""
              }
            </article>
          `
          )
          .join("")}
      </div>
    </section>
  `;
}

function renderNodes() {
  const selectedNode = state.nodes.find((node) => node.id === state.selectedNode) || state.nodes[0];
  if (!selectedNode) {
    return `<section class="panel empty">No node data available.</section>`;
  }

  return `
    <section class="node-grid">
      <aside class="list-card">
        <div class="section-title-row">
          <div>
            <h2>Nodes</h2>
            <p class="section-subtitle">Select a node to inspect GPU and RDMA details</p>
          </div>
        </div>
        <div class="node-list">
          ${state.nodes
            .map(
              (node) => `
              <div class="node-item ${node.id === selectedNode.id ? "active" : ""}" data-node-id="${node.id}">
                <div class="node-item-top">
                  <div>
                    <strong>${node.name}</strong>
                    <p class="muted">${node.host}</p>
                  </div>
                  <span class="status-pill ${statusClass(node.status)}">${node.status}</span>
                </div>
                <div class="mini-metrics">
                  <div class="metric-box">
                    <span class="muted">CPU</span>
                    <strong>${formatNumber(node.cpu_summary.usage_percent)}%</strong>
                  </div>
                  <div class="metric-box">
                    <span class="muted">GPU</span>
                    <strong>${formatNumber(node.gpu_summary.utilization_percent)}%</strong>
                  </div>
                </div>
              </div>
            `
            )
            .join("")}
        </div>
      </aside>
      <section class="panel">
        <div class="section-title-row">
          <div>
            <h2>${selectedNode.name}</h2>
            <p class="section-subtitle">${selectedNode.host}</p>
          </div>
          <span class="status-pill ${statusClass(selectedNode.status)}">${selectedNode.status}</span>
        </div>
        <div class="detail-grid">
          <div class="metric-box">
            <span class="muted">CPU Usage</span>
            <strong>${formatNumber(selectedNode.cpu_summary.usage_percent)}%</strong>
            <div class="progress"><span style="width:${selectedNode.cpu_summary.usage_percent}%"></span></div>
          </div>
          <div class="metric-box">
            <span class="muted">Load Average</span>
            <strong>${formatNumber(selectedNode.cpu_summary.load1, 2)}</strong>
          </div>
          <div class="metric-box">
            <span class="muted">Memory Usage</span>
            <strong>${formatNumber(selectedNode.cpu_summary.memory_usage_percent)}%</strong>
            <div class="progress"><span style="width:${selectedNode.cpu_summary.memory_usage_percent}%"></span></div>
          </div>
          <div class="metric-box">
            <span class="muted">RDMA Throughput</span>
            <strong>${formatNumber(selectedNode.rdma_summary.total_rx_mbps)} / ${formatNumber(selectedNode.rdma_summary.total_tx_mbps)}</strong>
            <p class="muted">RX / TX Mbps</p>
          </div>
        </div>
        <div class="section-title-row" style="margin-top:18px;">
          <div>
            <h3>GPU Status</h3>
            <p class="section-subtitle">Utilization, memory, temperature, and power</p>
          </div>
        </div>
        <div class="gpu-grid">
          ${selectedNode.gpus
            .map(
              (gpu) => `
              <div class="detail-card">
                <strong>${gpu.name || gpu.id}</strong>
                <div class="mini-metrics">
                  <div class="metric-box">
                    <span class="muted">Utilization</span>
                    <strong>${formatNumber(gpu.utilization_percent)}%</strong>
                  </div>
                  <div class="metric-box">
                    <span class="muted">Memory Used</span>
                    <strong>${formatNumber(gpu.memory_used_mib)} MiB</strong>
                  </div>
                  <div class="metric-box">
                    <span class="muted">Temperature</span>
                    <strong>${formatNumber(gpu.temperature_c)} C</strong>
                  </div>
                  <div class="metric-box">
                    <span class="muted">Power</span>
                    <strong>${formatNumber(gpu.power_w)} W</strong>
                  </div>
                </div>
              </div>
            `
            )
            .join("")}
        </div>
        <div class="section-title-row" style="margin-top:18px;">
          <div>
            <h3>RDMA Ports</h3>
            <p class="section-subtitle">Connectivity, negotiated link, and real-time traffic</p>
          </div>
        </div>
        <div class="table-card">
          <table>
            <thead>
              <tr>
                <th>Port</th>
                <th>State</th>
                <th>Netdev</th>
                <th>Rate</th>
                <th>RX Mbps</th>
                <th>TX Mbps</th>
                <th>Xmit Wait</th>
              </tr>
            </thead>
            <tbody>
              ${selectedNode.rdma_ports
                .map(
                  (port) => `
                  <tr>
                    <td>${port.device}:${port.port}</td>
                    <td><span class="status-pill ${statusClass(port.status)}">${port.state}</span></td>
                    <td>${port.netdev || "-"}</td>
                    <td>${formatNumber(port.rate_gbps)} Gbps / ${port.width_lanes}x</td>
                    <td>${formatThroughput(port.rx_mbps)}</td>
                    <td>${formatThroughput(port.tx_mbps)}</td>
                    <td>${port.errors?.port_xmit_wait || 0}</td>
                  </tr>
                `
                )
                .join("")}
            </tbody>
          </table>
        </div>
        ${
          selectedNode.alerts?.length
            ? `<div class="alerts">${selectedNode.alerts.map((alert) => `<div class="alert">${alert}</div>`).join("")}</div>`
            : ""
        }
      </section>
    </section>
  `;
}

function renderLinks() {
  const selectedLink = state.links.find((link) => link.id === state.selectedLink) || state.links[0];
  if (!selectedLink) {
    return `<section class="panel empty">No link data available.</section>`;
  }

  return `
    <section class="node-grid">
      <aside class="list-card">
        <div class="section-title-row">
          <div>
            <h2>Links</h2>
            <p class="section-subtitle">Physical or logical port-to-port links</p>
          </div>
        </div>
        <div class="node-list">
          ${state.links
            .map(
              (link) => `
              <div class="link-item ${link.id === selectedLink.id ? "active" : ""}" data-link-id="${link.id}">
                <div class="link-item-top">
                  <div>
                    <strong>${link.name}</strong>
                    <p class="muted">${link.id}</p>
                  </div>
                  <span class="status-pill ${statusClass(link.status)}">${link.status}</span>
                </div>
                <div class="mini-metrics">
                  <div class="metric-box">
                    <span class="muted">RX</span>
                    <strong>${formatThroughput(link.rx_mbps)}</strong>
                  </div>
                  <div class="metric-box">
                    <span class="muted">TX</span>
                    <strong>${formatThroughput(link.tx_mbps)}</strong>
                  </div>
                </div>
              </div>
            `
            )
            .join("")}
        </div>
      </aside>
      <section class="panel">
        <div class="section-title-row">
          <div>
            <h2>${selectedLink.name}</h2>
            <p class="section-subtitle">${selectedLink.a.node_id}:${selectedLink.a.port_id} -> ${selectedLink.b.node_id}:${selectedLink.b.port_id}</p>
          </div>
          <span class="status-pill ${statusClass(selectedLink.status)}">${selectedLink.status}</span>
        </div>
        <div class="detail-grid">
          <div class="metric-box">
            <span class="muted">Negotiated Link</span>
            <strong>${formatNumber(selectedLink.rate_gbps)} Gbps</strong>
          </div>
          <div class="metric-box">
            <span class="muted">Width</span>
            <strong>${selectedLink.width_lanes}x</strong>
          </div>
          <div class="metric-box">
            <span class="muted">RX Throughput</span>
            <strong>${formatThroughput(selectedLink.rx_mbps)}</strong>
          </div>
          <div class="metric-box">
            <span class="muted">TX Throughput</span>
            <strong>${formatThroughput(selectedLink.tx_mbps)}</strong>
          </div>
        </div>
        <div class="table-card" style="margin-top:18px;">
          <table>
            <thead>
              <tr>
                <th>Metric</th>
                <th>Value</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <td>Symbol Errors</td>
                <td>${selectedLink.errors?.symbol_error || 0}</td>
              </tr>
              <tr>
                <td>Link Downed</td>
                <td>${selectedLink.errors?.link_downed || 0}</td>
              </tr>
              <tr>
                <td>Port Xmit Wait</td>
                <td>${selectedLink.errors?.port_xmit_wait || 0}</td>
              </tr>
            </tbody>
          </table>
        </div>
        <div class="chart-card" style="margin-top:18px;">
          <div class="section-title-row">
            <div>
              <h3>Real-Time Link Traffic</h3>
              <p class="section-subtitle">2-second rolling window sampled at 1ms and redrawn every 250ms</p>
            </div>
          </div>
          <div id="link-chart" class="chart"></div>
        </div>
      </section>
    </section>
  `;
}

function bindViewActions() {
  document.querySelectorAll("[data-node-id]").forEach((item) => {
    item.addEventListener("click", () => {
      state.selectedNode = item.dataset.nodeId;
      render();
    });
  });
  document.querySelectorAll("[data-link-id]").forEach((item) => {
    item.addEventListener("click", async () => {
      state.selectedLink = item.dataset.linkId;
      render();
      await renderLinkChart();
    });
  });
}

async function renderLinkChart() {
  if (state.route !== "links" || !state.selectedLink) {
    return;
  }
  const container = document.getElementById("link-chart");
  if (!container) {
    return;
  }
  if (!state.linkChart) {
    state.linkChart = echarts.init(container);
    window.addEventListener("resize", () => state.linkChart && state.linkChart.resize());
  } else if (state.linkChart.getDom() !== container) {
    state.linkChart.dispose();
    state.linkChart = echarts.init(container);
  }
  const rangeMs = state.config?.high_frequency_window_ms || 2000;
  const resolutionMs = state.config?.high_frequency_resolution_ms || 1;
  const timeseries = await fetchJson(
    `/api/links/${state.selectedLink}/timeseries?range=5&step=1&range_ms=${rangeMs}&resolution_ms=${resolutionMs}`
  );
  const maxValue = Math.max(
    1,
    ...timeseries.points.map((point) => Math.max(point.rx_mbps || 0, point.tx_mbps || 0))
  );
  const useGbps = maxValue >= 1000;
  state.linkChart.setOption({
    backgroundColor: "transparent",
    tooltip: { trigger: "axis" },
    legend: { textStyle: { color: "#ebf2ff" } },
    grid: { left: 40, right: 20, top: 40, bottom: 32 },
    xAxis: {
      type: "category",
      data: timeseries.points.map((point) => {
        const date = new Date((point.ts_ms || point.ts * 1000));
        return `${date.toLocaleTimeString()}.${String(date.getMilliseconds()).padStart(3, "0")}`;
      }),
      axisLabel: { color: "#9cb0cf", hideOverlap: true },
      axisLine: { lineStyle: { color: "#365178" } },
    },
    yAxis: {
      type: "value",
      name: useGbps ? "Gbps" : "Mbps",
      axisLabel: { color: "#9cb0cf" },
      splitLine: { lineStyle: { color: "rgba(255,255,255,0.08)" } },
    },
    series: [
      {
        name: useGbps ? "RX Gbps" : "RX Mbps",
        type: "line",
        smooth: true,
        showSymbol: false,
        data: timeseries.points.map((point) => (useGbps ? point.rx_mbps / 1000 : point.rx_mbps)),
        lineStyle: { color: "#4ad7a7", width: 3 },
        areaStyle: { color: "rgba(74, 215, 167, 0.12)" },
      },
      {
        name: useGbps ? "TX Gbps" : "TX Mbps",
        type: "line",
        smooth: true,
        showSymbol: false,
        data: timeseries.points.map((point) => (useGbps ? point.tx_mbps / 1000 : point.tx_mbps)),
        lineStyle: { color: "#2e8cff", width: 3 },
        areaStyle: { color: "rgba(46, 140, 255, 0.12)" },
      },
    ],
  });
}

function stopLinkStreaming() {
  if (state.linkChartTimer) {
    clearInterval(state.linkChartTimer);
    state.linkChartTimer = null;
  }
}

function startLinkStreaming() {
  stopLinkStreaming();
  const refreshMs = state.config?.high_frequency_refresh_ms || 250;
  state.linkChartTimer = setInterval(() => {
    renderLinkChart().catch(console.error);
  }, refreshMs);
}

function render() {
  updateHeader();
  setActiveTab();
  const view = document.getElementById("view");
  if (state.route === "overview") {
    stopLinkStreaming();
    view.innerHTML = renderOverview();
  } else if (state.route === "nodes") {
    stopLinkStreaming();
    view.innerHTML = renderNodes();
  } else {
    view.innerHTML = renderLinks();
    renderLinkChart().catch(console.error);
    startLinkStreaming();
  }
  bindViewActions();
}

async function refreshAll() {
  const [config, overview, nodes, links] = await Promise.all([
    fetchJson("/api/config"),
    fetchJson("/api/cluster/overview"),
    fetchJson("/api/nodes"),
    fetchJson("/api/links"),
  ]);
  state.config = config;
  state.overview = overview;
  state.nodes = nodes;
  state.links = links;
  if (!state.selectedNode && nodes.length) {
    state.selectedNode = nodes[0].id;
  }
  if (!state.selectedLink && links.length) {
    state.selectedLink = links[0].id;
  }
  render();
}

function startPolling() {
  const intervalMs = (state.config?.refresh_seconds || 2) * 1000;
  setInterval(() => {
    refreshAll().catch(console.error);
  }, intervalMs);
}

function bindTabs() {
  document.querySelectorAll(".tab").forEach((button) => {
    button.addEventListener("click", async () => {
      state.route = button.dataset.route;
      render();
      if (state.route === "links") {
        await renderLinkChart();
      }
    });
  });
}

async function bootstrap() {
  bindTabs();
  await refreshAll();
  startPolling();
}

bootstrap().catch((error) => {
  document.getElementById("view").innerHTML = `<section class="panel empty">${error.message}</section>`;
});
