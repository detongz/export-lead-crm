# export-lead-crm（外贸独立站极简 AI 询盘防沉默 CRM）

**零依赖地狱、单文件 SQLite 持久化、开箱即用的开源外贸询盘跟进与防沉默工作台。**

[English Documentation (README.md)](./README.md)

> **SYNTHETIC DEMO — Fictional buyers, SKUs & quotes only.**
> **合成演示数据声明**：仓库内置的演示买家、公司名、`@example.com` 邮箱、电话、产品 SKU 与报价均为 100% 虚构合成数据，仅用于本地测试与效果演示，不包含任何真实客户或企业生产数据。

---

## 为什么做这套工具？

外贸出海团队从独立站表单、邮件、WhatsApp、展会收到海外询盘后，常见两个极端：
- 散落在 Excel 与收件箱里，报完价没人跟，**3 天、7 天后悄悄沉默流失**；
- 上 Salesforce / HubSpot 字段繁琐、上手太重，业务员根本不愿意录。

`export-lead-crm` 只解决最值钱的一件事：**不让任何一条高意向海外询盘在跟进与报价后无声流失**。

- **极简零外部强制依赖**：后端纯 Python 3.8+/3.9+ 标准库（`sqlite3` WAL 模式 + `ThreadingHTTPServer`），前端原生 HTML5/CSS3/ES6，**无需 `pip install`、无需前端构建、无外链 CDN 挂死风险**；单机内存 `<20 MB`，备份只需拷走一个 `.sqlite3` 文件。
- **中 / 英双语一键切换**：桌面端与手机端自适应，随时随地看雷达、起草跟进。
- **离线确定性兜底 + 可选 BYOK 大模型**：不填任何 API Key 即可开箱解析询盘与生成跟进草稿；也支持通过环境变量接入任意 OpenAI 兼容接口（OpenAI / DeepSeek / OpenRouter / 本地 vLLM 等）。**所有草稿严格人工审核复制，绝不自动外发。**

---

## 界面预览

### 1. 防沉默雷达看板（Silence Radar）
![防沉默雷达预览](./docs/preview-radar.png)

### 2. 单客户抽屉：零幻觉跟进起草器 + 3 秒记一笔时间线
![单客户工作台预览](./docs/preview-drawer.png)

---

## 30 秒快速开始

```bash
# 1. 初始化内置 100% 合成演示库（3 款虚构外贸产品 + 8 条不同沉默阶段询盘）
python3 crm.py init --demo

# 2. 启动本地 Web 工作台与 Webhook API
python3 crm.py serve --port 8788
# 浏览器打开 http://127.0.0.1:8788

# 3. 终端直接打印今日急需抢救的沉默线索（方便接定时巡检 / 机器人提醒）
python3 crm.py radar

# 4. 导出 Excel 友好 CSV 表格
python3 crm.py export --format csv --bom -o leads.csv
```

**正式上线接入自营外贸站（空库启动，不带演示数据）：**

```bash
python3 crm.py init --db data/prod.sqlite3
WEBHOOK_TOKEN="请替换成随机长密钥" python3 crm.py serve --db data/prod.sqlite3 --host 127.0.0.1 --port 8788
```

---

## 5 个核心实战功能

### 1. 多渠道询盘一键吃进（Webhook + 原文粘贴 + CSV 批量导入导出）
- **独立站表单 Webhook 接口** `POST /api/webhook/inquiry`：支持 `X-Webhook-Token` 鉴权，并按「邮箱 + 询盘内容摘要」在 24 小时时间窗内自动幂等防重，重复提交不会产生脏线索。
- **原文一键粘贴解析（Paste-to-Lead）**：直接粘贴杂乱的英文询盘邮件或 WhatsApp 聊天记录，自动拆出买家姓名、公司、国家与时区、邮箱/WhatsApp、匹配产品 SKU、采购量、贸易条款（`EXW/FOB/CIF/DDP`）、目的港、目标交期，并标出**「报价前还缺哪几项关键规格（Missing Specs）」**。
- **CSV 批量导入 / 导出**：兼容中英文常见表头，10 秒把老询盘 Excel/CSV 导进来唤醒。

#### 独立站联系表单 Webhook 接入示例（`curl`）

```bash
curl -X POST http://127.0.0.1:8788/api/webhook/inquiry \
  -H "Content-Type: application/json" \
  -H "X-Webhook-Token: YOUR_WEBHOOK_TOKEN" \
  -d '{
    "name": "Sofia Lind",
    "company": "Baltic Patio AB",
    "email": "sofia@balticpatio.example.com",
    "country": "Sweden",
    "message": "Need 15 sets ALU-PERG-400 CIF Gothenburg by May, 230V RAL 7016"
  }'
```

### 2. 防沉默雷达（Silence Radar）
极简 7 阶段外贸漏斗（`待首回 → 确认规格 → 已报价 → 寄样测试 → 谈单/PI → 已成交 / 暂缓`），自动按沉默时长置顶高亮 **4 类待抢救线索**，并显示**买家当前当地时间与工作时段提示**（避免在客户凌晨 2 点发 WhatsApp）：

| 优先级 | 抢救桶位 | 触发规则 | 建议动作 |
| :--- | :--- | :--- | :--- |
| 🔴 **P1** | **超时未首回** | `New` 阶段且沉默 `>= 12h`（`>24h` 标红紧急） | 立即发首回并只追问缺失的报价关键规格 |
| 🟠 **P2** | **报价后 3 天沉默** | 已互动/已报价线索沉默 `3–7 天` | 问清是规格不符、运费口径（FOB/CIF/DDP）还是目标价差距 |
| 🟡 **P3** | **7 天沉默唤醒** | 活跃线索沉默 `7–14 天` | 结合排产交期或寄样参考做不惹人烦的二次触达 |
| ⚪ **P4** | **14天+ 礼貌收口** | 活跃线索沉默 `>= 14 天` | 简短确认项目是否延期至下季度，避免死缠烂打 |

### 3. 绑定「产品事实卡」的零幻觉跟进起草器
- 内置可编辑的 **产品事实卡（Product Fact Sheet）**：维护每款 SKU 的起订量 MOQ、大货常规交期、寄样周期、支持贸易条款、已有认证与核心规格。
- 支持一键生成 **Email** 与简短 **WhatsApp** 格式草稿，支持 **英文 / 西班牙语 / 中文**，自动剔除 *"I hope this email finds you well"* 等 AI 废话套话。
- **防幻觉护栏**：草稿中出现的 MOQ、交期、认证严格来自绑定产品事实卡；未录入报价数字时强制保留 `[Confirm Price]` 占位并在界面提示人工核对。复制发送后点 **「标记已跟进 (+3天提醒)」**，自动写入时间线并重置沉默计时。

### 4. 单客户时间线与 3 秒记一笔
点开任意线索即可查看首次询盘原文、历次沟通记录与报价金额；3 秒记完一条跟进备注并一键选择 `+1d / +3d / +7d` 下次提醒。

### 5. CLI 命令与自检
- `python3 crm.py init [--demo] [--force]` — 初始化空库或演示库
- `python3 crm.py serve [--host 127.0.0.1] [--port 8788]` — 启动本地 Web 工作台与 API
- `python3 crm.py radar [--now 2026-12-30T12:00:00Z] [--all] [--json]` — 终端输出防沉默雷达（支持确定性时间测试）
- `python3 crm.py export --format csv [--bom] [-o leads.csv]` — 导出 CSV
- `python3 crm.py import-csv old_leads.csv` — 批量导入 CSV
- `python3 crm.py doctor` — 自检 SQLite WAL 状态、数据量与可选大模型配置

---

## 可选大模型增强配置（BYOK）

默认**无需配置任何 API Key** 即可 100% 离线使用。若需调用外部大模型进一步润色跨文化邮件，配置环境变量即可（兼容 OpenAI / DeepSeek / OpenRouter / 本地 vLLM 等标准 `/v1/chat/completions` 接口）：

```bash
export OPENAI_BASE_URL="https://api.openai.com/v1"
export OPENAI_API_KEY="sk-..."
export OPENAI_MODEL="gpt-4o-mini"
python3 crm.py serve --port 8788
```

---

## 运行自动化测试

```bash
python3 -m unittest discover -s tests -v
```

---

## 隐私与生产部署安全提示

- `.gitignore` 默认忽略 `data/`、`*.sqlite3*`、`.env` 与导出 `*.csv`，防止误将真实客户询盘或密钥提交到代码仓库。
- 面向公网独立站表单接收 Webhook 时，建议通过 Nginx / Caddy 反向代理开启 HTTPS，并配置强随机 `WEBHOOK_TOKEN`（仅开放 `/api/webhook/inquiry`，工作台界面通过内网、VPN 或 Basic Auth 保护）。

---

## 开源协议

[MIT License](./LICENSE)
