# app-home-monitor

<a id="top"></a>

![封面：金融广告 全域监控 — Finance Ad & Announcement Monitor](assets/cover.png)

> **中文** · 金融机构广告监控：272 个数据源（APP / 官网 / 媒体 / 论坛），轮播 OCR、情感分析与横向对比，14 板块 Word 报告
>
> **English** · Finance ad and announcement monitor: 272 sources (apps, sites, media, forums), carousel OCR, sentiment analysis, cross-institution matrices, 14-section Word reports

**Start here / 从这里开始** · [⚡ Quickstart / 30 秒上手](#quickstart) · [English](#english) · [Download ZIP / 下载](https://github.com/xiaciyiding24/app-home-monitor/releases/latest/download/app-home-monitor.zip) · [All 29 Skills / 全部合集](https://github.com/xiaciyiding24/xiaciyiding24)

**中文** · [English](#english)

---

<!-- quickstart:start -->
## ⚡ 30 秒上手 · 30-second quickstart

**1. 让 Agent 自己装（推荐）**：把本仓库链接发给支持 `SKILL.md` 的 Agent（Claude Code / Codex / WorkBuddy 等），直接说：

> 帮我安装这个 Skill：https://github.com/xiaciyiding24/app-home-monitor。阅读 SKILL.md 后，用 app-home-monitor 看看我关注的机构最近 7 天的金融广告变化，并生成一份报告。

**Let your Agent install it (English)**: send this repo URL to a `SKILL.md`-compatible Agent and say:

> Install this skill: https://github.com/xiaciyiding24/app-home-monitor. Read SKILL.md and help me with my first task.

**2. 下载 ZIP / Download ZIP**

[![Download ZIP](https://img.shields.io/badge/Download_ZIP-2ea44f?style=for-the-badge&logo=github&logoColor=white)](https://github.com/xiaciyiding24/app-home-monitor/releases/latest/download/app-home-monitor.zip) [![All 29 Skills](https://img.shields.io/badge/All_29_Skills-0969da?style=for-the-badge&logo=github&logoColor=white)](https://github.com/xiaciyiding24/xiaciyiding24)

⭐ [喜欢就点个 Star / Star this repo](https://github.com/xiaciyiding24/app-home-monitor/stargazers) — 你的 Star 会帮助更多人发现这个 Skill。/ Your star helps more people discover it.

解压后，把仓库根目录（`SKILL.md` 所在处）放进 Agent 的 Skills 目录；也可以从命令行安装：

```bash
# 一条命令安装（推荐，自动识别 SKILL.md）/ one-command install via skills CLI
npx skills@latest add xiaciyiding24/app-home-monitor
# 或者 / or clone the repo
git clone https://github.com/xiaciyiding24/app-home-monitor.git
```

**English**: unzip the download and put the repository root (where `SKILL.md` lives) into your Agent’s skills directory, or run the git clone command above.

**环境 / Requires**：Python · 272 public data sources · [完整说明 / Docs ↓](#english) · [回到顶部 / Top ↑](#top)
<!-- quickstart:end -->

---
金融机构专属公告广告监控与分析（v11.0）。监控 **272 个数据源**的广告投放、产品推荐与舆论信息，覆盖基金/银行/券商/保险/第三方销售/财富管理/期货等类别。

## 数据源（272 个）

- 198 个 APP
- 35 个机构官网
- 20 个财经媒体
- 12 个财经论坛
- 7 个自媒体

仅爬取非登录公开 Web/H5，不存储登录态与个人信息。

## 三类素材采集

| 形式 | 能力 |
|---|---|
| 图片 | 轮播逐帧 OCR + 视觉校验；srcset 高清候选、CDN 缩放剥离、avif 转 PNG、dHash 去重 |
| 文字 | 页面广告文案 + 意图分类 |
| 视频 | poster+src 提取、海报帧下载、iframe 播放器 |

## 分析能力

- 多机构 × 多平台横向对比、同类别竞品对比矩阵
- 广告语 TF-cosine 相似度、素材复用检测
- 投放强度排行榜、媒体新闻稿曝光
- 论坛舆论情感分析、舆情异动预警（五规则环比）
- 横向广告位对比（覆盖度/投放量/强度/意图/主题 + 差异识别 + 柱状可视化）

输出 **14 大板块 Word 报告**。

## 目录结构

```
scripts/      # 采集与分析脚本
references/   # 数据源清单与分析方法论
tests/        # 36 个测试用例
```



## 使用边界 / Usage boundaries

- **中文**：请先阅读 `SKILL.md` 与仓库内的 `references/`；核验输入、来源、假设与输出，再用于实际决策。涉及外部发送、提交、付款、投资或隐私数据时，最终操作由用户确认。
- **English**: Read `SKILL.md` and the repository references first. Verify inputs, sources, assumptions and outputs before acting. For external messages, submissions, payments, investments or private data, the user should make the final decision.

## License

MIT License © 2026 xiaciyiding24 · 可自由使用、复制、修改、合并、发布、分发、再许可及销售，须保留版权与许可声明。见 [LICENSE](LICENSE)。
## English

**Financial-industry ad & announcement monitor (v11.0).** Watches 272 sources (198 apps + 35 institution sites + 20 financial media + 12 forums + 7 self-media) for ad placements, product recommendations and opinion signals across funds, banking, securities, insurance and wealth management. OCR (carousel frame-by-frame), text-intent classification and video poster extraction feed cross-institution comparison matrices, ad-copy similarity, reuse detection, sentiment & anomaly alerts, and a 14-section Word report. Public non-login pages only — no stored credentials or personal data.

<p align="right"><sub><a href="#top">↑ 中文 / Back to top</a></sub></p>
