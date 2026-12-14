# 研序 · Research Agent Studio 4.0.0

长期记忆增强多智能体协同与执行评测平台，面向科研文献分析与综述生成。中文工作台采用 ES 模块，后端采用 FastAPI、SQLite 和异步任务执行引擎。每个数据目录运行一个服务进程，支持本机单用户使用。

## 验收入口

先打开 [架构与验收手册](docs/交付与验收.html)。Windows x64 免安装版完整解压后，双击 01_Offline_Demo.cmd 进入离线演示，双击 02_Research.cmd 进入研究模式。运行中保留命令窗口，按 Ctrl+C 停止。

- 离线演示使用 127.0.0.1:8011，数据写入 data/offline-demo。内置材料、规则输出及修订情景用于验证软件流程。无需密钥，模型调用为零。
- 研究模式使用 127.0.0.1:8010，数据写入 data。请在“模型与预算”配置自己的 DeepSeek 或兼容接口。论文动态按订阅设置运行。单次研究可选 1 至 24 篇文献。
- 自动化测试使用 03_Run_Tests.cmd。测试在独立临时目录运行，不发起付费模型请求。

## 源码运行

需要 Windows 与 Python 3.11 或更高版本，建议使用 64 位 Python 3.13。以下命令在解压后的根目录逐行执行。Windows 免安装版可跳过安装。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe launch.py --demo
```

研究模式使用 `python launch.py`，用实际虚拟环境解释器运行。可用 `--port 8021` 改端口，`--no-browser` 禁止自动打开网页。仅运行服务可安装 requirements.txt。Windows x64 Python 3.13 的验收依赖版本见 requirements-windows.lock，可用 pip 的 -r 选项安装。

```powershell
.\.venv\Scripts\python.exe -m pytest tests -q -p no:cacheprovider
```

## 源码导览

| 模块 | 职责 |
|---|---|
| launch.py，app/main.py，app/lifecycle.py | 本机启动、应用装配、单实例锁、任务恢复和周期备份 |
| app/api/ | 项目、任务、实验、配置的 HTTP 接口 |
| app/documents.py，app/library.py | 资料解析、范围筛选、片段排序与全文导入 |
| app/news.py，app/publications.py | 分来源检索、长期题录存储与调度 |
| app/engine.py，app/provider.py，app/offline.py | 策略编排、经验检索、模型调用和独立演示规则 |
| app/pipeline.py，app/evidence.py | 逐篇证据抽取、可比性判定约束、编号复核与验收 |
| app/workspace.py，app/experiments.py，app/metrics.py | 报告版本、实验事务、按组统计 |
| app/store.py，app/credentials.py | 数据结构、增量迁移、备份与 Windows 用户密钥保护 |
| static/，tests/，docs/ | 浏览器界面、自动化测试、手册与 OpenAPI 定义 |

## 数据和复现

启动时可用 SCHOLAR_DATA_DIR 指定数据根目录。Windows 密钥由 DPAPI 保护，环境变量 SCHOLAR_API_KEY 可作为未保存本机密钥时的配置来源。学校包不包含个人配置、任务、数据库、备份、日志或密钥。真实资料和模型使用需由接收方自行配置。API 定义见 [openapi.json](docs/openapi.json)，研究模式在线文档为 http://127.0.0.1:8010/docs 。

scripts/refresh_news.py 适用于已配置的本机研究服务，使用默认端口 8010，按订阅时间检查更新。默认北京时间 09:00。服务关闭期间不会实时采集，启动时补查当日计划。记录题录和可用摘要，PDF 正文按需选择导入。

## 重新打包

在干净的 Windows x64 Python 3.13 源码目录运行以下命令。脚本使用列明的源文件及独立构建目录。第三方 Python 运行时与包的许可证保留在 runtime 和 site 目录内，版本见锁定清单。

```powershell
python -m pip install --only-binary=:all: --target .build/site -r requirements-windows.lock
python scripts/build_release.py
```

默认输出至 dist。发布前应从压缩包另行解压并运行测试。实验指标应结合独立研究问题、真实文献与人工评审解释，离线示例只用于软件验收。
