# Cockpit Intelligence Agent

面向海外智能座舱的竞品研究工作台。从一个研究问题出发，Agent 会自己找公开资料、逐条留下可回查的证据，最后产出一份带出处、带缺口的竞品报告。

重点是「结论能不能被追溯」：每条判断都挂到原始页面、图片或视频时间点上，证据不够的地方明确写成待补，而不是猜一个数。

## 功能

- **研究工作台** —— 任务列表、关键变化、关注车型和待补证据集中在一页。
- **新建研究** —— 选市场和调查重点（屏幕、控件、体验、语音、跨市场配置），问题会一路带到报告里。
- **竞品报告** —— 同题逐车对照：厂商声明、独立实测、车主个案分开标注，可直接导出这一版报告。
- **功能矩阵** —— 11 个研究维度逐项给出「确认支持 / 资料不足 / 待验证」，并标出该补什么材料。
- **证据审计** —— 保留工具调用轨迹和归档证据，可以打开原图、原文和视频定位，也可以补充证据后重新调查。
- **版本与恢复** —— 每次调查都有版本号，报告、矩阵、审计读同一版结果；中断后能从检查点继续。
- **离线可跑** —— 不接模型也能走完整流程（按规则选择工具），接了本地模型才会让模型选下一步。

## 界面

研究工作台：

![研究工作台](docs/screenshots/home.png)

竞品报告，双车同题对照：

![竞品报告](docs/screenshots/report.png)

功能矩阵与覆盖情况：

![功能矩阵](docs/screenshots/matrix.png)

证据审计：左边工具轨迹，右边归档证据：

![证据审计](docs/screenshots/audit.png)

新建研究：

![新建研究](docs/screenshots/new.png)

## 安装与运行

需要 Python 3.11 及以上。首次准备会从公开来源拉取示例车型的配置页、手册和图片。

```bash
python -m venv .venv
# Windows: .\.venv\Scripts\activate      macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt

python -m app.prepare_demo
python -m uvicorn app.workbench_api:app --host 127.0.0.1 --port 8511
```

打开 <http://127.0.0.1:8511>。首次打开看到的是内置的示例视图（工作台、报告、矩阵、审计都可以点）；想看一次真实调查，去「新建研究」提一个问题，示例车型的公开资料已在前一步准备好。端口可自行修改。

示例报告的 Markdown 版本在 [docs/sample-report.md](docs/sample-report.md)，可以先读它再跑界面。

## 可选：接入本地模型

默认全部按规则执行，不依赖任何模型。想让 Agent 自己决定下一步查什么，把环境变量指向本地兼容 Chat Completions 的服务即可：

```bash
export COCKPIT_LOCAL_MODEL_URL=http://127.0.0.1:11434/api/chat
export COCKPIT_LOCAL_MODEL=qwen2.5:1.5b-instruct
```

模型只负责「从白名单里挑一个工具」或「描述图里看得见什么」，判断和校验仍由代码完成；模型不可用时会自动退回规则路径，并在轨迹里记录实际用了哪种方式。

## 项目结构

```
app/           采集、解析、证据、调查流程与本地接口
prototype/     研究工作台前端（原生 HTML/CSS/JS）
docs/          架构、报告规范与示例报告
evals/         冻结的评测样本
tests/         单元与流程测试
```

```bash
python -m unittest discover -s tests -v
```

## 边界

样本车型均来自公开渠道（厂商配置页、官方手册、公开测评与论坛），抓取到的原件按内容哈希归档。截图只能证明界面上看得见的部分，完整操作流程、耗时和车机软件版本仍然需要连续录像补充——报告里会把这类缺口单独列出来。
