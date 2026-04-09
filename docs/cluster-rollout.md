# 集群部署指南

这份文档用于把当前监控系统部署到其余节点，并说明为什么链路监控需要分成“低频总览”和“高频采样”两条链路。

## 整体架构

- 每个计算节点上的 `node_exporter`：采集 CPU、内存、基础网络等主机指标
- 每个计算节点上的 `rdma_exporter`：暴露 RDMA Prometheus 指标，并提供 1ms 级本地高频链路采样
- 每个 GPU 节点上的 `dcgm-exporter`：采集 GPU 利用率、显存、温度、功耗等指标
- 管理节点上的 `Prometheus`：负责 2 秒级抓取、总览聚合和历史查询
- 管理节点上的 `rdma-monitor`：提供前端页面和后端 API

## 为什么链路监控分成两条路径

Prometheus 很适合做：

- 节点总览
- 在线状态
- 秒级趋势
- 历史数据和告警

但它不适合真正的 1ms 级链路采样。

所以当前系统采用两层方案：

- `Prometheus`：负责 2 秒级抓取，用于首页总览和长期查询
- `rdma_exporter` 本地高频 API：负责 1ms 级最佳努力采样，保存在每台节点本地 5 秒环形缓冲区中

前端链路详情页现在会通过管理节点后端转发，从节点侧高频 API 获取短窗口链路数据，并以 250ms 频率重绘图表。

## 前置条件

- 每台机器上都已经有项目目录 `/home/dell/rdma-monitor`
- `backend/config/topology.example.json` 已经填入真实节点 ID、管理 IP、RDMA 端口和 `peer_link_id`
- GPU 节点上的 NVIDIA 驱动正常：`nvidia-smi`

## 计算节点部署

### 1. 安装主机监控和 RDMA 监控

在每台计算节点上以 `root` 运行：

```bash
NODE_ID=node2 NODE_NAME=node2 /home/dell/rdma-monitor/deploy/scripts/install-rdma-node.sh
```

安装完成后验证：

```bash
systemctl status prometheus-node-exporter --no-pager
systemctl status rdma-exporter --no-pager
curl http://127.0.0.1:9100/metrics | head
curl http://127.0.0.1:9600/metrics | head
curl http://127.0.0.1:9600/api/v1/high-frequency/ports
```

### 2. 在 GPU 节点上安装 GPU 监控

在有 GPU 的节点上以 `root` 运行：

```bash
/home/dell/rdma-monitor/deploy/scripts/install-gpu-monitoring.sh
```

安装完成后验证：

```bash
docker ps
curl http://127.0.0.1:9400/metrics | grep DCGM_FI_DEV_GPU_UTIL
```

注意：

- Docker 方式运行的 `dcgm-exporter` 往往会暴露容器主机名，例如 `Hostname="3df7f342b3ff"`
- `topology.example.json` 中的 `prometheus_matchers.gpu.Hostname` 必须与这个标签值完全一致，否则前端查不到 GPU 数据

## 管理节点部署

在管理节点上以 `root` 运行：

```bash
APP_USER=dell /home/dell/rdma-monitor/deploy/scripts/install-management-node.sh
```

完成后验证：

```bash
systemctl status prometheus --no-pager
systemctl status rdma-monitor --no-pager
curl http://127.0.0.1:9090/api/v1/targets
```

## 根据拓扑文件生成 Prometheus 配置

如果后续节点 IP 变了，可以重新从拓扑文件生成 Prometheus 配置：

```bash
python3 /home/dell/rdma-monitor/deploy/scripts/render_prometheus_config.py \
  --topology /home/dell/rdma-monitor/backend/config/topology.example.json \
  --output /etc/prometheus/prometheus.yml
sudo systemctl restart prometheus
```

## 高频链路接口

更新后的 `rdma_exporter` 提供以下接口：

- `/metrics`：标准 Prometheus 文本指标
- `/api/v1/high-frequency/ports`：当前端口快照
- `/api/v1/high-frequency/links/<peer_link_id>?window_ms=2000&max_points=2002`

高频链路接口返回的是节点本地短时间窗口内的最佳努力 1ms 采样数据，适合高速链路短窗口观察，不适合作为长期历史存储。

## 常见问题

### 1. `apt update` 出现 `xenial` 报错

说明系统里残留了旧的 Ubuntu 16.04 软件源，需要在 `/etc/apt/sources.list` 中把 `xenial` 相关源注释掉。

### 2. Docker 已安装但拉镜像超时

如果 `docker run hello-world` 超时，通常说明 Docker daemon 正常，但当前机器访问 `docker.io` 或 `nvcr.io` 很慢或受限，需要配置镜像加速或更换网络环境。

### 3. 前端没有 GPU 信息

如果 `curl http://127.0.0.1:9400/metrics | grep DCGM_FI_DEV_GPU_UTIL` 已经有输出，但前端还是没有 GPU 数据，通常是 `topology.example.json` 里的 `gpu.Hostname` 与真实标签不一致。

### 4. 前端没有节点或 RDMA 数据

如果本地 exporter 正常，但 `Prometheus targets` 里目标状态是 `down`，说明 `prometheus.yml` 里的节点 IP 还不是当前机器的真实管理 IP。
