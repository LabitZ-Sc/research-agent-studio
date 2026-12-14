# 研序 · Research Agent Studio

研序是一个本地运行的科研文献分析工作台。给定一个研究问题和一组文献，多个智能体依次规划任务、提取证据、撰写综述并复核结论。每个引用都可以回到任务开始时保存的原文片段，人工批准的分析经验可以在后续任务中复用。

[下载 Windows 版](https://github.com/LabitZ-Sc/research-agent-studio/releases/latest) · [下载交互 Demo](https://github.com/LabitZ-Sc/research-agent-studio/releases/download/v4.1.0/ResearchStudio-4.1.0-Demo.html) · [使用指南](docs/guide.html) · [API 定义](docs/openapi.json)

![研序交互演示，比较两篇文献的实验条件并核对证据](docs/demo.gif)

## 用一个问题试试

**两篇文献分别报告了 76% 和 81% 的完成率，可以直接排名吗？** 用浏览器打开 `Demo.html`，选择两篇示例文献，查看任务样本和模型差异，再从报告中的引用回到原文。最后可以查看一条分析经验获批前后的对照结果。单文件演示取自离线模式的一次运行，所有文献和数字均为合成示例。

## 快速开始

在 [Releases](https://github.com/LabitZ-Sc/research-agent-studio/releases) 下载 Windows x64 免安装包，完整解压到可写目录。已内置 Python 和依赖。

| 入口 | 运行方式 |
| --- | --- |
| `Demo.html` | 浏览器直接打开，无需启动服务。支持自动播放、手动切换和导出示例报告。 |
| `01_Offline_Demo.cmd` | 启动完整工作台，访问 [离线模式](http://127.0.0.1:8011/)，点击“加载 5 篇合成材料”后运行任务。使用规则和模板，无需密钥。 |
| `02_Research.cmd` | 访问 [研究模式](http://127.0.0.1:8010/)，在“模型与预算”配置 DeepSeek 或兼容接口，导入自己的文献。 |
| `03_Run_Tests.cmd` | 在临时目录运行自动化测试，使用本地模拟接口。 |

使用工作台时保留命令窗口，按 Ctrl+C 停止服务。端口冲突时可运行 `01_Offline_Demo.cmd --port 8021`。

## 工作流

- **文献管理**　按项目导入全文，订阅 arXiv、ACL 和 NeurIPS 的论文动态。默认每天北京时间 09:00 检查更新，服务启动后补查当天计划。题录和可用摘要长期保存，PDF 按需导入。
- **协作分析**　一次选择 1–24 篇文献，冻结输入并分解研究问题。逐篇提取方法、实验设置、指标与局限，按文献对检查可比性。
- **复核与修订**　按问题编号定向修改，最多两轮。点击报告引文可对照原文，人工编辑保留版本记录，报告可导出为 Markdown。
- **长期记忆与评测**　仅检索同一项目中已批准的经验。固定输入、模型和预算，对比不同策略的记忆命中、调用、耗时、成本与人工评分。失败、空响应及截断请求单独统计。

![报告与原文并排核对](docs/evidence.png)

## 从源码运行

建议在 Windows x64 使用 Python 3.13，最低版本为 3.11。进入仓库根目录，在 PowerShell 中运行以下命令。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe launch.py --demo
```

去掉 `--demo` 启动研究模式，加上 `--no-browser` 可关闭自动打开浏览器。服务启动后可访问 [交互式 API 文档](http://127.0.0.1:8010/docs)。只运行服务时可使用 `requirements.txt`。

## 架构

```mermaid
flowchart LR
    UI[浏览器工作台] --> API[FastAPI]
    API --> Library[文献库与订阅]
    API --> Tasks[任务编排与证据复核]
    API --> Eval[版本管理与实验评测]
    Tasks --> Provider[模型接口或离线规则]
    Library --> DB[(SQLite)]
    Tasks --> DB
    Eval --> DB
```

| 目录或模块 | 职责 |
| --- | --- |
| `static/` | ES 模块、中文界面、报告与引文对照 |
| `launch.py` · `app/main.py` · `app/api/` | 本地启动、应用装配和 HTTP 路由 |
| `app/documents.py` · `library.py` · `news.py` · `publications.py` | 文献解析、检索、订阅与归档 |
| `app/engine.py` · `pipeline.py` · `evidence.py` | 任务编排、经验检索、证据抽取与修订 |
| `app/workspace.py` · `experiments.py` · `metrics.py` | 报告版本、实验分组与指标汇总 |
| `app/store.py` · `lifecycle.py` · `credentials.py` | 数据迁移、单实例锁、恢复、备份与凭据管理 |

## 数据与隐私

默认仅监听本机。每个数据目录限一个服务进程。研究数据位于 `data/`，离线数据位于 `data/offline-demo/`。可用 `SCHOLAR_DATA_DIR` 指定根目录。Windows 下保存的密钥由 DPAPI 保护，未保存时可通过 `SCHOLAR_API_KEY` 提供。在线推理会将问题、选取的片段和相关经验发送至配置的模型服务，并可能产生费用。

## 测试与构建

```powershell
.\.venv\Scripts\python.exe -m pytest tests -q -p no:cacheprovider
```

在 Windows x64 和 Python 3.13 下，将锁定版本的依赖安装到空的 `.build/site`，然后运行构建脚本。首次构建会下载并校验 Python 嵌入式运行时。

```powershell
.\.venv\Scripts\python.exe -m pip install --only-binary=:all: --target .build/site -r requirements-windows.lock
.\.venv\Scripts\python.exe scripts/build_release.py
```

输出位于 `dist/`，包含源码包、Windows 运行包、独立交互演示和 SHA-256 校验清单。
