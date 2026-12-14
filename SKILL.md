---
name: app-home-monitor
version: "11.0.0"
display_name: 金融 APP 广告监控
display_name_en: Finance App Home Monitor
description_zh: "金融机构专属公告广告监控与分析：监控 272 个数据源（198 家金融 APP、35 家机构官网、20 家财经媒体、12 家财经论坛、7 个自媒体）的广告投放与舆论信息，支持全量机构一键爬取（第三方销售+券商+银行）、多来源广告位统一建模、横向广告位多维对比与差异识别、轮播逐帧 OCR、视频海报提取、竞品对比矩阵、情感分析、14 大板块 Word 报告与舆情异动预警。内置 MCP 服务器（14 个工具，stdio 零依赖可跑）；URL 级响应缓存、域名限流与并行采集器优化运行效率。"
description_en: "Announcement and advertising monitor for 272 finance data sources (198 apps, 35 institution sites, 20 media, 12 forums, 7 social channels): one-command full-market crawl (third-party sales + brokers + banks), unified ad-slot modeling, cross-institution ad-slot comparison with difference detection, carousel frame OCR, video poster extraction, competitor matrices, sentiment analysis, 14-section Word reports and public-opinion anomaly alerts. Built-in MCP server (14 tools, stdio works with zero extra deps); URL-level response cache, per-host rate limiting and parallel collectors."
description: >
  金融机构专属公告广告监控与分析（v11.0）。监控 **272 个数据源**（198 APP + 35 机构官网 + 20 财经媒体 + 12 财经论坛 + 7 自媒体）的广告投放、产品推荐与舆论信息，覆盖基金/银行/券商/保险/第三方销售/财富管理/期货/民营银行/媒体/论坛等类别。v11 新增全量机构一口令爬取（第三方销售+券商+六类银行）、五类素材归一化为广告位（AdSlot）、横向广告位多维度对比 / 差异识别 / 可视化。仅爬取非登录公开 Web/H5，不存储登录态与个人信息。
  三种广告形式：图片（轮播逐帧 OCR + 视觉校验；v10.1 全页背景图/伪元素/iframe/shadow DOM/canvas 连拍/dHash 去重；v10.4 srcset 高清候选 + CDN 缩放剥离 + avif 转 PNG）、文字（页面广告文案 + 意图分类）、视频（v10 poster+src 提取、海报帧下载、iframe 播放器；v10.3 --with-video 海报 OCR 填充摘要）。
  分析能力：多机构×多平台横向对比、同类别竞品对比矩阵、广告语 TF-cosine 相似度、多维投放强度排行榜、素材复用检测、媒体新闻稿曝光、论坛舆论情感分析、舆情异动预警（五规则环比）、**横向广告位对比**（覆盖度/投放量/强度/意图/主题多维对比 + 差异识别 + 柱状可视化）。Word 报告 **14 大板块**。
  运行能力：一次性 / 增量（--collect）/ 定时（--schedule，无 croniter 时走标准库 cron 兜底）/ 时间范围查询（--query --keyword）/ 定向搜索（--search）/ 广告图分享（--share）；3 步对话式向导交互。
  v11.0 新增：一键全量爬取核心机构（--preset full_market，第三方销售+券商+六类银行）；CLI 类别解析统一（--apps 第三方销售,券商,银行 现可用，修复此前 resolve_sources 不认旧类别的缺陷）；广告位结构化建模（AdSlot + ad_slots 表，五类素材归一化对齐）+ 横向广告位对比分析（ad_slot_comparator：矩阵/差异/可视化，Word 板块 14）；轮播帧 ad_score/ad_intent 回填（此前入库列有名无实）。
  v10.8 新增与修复：MCP 工具 10→14（补 query_window / diff_runs_summary / app_trend / competitor_trend）、stdio 纯标准库 JSON-RPC 兜底（不再强制 pip install mcp）、修 stdio 帧被 print 污染、修 source_health_summary 长期 import 不存在的函数、修 list_recent_runs 响应不可 JSON 序列化、必需依赖剔除零引用的 bs4/lxml、数据源计数改为注册表单一真源 source_stats() 并新增 selfcheck.py 对账闸。

  触发词：监控 APP 首页推荐 / 轮播广告监控 / APP 首页广告爬取 / 爬取轮播图 / 基金销售 APP 推荐 / 银行 APP 首页 / 券商 APP 推荐 / 保险 APP 首页 / 天天基金 / 蛋卷基金 / 京东金融 / 和讯 / 蚂蚁基金 / 小白套餐 / 对比趋势 / 金融 APP 广告采集 / 理财推荐监控 / 首页推荐产品 / 公告广告监控 / 机构官网监控 / 财经媒体新闻爬取 / 基金公司新闻稿 / 财经论坛舆论 / 股吧舆情 / 自媒体监控 / 视频广告监控 / 文字广告 / 广告投放对比 / 多机构对比 / 时间范围查询 / 舆情分析 / 情感分析 / 交互模式 / 对话式向导 / 竞品分析 / 投放强度 / 广告相似度 / 跨平台对比 / 视频海报 / 热度评分 / 源健康度 / 采集成功率 / 连续失败 / 降级源 / 广告强度趋势 / 代理爬取 / UA 轮换 / 广告图分享 / 分享包 / 分享图包 / HTML 画廊 / 分享卡片 / 导出广告图 / 高清广告图 / srcset 提取 / 定向搜索 / 站内搜索 / 机构曝光度 / 机构提及排行 / 热帖榜 / 舆情异动预警 / 负面预警 / 关键词过滤 / MCP 服务器 / Model Context Protocol / mcp_server / stdio / HTTP JSON-RPC / 工具注册 / 实体归因 MCP / 爬取性能 / 响应缓存 / 域名限流 / 并行采集 / 数据源扩展 / 272 数据源 / 198 APP / 文档对账 / selfcheck / 定时任务兜底 / cron 兜底 / 全量爬取 / 全量机构 / full_market / 第三方销售机构全量 / 券商全量 / 银行全量 / 广告位 / 广告位对比 / 横向广告位 / 广告位矩阵 / 广告位差异 / 广告位可视化 / AdSlot / ad_slot_comparator / 广告位归一化 / 多来源整合。
allowed-tools: Read, Write, Bash, WebFetch, AskUserQuestion
---

# 金融机构公告广告监控与分析（v11.0）

## 总览

面向金融从业者/竞品分析师/合规审计，监控中国 **272 个数据源**的公告广告与舆论
（计数来自注册表单一真源 `app_registry.source_stats()`，勿手改；跑 `python scripts/selfcheck.py` 对账）：
- **198 家金融 APP 首页**：推荐产品清单 + 轮播广告图逐帧（OCR/视觉提取广告语）
- **机构官网**（website，35 家）：banner 广告图 + 文字广告 + 产品 + 公告/资讯页
- **财经媒体**（media，20 家）：权威媒体/门户上各家基金公司的新闻稿件
- **财经论坛**（forum，12 家）：股吧/基金吧/雪球/知乎的舆论帖子 + 热度
- **自媒体**（social，7 个）：公开可爬部分（B站/美篇）+ 登录墙手动补充

三种广告形式：**图片**（轮播逐帧）、**文字**（页面广告文案）、**视频**（轻量实装：
`<video poster>` + src + iframe 播放器定位 + 海报帧下载后 OCR；完整"下载→抽帧→ASR"
链路未实装，见"已知边界"）。

通过 Playwright 模拟浏览器访问公开 Web/H5（**无需登录**），最终生成一份嵌入思源字体的 Word 报告。

**适用场景**：
- 竞品监测：跟踪同类机构（银行/券商/基金）的推广策略和新品节奏
- 广告投放对比：横向对比各机构广告投放量、各平台活跃度
- 媒体舆情：基金公司新闻曝光量、论坛舆论热点、情感倾向
- 趋势追踪：隔周/隔月重跑，看广告语、产品、新闻、帖子变化
- 合规审计：收集非登录公开页面的展示信息作为证据

**不适用**：
- 需要登录才能看的个人化内容（资产/持仓/交易记录）
- 强反爬+登录墙的自媒体（微信/抖音/快手/小红书/视频号），标注 `none` 并给出手动补充指引

---

## 当前能力

### 采集侧
- **五类数据源**：APP / 机构官网 / 财经媒体 / 财经论坛 / 自媒体，由 `collector.py` 统一分派
- **轮播图逐帧**：swiper 指示器与左右箭头点击、canvas 连拍、iframe / shadow DOM / 伪元素 /
  全页背景图盲区、`srcset` 高清候选与 CDN 缩放参数剥离、dHash 感知哈希内容去重
- **其他素材**：文字广告、页面模块（导航/卡片/活动入口）、产品清单（含收益率与风险等级正则提取）、
  视频 `poster` + src + iframe 播放器定位与海报帧下载
- **定向搜索**：`--search` 走各源 `search_url` 模板做站内搜索采集
- **反爬降级链**：UA 指纹池轮换 → stealth → 资源拦截 → 反爬检测 → 退避重试 → 降级标注；`--proxy` 挂代理
- **运行效率**：URL 响应缓存 + 域名滑动窗口限流 + 同类源并行采集（≤2 worker）+ 单源软超时

### 分析与产出
- **14 大板块 Word 报告**（嵌入思源字体，对方打开不缺字）
- **竞品对比**：四维加权投放强度、同类别矩阵、跨平台对比、TF-cosine 广告语相似度、
  素材复用检测、强度多期趋势
- **横向广告位对比（v11）**：五类素材（轮播/文字/视频/产品/入口）归一化为 `AdSlot`，
  按「位类型 + 归一化位置」跨机构对齐；覆盖度/投放量/强度/意图/主题五维对比，
  自动识别独占位、投放量差、强度差、意图分歧、主题分歧，并给出可比性提示与柱状图
- **舆情**：情感词典（200+ 金融词 + 否定词翻转）+ 可选模型、热帖榜、机构实体归因曝光榜、
  五规则异动预警
- **多时点对比**：21 类变化 diff + N-run 趋势序列（帧数/产品数/主题热度环比）
- **广告图分享**：`--share` 产出 ZIP 图包 + 自包含 HTML 画廊 + 单图分享卡片
- **MCP 服务器**：14 个只读工具，stdio / HTTP 双通道（见「MCP 集成」）

历史逐版能力对照表（v9.1 / v10.0 / v10.1 各修了哪些盲区与瓶颈）已归档到
[references/changelog.md](references/changelog.md)。

### 📊 14 大板块 Word 报告

| 板块 | 内容 | 适用对象 |
|------|------|---------|
| ① Banner 汇总清单 | 跨 APP/官网全部轮播帧缩略图 + 广告语 + 跳转链接 | 整体速览 |
| ② 页面模块 | 导航 / 卡片 / 活动入口汇总 | 运营参考 |
| ③ 元信息 + 整页截图 | 采集时间 / 数据源列表 / 成功率统计 + 首页截图 | 合规留痕 |
| ④ 多时点对比趋势 | diff 文字摘要 + matplotlib 折线图（21 类变化，含新闻/帖子/广告） | 趋势追踪 |
| ⑤ 自动点评 | 统计型 + 趋势型 + 跨源对比 + 舆情热点 + 情感分析 + 可选 LLM | 决策参考 |
| ⑥ 媒体新闻监测 | 跨源新闻表格 + 各机构报道量排行 | 媒体监控 |
| ⑦ 舆论监控 | 情感分布 + 舆情热点 + 热帖榜 | 舆情分析 |
| ⑧ 文字广告汇总 | 跨源文字广告表格 | 广告监控 |
| ⑨ 视频广告 | 视频列表 + 海报帧 + OCR 摘要 | 视频广告 |
| ⑩ 跨源横向对比 | 机构×平台投放量/新闻量矩阵 | 竞品分析 |
| ⑪ 竞品投放对比 | 强度 TOP10 柱状图 + 品类矩阵 + 相似对 + 素材复用（含 11.6 强度多期趋势） | 竞品分析 |
| ⑫ 源健康度与采集质量 | 成功率 / 错误类型分布 / 连续失败降级源 / 处置建议 | 运维与质保 |
| ⑬ 舆情异动预警 | 五规则环比预警（负面舆情 / 热帖激增 / 投放激增 / 降级源 / 主题漂移 / 竞品激增） | 合规与风控 |
| ⑭ 广告位横向对比分析 | 广告位×机构矩阵、投放量/强度/意图/主题多维对比、差异识别、TOP8×TOP5 分组柱状图、可比性提示 | 广告位运营与竞品对比 |

> 板块 ⑫⑬ 与 11.6 依赖历史数据，首次采集或数据不足时自动跳过，不产生空壳章节；板块 ⑭ 在无可比广告位时自动跳过。

### 🤖 自动点评引擎（commentary_engine.py + v9.1 competitor_comparator.py）

- **统计型**（默认开启，无依赖）：同类别横向对比、OCR 关键词聚类（10 大推广主题）、产品类型分布
- **趋势型**（自动开启）：基于 diff 数据归纳（变化最频繁 APP、营销节奏判断）
- **竞品对比型**（v9.1 新增）：同类别对比矩阵、跨平台投放对比、广告语相似度、投放强度榜
- **LLM 点评**（`--with-llm-comment` 启用，需 VISION_API_KEY）：整页一句话点评；未配 key 自动降级

### 🛠️ 工程能力

- **APP 名单 198 家 / 14 类别**：第三方销售/基金销售/互联网理财/互联网保险/财富管理/券商/保险/期货/国有大行/股份制/政策性银行/城商行/农商行/民营银行（另有官网 35 / 媒体 20 / 论坛 12 / 自媒体 7）
- **小白友好**：`--preset beginner` 一键跑 8 家 + `python scripts/setup.py` 自动装齐依赖（pip / Chromium / Tesseract / 字体 / OCR 语言包）+ `--guide` 5 分钟上手
- **增量采集**：SQLite 持久化 + 多时点 diff（21 类变化：轮播帧增删 / 广告语变化 / 产品增删 / **页面模块增删改** / 新闻帖子广告视频）+ 趋势图
- **真定时任务**（`--schedule "0 9 * * 1"`）：指数退避 + 健康探活 + 死信保护；装了 croniter 用 croniter，没装退回 `cron_fallback.py` 的纯标准库五段解析（`*/5`、区间、列表、步长、月份/星期名都支持）
- **反爬 6 级降级链**：UA 伪装 → stealth → 资源拦截 → 反爬关键词检测 → 退避重试 → 降级标注
- **合规边界**：仅爬非登录公开 Web 页；不破解验证码；不存登录态/个人信息

完整清单：`python scripts/run.py --list-apps`（秒回，不触发依赖安装）

## 五分钟上手（小白必看）

```bash
# 1. 第一次跑：自动装齐所有依赖 + 跑小白套餐（8 家基金销售类APP）
python scripts/run.py --preset beginner

# 2. 查看上手向导
python scripts/run.py --guide

# 3. 列出全部APP
python scripts/run.py --list-apps
```

**会自动发生的事：**
1. 检测 pip 依赖 → 缺哪个装哪个
2. 下载 Playwright 浏览器内核（约 150MB）
3. 检测 Tesseract 文字识别工具 → 缺则尝试 winget/choco 自动装
4. 下载思源字体到 `assets/fonts/`
5. 下载OCR中文语言包到 `assets/tessdata/`
6. 跑 8 家APP：天天基金、京东金融、蚂蚁财富、和讯、蛋卷基金、雪球、东方财富、同花顺
7. 出 1 份嵌入思源的 Word 报告（约 1-3 MB）

**如果中途出错：** 错误会用中文告诉你为什么以及下一步该做什么，不用看堆栈。

## 步骤 1：检测运行环境（可选）

```
!python "scripts/run.py" --check-env
```

**如果跳过上一步就开跑，run.py 会自动检测并补齐所有依赖。**

## 步骤 2：选择监控范围

**5 种方式（v8 多数据源）：**
- **预设套餐（小白友好）**：`--preset beginner`（8 家）/ `--preset fund_sales`（基金销售类）/ `--preset third_party`（第三方销售类）/ `--preset full_market`（全量机构：第三方销售+券商+六类银行，131 家，按注册表实数取）
- **指定数据源（中文名、简称、英文标识）**：`--apps "天天基金,京东金融,和讯"` / `--apps "招行,工行,农行"`
- **按类别（v11 修复：CLI 旧类别现可用）**：`--apps 基金销售` / `--apps 第三方销售` / `--apps 券商` / `--apps 银行`（含六类银行共 80 家）
- **多类别全量组合**：`--apps "第三方销售,券商,银行"`（131 家核心机构一次性全量爬取）或 `--preset full_market`
- **v8 新增类别**：`--apps 财经媒体`（媒体）/ `--apps 财经论坛`（论坛）/ `--apps 基金公司`（官网）/ `--apps 自媒体` / `--apps 官网`
- **全部**：`--apps all`（272 个数据源；一轮耗时以小时计，建议按类别分批）

## 步骤 3：执行爬取与提取

**一次性跑（默认）：**
```
!python "scripts/run.py" --apps "{用户指定的范围}" --output "公告广告监控报告_{日期}"
```

**增量跑（写数据库，第二次跑能看差异）：**
```
!python "scripts/run.py" --collect --apps "{范围}" --db data/monitor.db
```

**带视觉模型（OCR 看不懂的字自动调AI）：**
```
!python "scripts/run.py" --apps "{范围}" --with-vision
```

**时间范围查询（--query，读数据库不爬取）：**
```
!python "scripts/run.py" --query --since "2026-08-01" --until "2026-08-31" --db data/monitor.db
```

**定向搜索（v10.5：按关键词在媒体/论坛/自媒体站内检索并入库）：**
```
!python "scripts/run.py" --search "招商银行"
# 搜完用 --query 深度分析（关键词过滤 + 机构曝光榜 + 热帖榜 + 情感分布）
!python "scripts/run.py" --query --keyword "招商银行"
```

**视频广告深度采集（需 yt-dlp/ffmpeg 可选）：**
```
!python "scripts/run.py" --apps "{范围}" --with-video
```

**广告图分享包（v10.4：跑完后生成可直接分享的产物）：**
```
!python "scripts/run.py" --apps "{范围}" --share                       # 默认 ZIP 图包 + HTML 画廊
!python "scripts/run.py" --apps "{范围}" --share --share-format all    # 再加单图分享卡片
!python "scripts/run.py" --apps "{范围}" --share --share-format card   # 只要单图卡片
```
产物落在 `data/share/`：ZIP（按 APP 分目录 + manifest.json + index.csv）、自包含 HTML 画廊（单文件可直接发微信/钉钉/邮件）、单图卡片（广告图+来源/广告语信息栏）。

**模型级文本/情感分析（需 VISION_API_KEY，无 key 自动降级词典）：**
```
!python "scripts/run.py" --apps "{范围}" --with-llm-analysis
```

**参数默认值（小白可全部省略）：**
| 参数 | 默认值 | 说明 |
|------|--------|------|
| `--apps` | （无） | 必须指定；或用 `--preset beginner` |
| `--preset` | （无） | 小白套餐；`full_market`=全量核心机构（第三方销售+券商+六类银行） |
| `--source-type` | （不加） | 数据源过滤：app/website/media/forum/social |
| `--since / --until` | （不加） | 时间范围（`YYYY-MM-DD` 或 `YYYY-MM-DD HH:MM`） |
| `--query` | （不加） | 时间范围查询模式（读库出报告，配合 --since/--until） |
| `--keyword` | （不加） | v10.5：--query 模式关键词过滤（标题/正文命中才计入分析） |
| `--search` | （不加） | v10.5：定向搜索模式（关键词站内搜索 → 入库，如 `--search 招商银行`） |
| `--no-headless` | （不加） | 默认无头模式；调试时加此参数显示浏览器 |
| `--output` | 自动生成 | 输出文件名（不含扩展名） |
| `--collect` | （不加） | 增量模式（写数据库 + 后续可对比） |
| `--db` | data/monitor.db | 数据库路径 |
| `--with-vision` | （不加） | 低置信度OCR帧自动调视觉模型 |
| `--with-video` | （不加） | 视频广告增强：视频海报帧 OCR 提取广告语（v10.3 实装；完整下载→抽帧→ASR 仍规划中） |
| `--with-llm-analysis` | （不加） | 文本/情感分析启用模型级（无 key 降级词典） |
| `--share` | （不加） | v10.4：跑完后生成广告图分享包 |
| `--share-format` | zip,html | v10.4：分享格式 zip/html/card 逗号组合或 all |
| `--strict` | （不加） | 严格模式：任何环境缺失都抛错（持续集成用） |

**流程说明（脚本内部自动完成）：**
1. 按 source_type 分派：app→scraper、website→官网深爬、media→新闻、forum→帖子、social→自媒体公开部分
2. 提取各自内容（产品/轮播/文字广告/新闻/帖子/视频），产出归一化结果
3. OCR（Tesseract 中文简体 + 英文）提取图片广告语；低置信度帧调视觉模型校验
4. 视频广告（`--with-video`）：定位 `<video>` 的 poster/src 与 iframe 播放器 → 下载海报帧 → OCR 填摘要；完整"下载→抽帧→ASR"链路未实装（见「已知边界」）
5. 文本/情感分析（词典级兜底，可选模型级）
6. 增量模式：写数据库 + 计算与上次的差异（21 类变化：帧/产品/模块/新闻/帖子/文字广告/视频）
7. 生成汇总 Word（13 板块）+ 嵌入思源字体

## 步骤 4：定时监控（可选）

```
!python "scripts/run.py" --schedule "0 9 * * 1" --apps all
```

**特性：**
- 真定时（基于定时表达式库，不是循环等待）
- 指数退避（失败 1分钟 → 2分钟 → 4分钟 → ... 上限 60分钟）
- 健康探活（`data/scheduler_logs/health.json`）
- 死信保护（连续失败 10 次自动停服）
- 可优雅停止

**常用定时表达式：**
| 表达式 | 含义 |
|--------|------|
| `0 9 * * *` | 每天 9:00 |
| `0 9 * * 1` | 每周一 9:00 |
| `0 */6 * * *` | 每 6 小时 |
| `0 9 1 * *` | 每月 1 号 9:00 |

## 步骤 5：输出结果

向用户报告：
1. **Word 报告路径**：`data/output/APP首页监控报告_YYYYMMDD_HHMMSS.docx`
2. **数据库（增量模式）**：`data/monitor.db`
3. **爬取统计**：成功数 / 总数、推荐产品数、轮播广告帧数
4. **截图目录**：`data/screenshots/`
5. **轮播图目录**：`data/carousel_images/{APP名}/`
6. **分享产物（--share）**：`data/share/`（ZIP 图包 / HTML 画廊 / 单图卡片）
7. **可爬性说明**：蚂蚁财富不可爬（无公开网页版首页，Word 中有手动截图补充指引）；部分APP降级处理说明

### 注意事项
- 仅爬取非登录公开网页页面，不破解验证码，不存储登录态或个人敏感信息
- 蚂蚁财富无公开网页版首页，自动跑手动指引占位节（可手动截图后放入 `data/carousel_images/蚂蚁财富/` 重新生成报告）
- 视觉模型校验为可选（需配置视觉模型接口密钥），缺失时降级为纯OCR
- 部分APP（工行基金、保险需登录；建行、交行轮播纯图片）会降级处理并在报告中标注
- 各APP的页面元素选择器基于调研初步配置，实际页面结构变化时可能需调试 `scripts/app_registry.py`

## MCP 集成

`scripts/mcp_server.py` 把只读能力（数据源/环境/历史库分析）暴露成 MCP 工具，
供标准 MCP 客户端调用。**不启动浏览器**——实际采集仍走 `run.py`。

```bash
python scripts/mcp_server.py --test                # 自检：列工具 + 试调，不启服务
python scripts/mcp_server.py                       # 默认 HTTP，127.0.0.1:8765
python scripts/mcp_server.py --transport stdio     # 零依赖可跑（内置标准库 JSON-RPC）
python scripts/mcp_server.py --transport http --port 8765
```

stdio 优先用官方 SDK（`pip install mcp`），未安装时自动改用内置的行分隔
JSON-RPC 2.0 实现（initialize / ping / tools/list / tools/call），因此两种方式
都不需要额外依赖。**任何工具调用产生的告警文本都被强制改道 stderr**，
不会撕坏 stdout 上的协议帧。

14 个工具：

| 工具 | 用途 | 需要数据库 |
|------|------|-----------|
| `list_sources` | 按类型/类别/可爬性/关键词列源 | 否 |
| `get_source_config` | 单源完整配置（URL/选择器/策略） | 否 |
| `resolve_apps` | 解析用户输入（中文名/key/类别/"all"） | 否 |
| `check_env` | 环境检测（Python/Chromium/字体/OCR/密钥） | 否 |
| `preview_scope` | 预览监控范围 + 估算耗时 | 否 |
| `list_presets` | 预设套餐（beginner/fund_sales/third_party/internet_finance/full_market） | 否 |
| `list_search_sources` | 支持定向搜索的源（带 search_url 模板） | 否 |
| `attribute_orgs` | 文本做金融机构实体归因 | 否 |
| `list_recent_runs` | 最近 N 次 run | 是 |
| `source_health_summary` | 源健康度（成功率/降级源/建议） | 是 |
| `query_window` | 时间窗深度分析（同 `--query`：曝光榜/热帖榜/情感/按源聚合） | 是 |
| `diff_runs_summary` | 两次 run 的差异明细与类型计数 | 是 |
| `app_trend` | 单源最近 N 次 run 的帧数/产品/主题趋势 | 是 |
| `competitor_trend` | 各源四维广告强度多期趋势与升降榜 | 是 |

HTTP 端点：`GET /health`、`GET /tools/list`、`POST /tools/call`（`{name, arguments}`）。

## 已知边界（勿对外承诺）

- **视频广告**：只到"海报帧 + OCR 摘要"。`yt-dlp 下载 → ffmpeg/opencv 抽帧 → whisper ASR`
  的完整链路从未接进主流程（v9 删掉了占位的 `video_extractor.py`），
  `--with-video` 的 help 文本已与此对齐。
- **登录墙自媒体**（微信/抖音/快手/小红书/视频号）标注 `scrapable=none`，
  只在 Word 里给手动补充指引，不做任何绕过。
- **选择器时效**：页面改版会让 partial 源的轮播/产品提取降级；
  排查入口是 `--check-env`、板块 ⑫ 源健康度与 `references/app_selectors.md`。

## 交付与对账（改完必跑）

```bash
python scripts/selfcheck.py                 # 文档↔代码一致性对账（版本号/计数/CLI/MCP/依赖/缓存）
python scripts/cleanup_cache.py             # 清 __pycache__ / .pyc
python scripts/package_build.py             # 先跑对账闸，再校验体积与文件数
python scripts/package_build.py --build     # 出 ../app-home-monitor.zip（源码树上一级）
```

`selfcheck.py` 的 9 项检查会拦下这几类反复出现的问题：文档里的数据源数量与注册表
不符、Word 板块数/变化类型数/MCP 工具数与代码不符、CLI flag 文档写了代码里没有、
requirements.txt 与 deps.py 不同步或含无法被 pip 解析的行、各处版本号不一致、
源码树残留缓存或二进制文件、agents/openai.yaml 计数过期。任一失败即退出码 1，
`package_build.py` 也随之不通过（应急时可 `--skip-selfcheck` 跳过，日常勿加）。

文档里的数字应当来自代码，而不是手打进来的：数据源计数问
`app_registry.source_stats()`，Word 板块数问 `word_exporter.SECTION_COUNT`，
MCP 工具数问 `mcp_server.TOOLS_REGISTRY`，测试数量以 pytest 实跑为准。

## 安装指引（已自动化，无需手动）

```bash
# 自动检测 + 补齐所有依赖（pip 依赖、浏览器内核、文字识别工具、字体、语言包）
python scripts/setup.py
# 或：跑任意 run.py 命令时自动调用
```

**v7.4 缓存防御（上传/分发前必跑）**：
```bash
# 清理 __pycache__/*.pyc（部分同步工具按扩展名拒收 .pyc 二进制）
python scripts/cleanup_cache.py
```
- `scripts/run.py` / `scripts/setup.py` 顶部已设 `sys.dont_write_bytecode = True`，运行时不生成 .pyc
- `conftest.py` 已让 pytest 不生成源码 .pyc（仅 pytest 自身的 conftest.pyc 仍会生成）
- 上传/分发前跑一遍 `cleanup_cache.py` 即可彻底干净

**如果自动装失败（winget 不可用 / 无管理员）：**
- Tesseract 手动安装：https://github.com/UB-Mannheim/tesseract/wiki （勾选简体中文）
- 字体手动：从 https://github.com/adobe-fonts/source-han-sans/releases 下载 4 个 OTF 字体放到 `assets/fonts/`
- 设置 `TESSERACT_CMD=<tesseract.exe路径>` 环境变量

**视觉模型接口（可选）：**
```
set VISION_API_KEY=<你的接口密钥>
set VISION_API_BASE=https://open.bigmodel.cn/api/paas/v4
set VISION_MODEL=glm-4v
```

## 小白词典（10 行速查）

- **轮播图**：APP 首页顶部那张会自己滚动切换的大广告图；本工具把每一帧都抓下来
- **轮播**：上面的轮播图通常 3-5 张为一组，按时间自动切换，叫"轮播图组"
- **OCR**：把图片里的中文读成文字的技术（这里用 Tesseract）；读不准的字会再请AI看一眼
- **视觉模型**：能"看图说话"的AI（这里默认GLM-4V），作为OCR的兜底
- **字体嵌入**：把字体文件塞进Word文档里，对方打开不会缺字体（思源黑体、思源宋体）
- **浏览器身份标识**：浏览器身份证，决定你看到的是移动H5还是电脑网页版
- **隐身模式**：反反爬技术，让网站尽量看不出我们是机器人
- **降级**：某一步失败时自动改用更简单但更稳的方式（如截屏代替页面元素解析）
- **对比差异**：两次抓取之间"什么变了"，是第 4 板块（对比趋势）的核心
- **定时表达式**：定时任务的写法，如 `"0 9 * * 1"` 等于每周一早上 9 点

## 参考文件

- `references/scrapability_report.md` -- 可爬性调研报告（首批 15 家深度调研，其余按类别模板推断；何时查看：了解各APP可爬性依据）
- `references/app_selectors.md` -- 各APP页面元素选择器配置说明（何时查看：选择器失效需调试时）
- `references/word_font_embedding.md` -- OOXML字体嵌入技术说明（何时查看：字体嵌入相关问题）
- `scripts/app_registry.py` -- 数据源配置表 + `source_stats()` 计数唯一真源（何时查看：增减数据源或调整网址、选择器时；文档要写多少个源一律从这里取）
- `scripts/deps.py` -- 依赖清单唯一真源（何时查看：增减 pip 依赖时；必需 vs 可选分开）
- `scripts/storage.py` -- SQLite 增量存储（何时查看：差异算法、调数据库时）
- `scripts/diff_engine.py` -- 多次爬取对比算法 + `CHANGE_TYPE_CN` 变化类型中文名真源（何时查看：自定义对比类型时）
- `scripts/_auto_install.py` -- 首次运行自动安装逻辑（何时查看：自定义安装项时）
- `scripts/setup.py` -- 一键环境准备（何时查看：手动安装时）
- `scripts/cleanup_cache.py` -- 清理 __pycache__/*.pyc（何时查看：上传/分发前必跑）
- `conftest.py` -- pytest 全局配置（禁用 .pyc 生成）
- `scripts/run.py --check-env` -- 环境检测（何时查看：排查依赖问题时）
- `scripts/registry_websites.py` / `registry_media.py` / `registry_forums.py` / `registry_social.py` -- v8 多数据源注册表（何时查看：增减官网/媒体/论坛/自媒体源时）
- `scripts/collector.py` -- v8 多数据源统一分派入口（何时查看：新增 source_type 时）
- `scripts/ad_slot_extractor.py` -- v11 广告位归一化（五类素材→AdSlot，位置别名映射+强度/意图回填）（何时查看：调整广告位分类或新增素材类型时）
- `scripts/ad_slot_comparator.py` -- v11 横向广告位对比（矩阵/差异识别/可比性提示，纯函数）（何时查看：调整对比维度或差异规则时）
- `scripts/share_exporter.py` -- v10.4 广告图分享导出（ZIP/HTML 画廊/单图卡片）（何时查看：定制分享产物格式时）
- `scripts/search_collector.py` -- v10.5 定向搜索采集器（复活 search_url 模板，--search 模式）（何时查看：扩展可搜索源时）
- `scripts/entity_attribution.py` -- v10.5 机构实体归因词典（别名→标准名，最长优先+区间掩码）（何时查看：扩充机构别名词典时）
- `scripts/alert_engine.py` -- v10.5 舆情异动预警引擎（五规则纯函数，对比上期快照）（何时查看：调预警阈值时）
- `scripts/news_collector.py` / `forum_collector.py` / `website_collector.py` / `social_collector.py` -- v8 各数据源采集器（何时查看：某类源爬取异常时）
- `scripts/text_analysis.py` -- v8 文本/情感分析（词典+模型两级）（何时查看：情感分析调优时）
- `scripts/query_engine.py` -- v8 时间范围查询（--query 模式；v10.5 深度分析）（何时查看：窗口报告定制时）
- `scripts/mcp_server.py` -- MCP 服务器（14 只读工具；stdio 内置标准库 JSON-RPC 兜底；`call_tool` 外层统一把 stdout 改道 stderr 防污染协议帧）
- `scripts/cron_fallback.py` -- 纯标准库五段 cron 解析（croniter 缺失时的定时兜底，Vixie 的 dom/dow「或」语义）
- `scripts/scraper_cache.py` -- URL 响应缓存 + 域名滑动窗口限流 + 并行采集封装（何时查看：调限速/缓存 TTL/并发度）
- `scripts/selfcheck.py` -- 文档↔代码一致性对账闸（何时查看：改完数据源/CLI/MCP/依赖/版本后必跑）
- `scripts/package_build.py` -- 交付体积与文件数校验 + `--build` 出 zip
- `references/changelog.md` -- v7.3→v10.8 逐版升级记录归档（何时查看：追溯某能力是哪版引入、修过哪些坑）
- `references/dev_reports/` -- v10.2/v10.3/v10.5 三轮升级的验证报告（何时查看：想知道某个设计当初是为补哪个断点）
- `tests/` -- 单元测试（用例数以 `py -m pytest tests/ -q` 实跑为准，勿在文档里写死）

---

## 版本要点

**v11.0（2026-12-11）—— 全量爬取 + 广告位横向对比**

1. **全量机构爬取**：修复 `resolve_sources()` 不认旧类别的缺陷（`--apps 第三方销售` / `券商` / `银行` 此前返回空集），统一类别/简称解析到 `resolve_apps()` 单一真源；新增 `--preset full_market`（第三方销售+券商+六类银行，131 家按注册表实数取）。
2. **广告位统一建模**：新增 `AdSlot`（slot_id=源|位类型|归一化位置|页序），把轮播帧/文字广告/视频/产品/页面入口五类素材归一到可比广告位；`ScrapeResult.slots` + SQLite `ad_slots` 表落库；轮播帧 `ad_score/ad_intent` 首次真正回填。
3. **横向广告位对比**：新增 `ad_slot_comparator.py`，输出广告位×机构矩阵、覆盖度/投放量/强度/意图/主题多维指标、差异识别（独占位/量差/强度差/意图分歧/主题分歧/覆盖率差）、可比性提示；Word 板块 14 含矩阵表、差异表、TOP8×TOP5 分组柱状图。

**v10.8（2026-10-15）—— 从"能跑"到"文档说的和代码做的一致"**

修的真实缺陷：
- `scripts/requirements.txt` 结尾混进两行工具调用残留标签（`</content>` / `</invoke>`），
  `pip install -r` 直接报 Invalid Requirement —— 而 `errors.py` 的人话指引正是让用户去跑这条命令
- MCP stdio 通道会被 `app_registry` 的未识别项告警 `print` 撕坏 JSON-RPC 帧 —— 告警改道 stderr，
  并在 `call_tool` 外层加统一 stdout 护栏
- `source_health_summary` 自 v10.7 起就 import 一个不存在的函数
  （`crawl_health.build_source_health_from_storage`），调用必失败并被 fail-open 吞成
  `HEALTH_SUMMARY_FAILED`；测试全绿是因为没人断言过它 —— 补上纯历史视角的实现
- `list_recent_runs` 把 `RunRecord` dataclass 直接塞进响应，`json.dumps` 必抛 TypeError；
  `preview_scope` 按 dict 取 `runs[0]["timestamp"]`（字段其实叫 `ts`）导致 `latest_run_time` 永远是 None
- OCR 依赖检查排在路径检查之前：文件不存在时报的是"pytesseract 未安装"，把用户引去装包
- 定时任务硬依赖 croniter：无 pip 环境的机器 `--schedule` 完全不可用 —— 新增 `cron_fallback.py`，
  croniter 降为可选
- `bs4` / `lxml` 挂在 REQUIRED_DEPS 但全代码库零 import：`--check-env --strict` 误报 + 白装二进制轮子；
  同时 `numpy`（OCR 预处理实际在用）与 `mcp` 反而没声明

新增：
- MCP 工具 10 → **14**：`query_window` / `diff_runs_summary` / `app_trend` / `competitor_trend`
  （复用已测的 query_engine / diff_engine / competitor_comparator，只读数据库，不启动浏览器）
- `--transport stdio` **零依赖可用**：内置行分隔 JSON-RPC 2.0 实现，装了 mcp SDK 则优先用 SDK
- `app_registry.source_stats()` 成为数据源计数唯一真源；`scripts/selfcheck.py` 成为文档↔代码对账闸
- 数据源计数纠偏：文档此前同时存在 151 / 200 / 210 / 274 四个口径，实际为
  **272 个（198 APP + 35 官网 + 20 媒体 + 12 论坛 + 7 自媒体）**

交付瘦身：SKILL.md 从 1263 行压到本体量，逐版升级记录迁至 `references/changelog.md`。

更早版本（v7.3 → v10.8）的完整记录见 [references/changelog.md](references/changelog.md)。
