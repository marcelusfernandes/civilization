# Graphiti 与 Neo4j 本地设置

新项目的图谱由私有 Graphiti 服务构建，存储在本地 Neo4j 中。应用与
Graphiti 分别使用各自锁定的 Python 环境。应用和 Graphiti 会向配置的模型接口
发送文本或模拟活动，这些接口可以由外部服务商提供。

## 配置与凭据

使用 Docker Compose 2.24 或更高版本启动 Neo4j 5.26.34。本机开发另需
Node.js 22.12 或更高的 22.x 版本、Python 3.11 和 uv。以下命令均从仓库根目录
运行。复制前检查文件是否已存在，以保留现有配置。

```sh
[ -e .env ] || cp .env.example .env
[ -e .graph-service.env ] || cp .graph-service.env.example .graph-service.env
```

```powershell
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
if (-not (Test-Path .graph-service.env)) { Copy-Item .graph-service.env.example .graph-service.env }
```

| 文件 | 设置 |
| --- | --- |
| `.env` | 设置 `LLM_BASE_URL`、`LLM_API_KEY` 和 `LLM_MODEL_NAME`，用于本体生成、模拟和报告。接口须兼容 OpenAI 聊天 API。 |
| `.graph-service.env` | 设置 `GRAPH_GENERATION_BASE_URL`、`GRAPH_GENERATION_API_KEY` 和 `GRAPH_GENERATION_MODEL`。图谱抽取使用兼容 OpenAI 聊天 API 且支持 JSON Schema 结构化输出的模型。 |
| `.graph-service.env` | 设置 `GRAPH_EMBEDDING_BASE_URL`、`GRAPH_EMBEDDING_API_KEY`、`GRAPH_EMBEDDING_MODEL` 和 `GRAPH_EMBEDDING_DIMENSIONS`。使用兼容 OpenAI Embeddings API 的模型及其原生向量维度。更换模型或维度前，需要重建图谱或重新生成已有数据的向量。 |
| `.neo4j-password` | Neo4j 用户 `neo4j` 的密码。已有数据库应恢复原密码文件。 |
| `.graph-service-token` | Flask 与 Graphiti 共用的访问令牌，至少包含 32 个非空格的可打印 ASCII 字符。 |

生成和嵌入可以使用同一服务商，只要凭据和该服务商支持的接口匹配。
新数据库可按所在终端选择以下命令生成缺失的密码和令牌，
已有文件会保留，终端不会显示凭据。上述四个文件均由 Git 忽略。

```sh
uv run --no-project --python 3.11 python - <<'PY'
from pathlib import Path
from secrets import token_hex

for name, size in ((".neo4j-password", 16), (".graph-service-token", 32)):
    try:
        with Path(name).open("x", encoding="ascii") as secret:
            secret.write(token_hex(size))
    except FileExistsError:
        pass
PY
```

```powershell
@'
from pathlib import Path
from secrets import token_hex

for name, size in ((".neo4j-password", 16), (".graph-service-token", 32)):
    try:
        with Path(name).open("x", encoding="ascii") as secret:
            secret.write(token_hex(size))
    except FileExistsError:
        pass
'@ | uv run --no-project --python 3.11 python -
```

## Docker Compose

```sh
docker compose up --build -d --wait
docker compose ps
```

三个服务名为 `civilization`、`graph-service` 和 `neo4j`。打开
[Civilization](http://localhost:3000/) 并检查 [Flask 健康状态](http://localhost:5001/health)。
Flask 和 Vite 完成启动后，应用端口才会响应。Compose 在内部用 `http://graph-service:8000` 和 `bolt://neo4j:7687` 连接服务，
并挂载密码与令牌文件。Graphiti 端口保持私有，Neo4j 的 HTTP 7474 和 Bolt
7687 默认仅映射到宿主机的 IPv4 回环地址。

## 本机开发

先启动 Neo4j 并安装私有服务的依赖。

```sh
docker compose up -d --wait neo4j
uv sync --project graph-service --python 3.11 --locked
```

在 Graphiti 终端中配置数据库地址和凭据文件后启动服务。

```sh
export GRAPH_NEO4J_URI=bolt://127.0.0.1:7687
export GRAPH_NEO4J_PASSWORD_FILE="$PWD/.neo4j-password"
export GRAPH_SERVICE_TOKEN_FILE="$PWD/.graph-service-token"
uv run --directory graph-service --locked --env-file ../.graph-service.env python -m civilization_graph
```

```powershell
$env:GRAPH_NEO4J_URI = 'bolt://127.0.0.1:7687'
$env:GRAPH_NEO4J_PASSWORD_FILE = Join-Path $PWD '.neo4j-password'
$env:GRAPH_SERVICE_TOKEN_FILE = Join-Path $PWD '.graph-service-token'
uv run --directory graph-service --locked --env-file ../.graph-service.env python -m civilization_graph
```

更改 `NEO4J_BOLT_PORT` 后，`GRAPH_NEO4J_URI` 应使用实际宿主机端口。
在第二个终端检查 Graphiti 就绪状态并为 Flask 设置私有连接。

```sh
curl --fail http://127.0.0.1:8000/ready
export GRAPH_SERVICE_URL=http://127.0.0.1:8000
export GRAPH_SERVICE_TOKEN_FILE="$PWD/.graph-service-token"
```

```powershell
Invoke-RestMethod http://127.0.0.1:8000/ready
$env:GRAPH_SERVICE_URL = 'http://127.0.0.1:8000'
$env:GRAPH_SERVICE_TOKEN_FILE = Join-Path $PWD '.graph-service-token'
```

应用的 `.env` 已有设置优先于终端的环境变量。启动前检查其中的
`GRAPH_SERVICE_URL` 和凭据设置。Flask 使用 `GRAPH_SERVICE_TOKEN_FILE` 或
`GRAPH_SERVICE_TOKEN` 中的一项。Graphiti 默认绑定回环地址。使用 `--port`
更改端口后，同步修改 Flask 的连接地址。每个 Neo4j 数据库使用一个 Graphiti
服务进程。就绪检查确认数据库连接与索引初始化，无需调用模型。

```sh
uv sync --project backend --python 3.11 --locked
npm ci
npm ci --prefix frontend
npm run dev
```

## 图谱与报告

在首页选择 **上传文件**、**粘贴文本** 或 **生成情境**，并在 **模拟需求** 中填写目标。
生成情境只需填写模拟需求，应用会额外调用一次模型来创建假设的初始情境。
本体生成步骤会显示模拟需求及对应的 **粘贴的源资料** 或 **AI 生成的假设**。
若生成情境失败，可以使用原需求重试，也可以编辑需求后重新生成。

应用先生成本体，再分块摄取源文本。重开项目会继续跟踪正在运行的构建任务。
重启导致任务中断时，应用会使用已保存的资料，根据摄取进度继续构建。
构建失败时，恢复服务后选择 **重试图谱构建**，并保留原来的分块参数。

轮数设置旁的 **将模拟活动保存到项目图谱** 复选框默认勾选。启用后，模拟结束
且写入全部完成时，报告可检索本次活动产生的图谱证据。关闭时，本次活动仍记录在
模拟日志中，图谱保留原始材料的事实及之前写入的活动。模拟环境保持开放时，
报告仍可采访参与者。直接调用 API 并省略 `enable_graph_memory_update` 时，
API 默认关闭写入。

## 备份与恢复

服务不可用时，执行 `docker compose ps -a` 和
`docker compose logs --tail 100 neo4j graph-service`。本机 Graphiti 的日志在
其启动终端。检查端口、Neo4j 原密码、共享令牌及模型配置后重试。
`docker compose down` 会保留 Compose 项目的 `neo4j_data` 命名卷以及
`backend/uploads` 中的项目、模拟与报告文件。恢复时使用同一 Compose 项目名。

备份前先停止 Flask 和 Graphiti，等待写入完成，然后停止 Neo4j。一起备份
`neo4j_data`、`backend/uploads` 和相配的四份配置与凭据文件，并安全存放。
可另用 `neo4j-admin` 导出数据库归档。参见[导出和恢复示例](local-neo4j.md#backup-and-restore)。
先在独立卷中试恢复，确认项目图谱和保存的报告都能打开，再切换到恢复的数据。

## 合成数据验证

[合成数据演练](private-runtime.md#synthetic-walkthrough)使用真实 Graphiti 与 Neo4j，
并用固定模型响应和合成模拟活动替代外部模型调用。可以用两个独立项目分别打开、
关闭图谱更新，再生成各自的报告，检查运行日志中的设置状态和图谱证据。

## 旧项目恢复

在首页打开 **旧项目** 或访问旧项目的书签。恢复页面可以打开仍保存在本地的
报告，并使用保留的原始上传文件或提取文本创建一个新的本地图谱副本。应用尽量
复用保存的本体。本体缺失时，可用保存的模拟请求和配置的模型重新生成。新副本
目录中的 `legacy-backup.zip` 保存原始项目 JSON、现存的提取文本及上传文件。

旧项目、模拟和报告仍保留在原处。副本根据保留的材料重新构建，无法继续旧批次，
也无法找回旧的远程图谱或模拟记忆。副本打开后若摄取失败，可以重试图谱构建。
如要删除副本，在原项目恢复页面确认 **丢弃本地副本**。应用只删除副本、其归档及
其本地图谱。完整操作请参见[旧项目恢复指南](legacy-recovery.md)。
