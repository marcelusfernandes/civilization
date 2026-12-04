# Civilization

[English](README.md) · [中文](README-ZH.md) · [许可证](LICENSE)

Civilization 用多智能体模拟个人和组织对变化可能做出的反应。在首页的 **模拟需求** 中描述你想探讨的问题，并选择一种资料来源。

- **上传文件** 支持 PDF、Markdown 和纯文本。
- **粘贴文本** 使用你直接输入的资料。
- **生成情境** 只需填写模拟需求。应用会额外调用一次模型，生成假设的初始情境，并将其保存在 **AI 生成的假设** 中。

选择 **启动引擎**。本体生成步骤会显示粘贴的资料或生成的假设以及对应的模拟需求。重新打开项目或重试图谱构建时，应用会沿用已保存的资料。

例如，提供一份公共交通调价方案，提出“在最初的 48 小时内，通勤者、运营商和周边商户会如何回应？”你可以比较智能体的发帖内容、阅读报告，并采访不同的参与者。模拟结果取决于输入材料和模型，仅代表一种可能的情境。

![Civilization 首页与模拟设置](static/image/civilization-zh.png)

## 模拟流程

1. 语言模型定义需要提取的实体与关系类型，Graphiti 根据源文本构建知识图谱，并将图谱存储在 Neo4j 中。
2. Civilization 根据图谱生成智能体档案、初始帖子和活动时间表。
3. [OASIS](https://github.com/camel-ai/oasis) 在模拟的 Twitter 和 Reddit 环境中运行。轮数设置旁的复选框默认启用，将成功的模拟活动保存到图谱供报告检索。关闭后，本轮活动不会写入图谱。
4. 报告智能体检索图谱，并可采访模拟参与者，撰写分析报告。
5. 你可以就报告继续提问，也可以在模拟环境开放期间与单个智能体对话。

## 本地运行

准备 Node.js 22.12 或更高的 22.x 版本、npm、Python 3.11 和 uv。克隆仓库并创建本地配置文件。

```sh
git clone https://github.com/marcelusfernandes/civilization.git
cd civilization
[ -e .env ] || cp .env.example .env
```

如果使用 PowerShell，最后一条命令可使用 `if (-not (Test-Path .env)) { Copy-Item .env.example .env }`。在启动服务前编辑根目录的 `.env`。

| 配置项 | 用途 |
| --- | --- |
| `LLM_API_KEY` | 兼容 OpenAI 聊天接口的服务商密钥 |
| `LLM_BASE_URL` | 服务商提供的接口地址 |
| `LLM_MODEL_NAME` | 该接口支持的模型名称 |
| `LLM_BOOST_API_KEY`、`LLM_BOOST_BASE_URL`、`LLM_BOOST_MODEL_NAME` | 双平台并行模拟时为 Reddit 单独配置的可选模型。若两个平台共用主模型，请保留这三行的注释。 |

Neo4j 在本地保存图谱。应用的聊天模型负责本体生成、模拟和报告。Graphiti 单独配置生成和嵌入接口，源文本和模拟活动可能会发送到外部模型服务。请确保有权分享这些材料，首次运行时建议减少轮数，观察用量与费用。

按照[中文本地设置说明](docs/graph/setup-zh.md#本机开发)启动 Neo4j 和私有图谱服务。

```sh
uv sync --project backend --python 3.11 --locked
npm ci
npm ci --prefix frontend
npm run dev
```

访问 [Civilization 首页](http://localhost:3000)，并检查[后端健康状态](http://localhost:5001/health)。在页面顶部可切换中文和英文。也可以用 `npm run frontend` 和 `npm run backend` 分别启动两项服务。

## Docker 部署

参照[中文 Compose 设置指南](docs/graph/setup-zh.md#docker-compose)配置模型接口和密钥文件。执行 `docker compose up --build -d --wait` 启动应用、Graphiti 和 Neo4j。应用映射 3000 和 5001 端口，并将项目数据保存在 `backend/uploads`。执行 `docker compose down` 停止服务并保留数据。参见[备份与恢复](docs/graph/setup-zh.md#备份与恢复)和[旧项目恢复](docs/graph/setup-zh.md#旧项目恢复)。

[镜像工作流](.github/workflows/docker-image.yml) 在推送标签或从默认分支手动选择发布时，将镜像发布至 `ghcr.io/marcelusfernandes/civilization`。首次发布前也可以在本地构建。

## 开发与验证

| 命令 | 用途 |
| --- | --- |
| `npm run build` | 构建 Vue 前端 |
| `uv run --project backend python -m pytest backend/tests tests -q` | 运行后端和仓库工具测试 |
| `uv run --project backend python scripts/star_history.py check` | 校验历史数据和 SVG 图表 |

[星标历史工作流](.github/workflows/update-star-history.yml) 在每月 1 日和 16 日记录本仓库的星标总数。自动提交拉取请求需要允许 GitHub Actions 创建拉取请求。维护者审核后手动合并。

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="static/image/star-history-dark.svg">
  <img alt="Civilization 星标历史" src="static/image/star-history-light.svg" width="640">
</picture>

## 许可证与致谢

Civilization 是独立维护的衍生项目，沿用原有的 [GNU AGPL 第三版许可证](LICENSE)。[首次导入记录](https://github.com/marcelusfernandes/civilization/commit/1a554d1cc83094f4e4c6e7d18e6eeca94b5a5c18) 注明了原项目及其贡献者。2026 年 12 月 4 日的改版更新了品牌、文档、打包配置和 GitHub 工作流。模拟引擎采用 CAMEL-AI 团队的 OASIS。图表保留了[第三方许可声明](.github/star-history/THIRD_PARTY_NOTICES.md)。
