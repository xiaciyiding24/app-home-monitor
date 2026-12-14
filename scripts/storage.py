# -*- coding: utf-8 -*-
"""
storage.py - Sqlite 存储（增量采集 + diff 基础）

数据模型：
- runs        每次爬取任务
- frames      每次爬取抓到的轮播帧
- products    每次爬取抓到的推荐产品
- page_modules 每次爬取抓到的页面模块（导航/卡片/活动入口）
- diffs       两次爬取之间的变化记录

约束：
- 单写多读：写入用 BEGIN IMMEDIATE 事务
- WAL 模式：允许并发读
- 索引：run_id+app_key、ts DESC
"""

from __future__ import annotations
import os
import re
import sqlite3
import json
import hashlib
import threading
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Optional, List, Dict, Any, Iterable

# v10.3 防御: SQL 拼接表名白名单（_columns/_query_range 共用）
_KNOWN_TABLES = frozenset({
    "runs", "frames", "products", "page_modules", "diffs",
    "news", "posts", "text_ads", "videos", "source_status", "ad_slots",
})


SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    apps_spec TEXT NOT NULL,
    word_path TEXT,
    success_count INTEGER DEFAULT 0,
    failure_count INTEGER DEFAULT 0,
    duration_sec REAL DEFAULT 0,
    note TEXT
);
CREATE INDEX IF NOT EXISTS idx_runs_ts ON runs(ts DESC);

CREATE TABLE IF NOT EXISTS frames (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id INTEGER NOT NULL,
    app_key TEXT NOT NULL,
    app_name TEXT NOT NULL,
    frame_index INTEGER NOT NULL,
    image_hash TEXT NOT NULL,
    image_path TEXT,
    image_url TEXT,            -- v10: 原始广告图 URL（此前入库即丢）
    ocr_text TEXT,
    ocr_confidence REAL DEFAULT 0,
    link_url TEXT,
    page_position TEXT,
    vision_slogan TEXT,
    ad_score INTEGER DEFAULT 0,   -- v10: 广告强度分（ad_fetcher_enhance）
    ad_intent TEXT DEFAULT '',    -- v10: 广告意图（拉新/促活/留存/挽回）
    FOREIGN KEY(run_id) REFERENCES runs(id)
);
CREATE INDEX IF NOT EXISTS idx_frames_run_app ON frames(run_id, app_key);
-- BUG FIX(v7.5-19): 曾有 idx_frames_app_slogan ON frames(app_key, ocr_text)。
-- ocr_text 是整条广告 OCR 全文（常 80-400 汉字），对它建索引每条要写 ~1KB 索引项，
-- 而全代码库没有任何查询用得上它 —— 纯粹是写放大 + DB 体积膨胀。改为只索引前 64 字，
-- 保留"按 app + 文案前缀查"的能力，成本降一个数量级。
CREATE INDEX IF NOT EXISTS idx_frames_app_slogan ON frames(app_key, substr(ocr_text, 1, 64));
CREATE INDEX IF NOT EXISTS idx_frames_hash ON frames(image_hash);

CREATE TABLE IF NOT EXISTS products (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id INTEGER NOT NULL,
    app_key TEXT NOT NULL,
    app_name TEXT NOT NULL,
    name TEXT NOT NULL,
    type TEXT,
    yield_rate TEXT,           -- v10: 收益率/业绩
    risk_level TEXT,           -- v10: 风险等级
    page_position TEXT,
    detail_url TEXT,
    FOREIGN KEY(run_id) REFERENCES runs(id)
);
CREATE INDEX IF NOT EXISTS idx_products_run_app ON products(run_id, app_key);

CREATE TABLE IF NOT EXISTS page_modules (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id INTEGER NOT NULL,
    app_key TEXT NOT NULL,
    kind TEXT NOT NULL,           -- nav / card / entry
    label TEXT NOT NULL,
    link_url TEXT,
    FOREIGN KEY(run_id) REFERENCES runs(id)
);
CREATE INDEX IF NOT EXISTS idx_modules_run_app ON page_modules(run_id, app_key);

CREATE TABLE IF NOT EXISTS diffs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    base_run_id INTEGER NOT NULL,
    new_run_id INTEGER NOT NULL,
    app_key TEXT NOT NULL,
    change_type TEXT NOT NULL,    -- frame_added/frame_removed/text_changed/position_changed/product_added/product_removed
    payload_json TEXT NOT NULL,
    ts TEXT NOT NULL,
    FOREIGN KEY(base_run_id) REFERENCES runs(id),
    FOREIGN KEY(new_run_id) REFERENCES runs(id)
);
CREATE INDEX IF NOT EXISTS idx_diffs_runs ON diffs(base_run_id, new_run_id);
CREATE INDEX IF NOT EXISTS idx_diffs_app ON diffs(app_key, change_type);

-- ===== v8 多数据源：新闻（媒体）=====
CREATE TABLE IF NOT EXISTS news (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id INTEGER NOT NULL,
    source_key TEXT NOT NULL,
    source_name TEXT NOT NULL,
    title TEXT NOT NULL,
    url TEXT,
    publish_time TEXT,
    summary TEXT,
    author TEXT,
    content_hash TEXT NOT NULL,
    sentiment TEXT,
    tags TEXT,
    FOREIGN KEY(run_id) REFERENCES runs(id)
);
CREATE INDEX IF NOT EXISTS idx_news_run_src ON news(run_id, source_key);
CREATE INDEX IF NOT EXISTS idx_news_hash ON news(content_hash);

-- ===== v8 多数据源：论坛/舆论帖子 =====
CREATE TABLE IF NOT EXISTS posts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id INTEGER NOT NULL,
    source_key TEXT NOT NULL,
    source_name TEXT NOT NULL,
    title TEXT,
    url TEXT,
    content TEXT,
    author TEXT,
    publish_time TEXT,
    reply_count INTEGER DEFAULT 0,
    like_count INTEGER DEFAULT 0,
    view_count INTEGER DEFAULT 0,
    content_hash TEXT NOT NULL,
    sentiment TEXT,
    FOREIGN KEY(run_id) REFERENCES runs(id)
);
CREATE INDEX IF NOT EXISTS idx_posts_run_src ON posts(run_id, source_key);
CREATE INDEX IF NOT EXISTS idx_posts_hash ON posts(content_hash);

-- ===== v8 多数据源：文字广告 =====
CREATE TABLE IF NOT EXISTS text_ads (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id INTEGER NOT NULL,
    source_key TEXT NOT NULL,
    source_name TEXT NOT NULL,
    ad_text TEXT NOT NULL,
    link_url TEXT,
    page_position TEXT,
    content_hash TEXT NOT NULL,
    ad_score INTEGER DEFAULT 0,    -- v10: 广告强度分
    ad_intent TEXT DEFAULT '',     -- v10: 广告意图
    FOREIGN KEY(run_id) REFERENCES runs(id)
);
CREATE INDEX IF NOT EXISTS idx_textads_run_src ON text_ads(run_id, source_key);
CREATE INDEX IF NOT EXISTS idx_textads_hash ON text_ads(content_hash);

-- ===== v8 多数据源：视频广告（阶段2）=====
CREATE TABLE IF NOT EXISTS videos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id INTEGER NOT NULL,
    source_key TEXT NOT NULL,
    source_name TEXT NOT NULL,
    title TEXT,
    video_url TEXT,
    video_path TEXT,
    poster_path TEXT,
    frame_paths TEXT,
    transcript TEXT,
    ocr_combined TEXT,
    duration_sec REAL DEFAULT 0,
    publish_time TEXT,
    content_hash TEXT NOT NULL,
    FOREIGN KEY(run_id) REFERENCES runs(id)
);
CREATE INDEX IF NOT EXISTS idx_videos_run_src ON videos(run_id, source_key);
CREATE INDEX IF NOT EXISTS idx_videos_hash ON videos(content_hash);

-- ===== v10.2 源健康度：每次 run 的逐源采集状态（供 crawl_health 分析）=====
CREATE TABLE IF NOT EXISTS source_status (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id INTEGER NOT NULL,
    source_key TEXT NOT NULL,
    source_name TEXT NOT NULL,
    source_type TEXT DEFAULT 'app',
    category TEXT DEFAULT '',
    ok INTEGER DEFAULT 0,           -- 1=成功 0=失败
    error_type TEXT DEFAULT '',     -- v10.2 错误分类（network/anticrawl/browser/...）
    error_text TEXT DEFAULT '',
    ts TEXT NOT NULL,
    FOREIGN KEY(run_id) REFERENCES runs(id)
);
CREATE INDEX IF NOT EXISTS idx_srcstatus_run ON source_status(run_id);
CREATE INDEX IF NOT EXISTS idx_srcstatus_src ON source_status(source_key, ts DESC);

-- ===== v11 广告位统一整合：跨机构可比的最小单元 =====
CREATE TABLE IF NOT EXISTS ad_slots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id INTEGER NOT NULL,
    source_key TEXT NOT NULL,
    source_name TEXT NOT NULL,
    source_type TEXT DEFAULT 'app',
    category TEXT DEFAULT '',
    slot_id TEXT NOT NULL,
    slot_type TEXT NOT NULL,
    slot_label TEXT NOT NULL,
    raw_position TEXT DEFAULT '',
    normalized_position TEXT DEFAULT '',
    page_index INTEGER DEFAULT 0,
    page_url TEXT DEFAULT '',
    item_count INTEGER DEFAULT 0,
    ad_score INTEGER DEFAULT 0,
    ad_intent TEXT DEFAULT '',
    ad_text_samples TEXT DEFAULT '',   -- JSON 数组
    image_paths TEXT DEFAULT '',       -- JSON 数组
    link_urls TEXT DEFAULT '',         -- JSON 数组
    content_hashes TEXT DEFAULT '',    -- JSON 数组
    FOREIGN KEY(run_id) REFERENCES runs(id)
);
CREATE INDEX IF NOT EXISTS idx_adslots_run_src ON ad_slots(run_id, source_key);
CREATE INDEX IF NOT EXISTS idx_adslots_slot ON ad_slots(slot_type, normalized_position);
CREATE INDEX IF NOT EXISTS idx_adslots_slot_id ON ad_slots(slot_id);
"""


@dataclass
class RunRecord:
    id: Optional[int] = None
    ts: str = ""
    apps_spec: str = ""
    word_path: str = ""
    success_count: int = 0
    failure_count: int = 0
    duration_sec: float = 0.0
    note: str = ""
    source_type: str = "app"  # v8：app / website / media / forum / social


@dataclass
class FrameRecord:
    app_key: str = ""
    app_name: str = ""
    frame_index: int = 0
    image_path: str = ""
    image_url: str = ""
    ocr_text: str = ""
    ocr_confidence: float = 0.0
    link_url: str = ""
    page_position: str = ""
    vision_slogan: str = ""
    ad_score: int = 0      # v10: 广告强度分
    ad_intent: str = ""    # v10: 广告意图


@dataclass
class ProductRecord:
    app_key: str = ""
    app_name: str = ""
    name: str = ""
    type: str = ""
    yield_rate: str = ""   # v10: 收益率/业绩
    risk_level: str = ""   # v10: 风险等级
    page_position: str = ""
    detail_url: str = ""


@dataclass
class ModuleRecord:
    app_key: str = ""
    kind: str = ""  # nav / card / entry
    label: str = ""
    link_url: str = ""


# ===== v8 多数据源记录 =====
@dataclass
class NewsRecord:
    source_key: str = ""
    source_name: str = ""
    title: str = ""
    url: str = ""
    publish_time: str = ""
    summary: str = ""
    author: str = ""
    content_hash: str = ""
    sentiment: str = ""
    tags: str = ""


@dataclass
class PostRecord:
    source_key: str = ""
    source_name: str = ""
    title: str = ""
    url: str = ""
    content: str = ""
    author: str = ""
    publish_time: str = ""
    reply_count: int = 0
    like_count: int = 0
    view_count: int = 0
    content_hash: str = ""
    sentiment: str = ""


@dataclass
class TextAdRecord:
    source_key: str = ""
    source_name: str = ""
    ad_text: str = ""
    link_url: str = ""
    page_position: str = ""
    content_hash: str = ""
    ad_score: int = 0      # v10: 广告强度分
    ad_intent: str = ""    # v10: 广告意图


@dataclass
class VideoRecord:
    source_key: str = ""
    source_name: str = ""
    title: str = ""
    video_url: str = ""
    video_path: str = ""
    poster_path: str = ""
    frame_paths: str = ""
    transcript: str = ""
    ocr_combined: str = ""
    duration_sec: float = 0.0
    publish_time: str = ""
    content_hash: str = ""


@dataclass
class AdSlotRecord:
    """v11: 归一化广告位记录（跨机构横向对比的统一单元）"""
    source_key: str = ""
    source_name: str = ""
    source_type: str = "app"
    category: str = ""
    slot_id: str = ""
    slot_type: str = ""
    slot_label: str = ""
    raw_position: str = ""
    normalized_position: str = ""
    page_index: int = 0
    page_url: str = ""
    item_count: int = 0
    ad_score: int = 0
    ad_intent: str = ""
    ad_text_samples: str = "[]"
    image_paths: str = "[]"
    link_urls: str = "[]"
    content_hashes: str = "[]"


@dataclass
class SourceStatusRecord:
    """v10.2 源健康度：单次 run 中单个数据源的采集状态"""
    source_key: str = ""
    source_name: str = ""
    source_type: str = "app"
    category: str = ""
    ok: bool = True
    error_type: str = ""     # v10.2 错误分类（network/anticrawl/browser/...）
    error_text: str = ""
    ts: str = ""


class RunStorage:
    """Sqlite 存储管理器（线程安全 + WAL 模式）"""

    def __init__(self, db_path: str = "data/monitor.db"):
        self.db_path = db_path
        self._local = threading.local()  # per-instance thread-local (fix: was class-level)
        self._init_dir()
        self._init_schema()

    def _init_dir(self):
        p = Path(self.db_path).resolve().parent
        p.mkdir(parents=True, exist_ok=True)

    def _get_conn(self) -> sqlite3.Connection:
        """每个线程独立 connection（thread-local）"""
        if not hasattr(self._local, "conn") or self._local.conn is None:
            conn = sqlite3.connect(self.db_path, timeout=30)
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA foreign_keys=ON")
            conn.row_factory = sqlite3.Row
            self._local.conn = conn
        return self._local.conn

    def _init_schema(self):
        conn = self._get_conn()
        conn.executescript(SCHEMA)
        self._migrate(conn)
        conn.commit()

    def _migrate(self, conn: sqlite3.Connection):
        """v10 迁移：给老 db 文件补充新列（幂等，PRAGMA table_info 守卫）"""
        # runs 加 source_type 列（默认 app）
        if "source_type" not in self._columns(conn, "runs"):
            conn.execute("ALTER TABLE runs ADD COLUMN source_type TEXT DEFAULT 'app'")
        # frames 加 ad_type / media_url 列
        if "ad_type" not in self._columns(conn, "frames"):
            conn.execute("ALTER TABLE frames ADD COLUMN ad_type TEXT DEFAULT 'image'")
        if "media_url" not in self._columns(conn, "frames"):
            conn.execute("ALTER TABLE frames ADD COLUMN media_url TEXT")
        # v10: frames 补 image_url / ad_score / ad_intent
        if "image_url" not in self._columns(conn, "frames"):
            conn.execute("ALTER TABLE frames ADD COLUMN image_url TEXT")
        if "ad_score" not in self._columns(conn, "frames"):
            conn.execute("ALTER TABLE frames ADD COLUMN ad_score INTEGER DEFAULT 0")
        if "ad_intent" not in self._columns(conn, "frames"):
            conn.execute("ALTER TABLE frames ADD COLUMN ad_intent TEXT DEFAULT ''")
        # v10: products 补 yield_rate / risk_level
        if "yield_rate" not in self._columns(conn, "products"):
            conn.execute("ALTER TABLE products ADD COLUMN yield_rate TEXT")
        if "risk_level" not in self._columns(conn, "products"):
            conn.execute("ALTER TABLE products ADD COLUMN risk_level TEXT")
        # v10: text_ads 补 ad_score / ad_intent
        if "ad_score" not in self._columns(conn, "text_ads"):
            conn.execute("ALTER TABLE text_ads ADD COLUMN ad_score INTEGER DEFAULT 0")
        if "ad_intent" not in self._columns(conn, "text_ads"):
            conn.execute("ALTER TABLE text_ads ADD COLUMN ad_intent TEXT DEFAULT ''")
        # diffs 加 source_type 列
        if "source_type" not in self._columns(conn, "diffs"):
            conn.execute("ALTER TABLE diffs ADD COLUMN source_type TEXT DEFAULT 'app'")
        # v8: posts 加 url 列（老 db 兼容）
        if "url" not in self._columns(conn, "posts"):
            conn.execute("ALTER TABLE posts ADD COLUMN url TEXT")

    @staticmethod
    def _columns(conn: sqlite3.Connection, table: str) -> set:
        # v10.3 防御: PRAGMA 不支持参数化,表名必须过白名单
        if table not in _KNOWN_TABLES:
            raise ValueError(f"非法表名: {table!r}")
        rows = conn.execute(f"PRAGMA table_info({table})").fetchall()
        return {r["name"] for r in rows}

    @contextmanager
    def _tx(self):
        """事务上下文"""
        conn = self._get_conn()
        try:
            conn.execute("BEGIN IMMEDIATE")
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise

    # ============== 写入 ==============
    def insert_run(self, apps_spec: str, word_path: str = "",
                   success_count: int = 0, failure_count: int = 0,
                   duration_sec: float = 0.0, note: str = "",
                   ts: Optional[str] = None,
                   source_type: str = "app") -> int:
        """插入一次 run 记录，返回 run_id"""
        ts = ts or datetime.now().isoformat(timespec="seconds")
        with self._tx() as conn:
            cur = conn.execute(
                "INSERT INTO runs (ts, apps_spec, word_path, success_count, failure_count, duration_sec, note, source_type) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (ts, apps_spec, word_path, success_count, failure_count, duration_sec, note, source_type),
            )
            return cur.lastrowid

    def insert_frame(self, run_id: int, frame: FrameRecord) -> int:
        """插入轮播帧；image_hash 用于 diff"""
        img_hash = self._hash_image(frame.image_path) if frame.image_path and os.path.exists(frame.image_path) else ""
        with self._tx() as conn:
            cur = conn.execute(
                "INSERT INTO frames (run_id, app_key, app_name, frame_index, image_hash, image_path, image_url, "
                "ocr_text, ocr_confidence, link_url, page_position, vision_slogan, ad_score, ad_intent) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (run_id, frame.app_key, frame.app_name, frame.frame_index, img_hash,
                 frame.image_path, frame.image_url,
                 frame.ocr_text, frame.ocr_confidence,
                 frame.link_url, frame.page_position, frame.vision_slogan,
                 frame.ad_score, frame.ad_intent),
            )
            return cur.lastrowid

    def insert_product(self, run_id: int, product: ProductRecord) -> int:
        with self._tx() as conn:
            cur = conn.execute(
                "INSERT INTO products (run_id, app_key, app_name, name, type, yield_rate, risk_level, "
                "page_position, detail_url) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (run_id, product.app_key, product.app_name, product.name,
                 product.type, product.yield_rate, product.risk_level,
                 product.page_position, product.detail_url),
            )
            return cur.lastrowid

    def insert_module(self, run_id: int, module: ModuleRecord) -> int:
        with self._tx() as conn:
            cur = conn.execute(
                "INSERT INTO page_modules (run_id, app_key, kind, label, link_url) "
                "VALUES (?, ?, ?, ?, ?)",
                (run_id, module.app_key, module.kind, module.label, module.link_url),
            )
            return cur.lastrowid

    def insert_diff(self, base_run_id: int, new_run_id: int, app_key: str,
                    change_type: str, payload: dict) -> int:
        with self._tx() as conn:
            cur = conn.execute(
                "INSERT INTO diffs (base_run_id, new_run_id, app_key, change_type, payload_json, ts) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (base_run_id, new_run_id, app_key, change_type,
                 json.dumps(payload, ensure_ascii=False), datetime.now().isoformat(timespec="seconds")),
            )
            return cur.lastrowid

    # BUG FIX(v7.5-18): 三个 bulk_insert_* 曾只是 for 循环调单条 insert，
    # 每条各开一次 BEGIN IMMEDIATE 事务。一次 200 帧 + 100 产品 + 50 模块的采集
    # 要做 350 次独立事务（350 次锁获取 + 350 次 fsync），且与 --schedule 并发写时
    # 会互相排队。现改为单事务 + executemany。
    def bulk_insert_frames(self, run_id: int, frames: Iterable[FrameRecord]) -> int:
        rows = []
        for f in frames:
            img_hash = (self._hash_image(f.image_path)
                        if f.image_path and os.path.exists(f.image_path) else "")
            rows.append((run_id, f.app_key, f.app_name, f.frame_index, img_hash,
                         f.image_path, f.image_url, f.ocr_text, f.ocr_confidence,
                         f.link_url, f.page_position, f.vision_slogan,
                         f.ad_score, f.ad_intent))
        if not rows:
            return 0
        with self._tx() as conn:
            conn.executemany(
                "INSERT INTO frames (run_id, app_key, app_name, frame_index, image_hash, image_path, image_url, "
                "ocr_text, ocr_confidence, link_url, page_position, vision_slogan, ad_score, ad_intent) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                rows,
            )
        return len(rows)

    def bulk_insert_products(self, run_id: int, products: Iterable[ProductRecord]) -> int:
        rows = [(run_id, p.app_key, p.app_name, p.name,
                 p.type, p.yield_rate, p.risk_level,
                 p.page_position, p.detail_url) for p in products]
        if not rows:
            return 0
        with self._tx() as conn:
            conn.executemany(
                "INSERT INTO products (run_id, app_key, app_name, name, type, yield_rate, risk_level, "
                "page_position, detail_url) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                rows,
            )
        return len(rows)

    def bulk_insert_modules(self, run_id: int, modules: Iterable[ModuleRecord]) -> int:
        rows = [(run_id, m.app_key, m.kind, m.label, m.link_url) for m in modules]
        if not rows:
            return 0
        with self._tx() as conn:
            conn.executemany(
                "INSERT INTO page_modules (run_id, app_key, kind, label, link_url) "
                "VALUES (?, ?, ?, ?, ?)",
                rows,
            )
        return len(rows)

    # ===== v8 多数据源 bulk 写入（executemany 单事务）=====
    def bulk_insert_news(self, run_id: int, items: Iterable[NewsRecord]) -> int:
        rows = [(run_id, n.source_key, n.source_name, n.title, n.url,
                 n.publish_time, n.summary, n.author, n.content_hash,
                 n.sentiment, n.tags) for n in items]
        if not rows:
            return 0
        with self._tx() as conn:
            conn.executemany(
                "INSERT INTO news (run_id, source_key, source_name, title, url, publish_time, "
                "summary, author, content_hash, sentiment, tags) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                rows,
            )
        return len(rows)

    def bulk_insert_posts(self, run_id: int, items: Iterable[PostRecord]) -> int:
        rows = [(run_id, p.source_key, p.source_name, p.title, p.url, p.content,
                 p.author, p.publish_time, p.reply_count, p.like_count,
                 p.view_count, p.content_hash, p.sentiment) for p in items]
        if not rows:
            return 0
        with self._tx() as conn:
            conn.executemany(
                "INSERT INTO posts (run_id, source_key, source_name, title, url, content, author, "
                "publish_time, reply_count, like_count, view_count, content_hash, sentiment) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                rows,
            )
        return len(rows)

    def bulk_insert_text_ads(self, run_id: int, items: Iterable[TextAdRecord]) -> int:
        rows = [(run_id, t.source_key, t.source_name, t.ad_text,
                 t.link_url, t.page_position, t.content_hash,
                 t.ad_score, t.ad_intent) for t in items]
        if not rows:
            return 0
        with self._tx() as conn:
            conn.executemany(
                "INSERT INTO text_ads (run_id, source_key, source_name, ad_text, link_url, "
                "page_position, content_hash, ad_score, ad_intent) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                rows,
            )
        return len(rows)

    def bulk_insert_videos(self, run_id: int, items: Iterable[VideoRecord]) -> int:
        rows = [(run_id, v.source_key, v.source_name, v.title, v.video_url,
                 v.video_path, v.poster_path, v.frame_paths, v.transcript,
                 v.ocr_combined, v.duration_sec, v.publish_time, v.content_hash) for v in items]
        if not rows:
            return 0
        with self._tx() as conn:
            conn.executemany(
                "INSERT INTO videos (run_id, source_key, source_name, title, video_url, video_path, "
                "poster_path, frame_paths, transcript, ocr_combined, duration_sec, publish_time, content_hash) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                rows,
            )
        return len(rows)

    def bulk_insert_ad_slots(self, run_id: int, items: Iterable[AdSlotRecord]) -> int:
        """v11: 广告位批量入库（单事务，列表字段 JSON 序列化）"""
        rows = []
        for s in items:
            def _js(value) -> str:
                try:
                    return json.dumps(list(value or []), ensure_ascii=False)
                except Exception:
                    return "[]"
            rows.append((
                run_id, s.source_key, s.source_name, s.source_type, s.category,
                s.slot_id, s.slot_type, s.slot_label, s.raw_position,
                s.normalized_position, s.page_index, s.page_url, s.item_count,
                s.ad_score, s.ad_intent,
                _js(s.ad_text_samples), _js(s.image_paths),
                _js(s.link_urls), _js(s.content_hashes),
            ))
        if not rows:
            return 0
        with self._tx() as conn:
            conn.executemany(
                "INSERT INTO ad_slots (run_id, source_key, source_name, source_type, category, "
                "slot_id, slot_type, slot_label, raw_position, normalized_position, page_index, "
                "page_url, item_count, ad_score, ad_intent, ad_text_samples, image_paths, "
                "link_urls, content_hashes) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                rows,
            )
        return len(rows)

    # ============== 查询 ==============
    def get_run(self, run_id: int) -> Optional[RunRecord]:
        conn = self._get_conn()
        row = conn.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()
        return RunRecord(**dict(row)) if row else None

    # v8：source_key 可能出现在 7 张数据表，UNION 全部
    _RUN_SOURCE_SUBSELECT = """
        SELECT run_id FROM frames WHERE app_key = ?
        UNION
        SELECT run_id FROM products WHERE app_key = ?
        UNION
        SELECT run_id FROM page_modules WHERE app_key = ?
        UNION
        SELECT run_id FROM news WHERE source_key = ?
        UNION
        SELECT run_id FROM posts WHERE source_key = ?
        UNION
        SELECT run_id FROM text_ads WHERE source_key = ?
        UNION
        SELECT run_id FROM videos WHERE source_key = ?
    """

    def list_runs(self, limit: int = 50, app_key: Optional[str] = None) -> List[RunRecord]:
        conn = self._get_conn()
        if app_key:
            # BUG FIX: 用 UNION 联合 7 张数据表
            # 避免只用 frames 表过滤时漏掉只有 product/news 的 run
            rows = conn.execute(
                f"""
                SELECT DISTINCT r.* FROM runs r
                WHERE r.id IN (
                    {self._RUN_SOURCE_SUBSELECT}
                )
                ORDER BY r.ts DESC, r.id DESC LIMIT ?
                """,
                (app_key, app_key, app_key, app_key, app_key,
                 app_key, app_key, limit),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM runs ORDER BY ts DESC, id DESC LIMIT ?", (limit,),
            ).fetchall()
        return [RunRecord(**dict(r)) for r in rows]

    def get_frames(self, run_id: int, app_key: Optional[str] = None) -> List[Dict[str, Any]]:
        conn = self._get_conn()
        if app_key:
            rows = conn.execute(
                "SELECT * FROM frames WHERE run_id = ? AND app_key = ? ORDER BY frame_index",
                (run_id, app_key),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM frames WHERE run_id = ? ORDER BY app_key, frame_index",
                (run_id,),
            ).fetchall()
        return [dict(r) for r in rows]

    def get_products(self, run_id: int, app_key: Optional[str] = None) -> List[Dict[str, Any]]:
        conn = self._get_conn()
        if app_key:
            rows = conn.execute(
                "SELECT * FROM products WHERE run_id = ? AND app_key = ? ORDER BY name",
                (run_id, app_key),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM products WHERE run_id = ? ORDER BY app_key, name",
                (run_id,),
            ).fetchall()
        return [dict(r) for r in rows]

    def get_modules(self, run_id: int, app_key: Optional[str] = None) -> List[Dict[str, Any]]:
        conn = self._get_conn()
        if app_key:
            rows = conn.execute(
                "SELECT * FROM page_modules WHERE run_id = ? AND app_key = ? ORDER BY kind, id",
                (run_id, app_key),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM page_modules WHERE run_id = ? ORDER BY app_key, kind, id",
                (run_id,),
            ).fetchall()
        return [dict(r) for r in rows]

    def get_diffs(self, run_id: int) -> List[Dict[str, Any]]:
        conn = self._get_conn()
        rows = conn.execute(
            "SELECT * FROM diffs WHERE new_run_id = ? OR base_run_id = ? ORDER BY app_key, change_type",
            (run_id, run_id),
        ).fetchall()
        results = []
        for r in rows:
            item = dict(r)
            # BUG FIX: payload_json 需反序列化为 dict（写时用了 json.dumps，读时应 json.loads）
            if "payload_json" in item and item["payload_json"]:
                try:
                    item["payload"] = json.loads(item["payload_json"])
                except (json.JSONDecodeError, TypeError):
                    item["payload"] = {}
            results.append(item)
        return results

    def get_latest_run(self, app_key: Optional[str] = None) -> Optional[RunRecord]:
        """取最近一次 run（按 ts DESC + id DESC 稳定排序）

        BUG FIX: 原实现用 JOIN frames 表过滤 app_key，导致只有 product
        没有 frame 的 run 找不到。改用 UNION ALL 联合 frames 和 products
        两个数据源查找包含该 app_key 的 run。
        """
        conn = self._get_conn()
        if app_key:
            row = conn.execute(
                f"""
                SELECT r.* FROM runs r
                WHERE r.id IN (
                    {self._RUN_SOURCE_SUBSELECT}
                )
                ORDER BY r.ts DESC, r.id DESC LIMIT 1
                """,
                (app_key, app_key, app_key, app_key, app_key,
                 app_key, app_key),
            ).fetchone()
        else:
            row = conn.execute(
                "SELECT * FROM runs ORDER BY ts DESC, id DESC LIMIT 1"
            ).fetchone()
        return RunRecord(**dict(row)) if row else None

    def count_frames(self, run_id: int) -> int:
        conn = self._get_conn()
        row = conn.execute(
            "SELECT COUNT(*) as n FROM frames WHERE run_id = ?", (run_id,),
        ).fetchone()
        return row["n"] if row else 0

    def count_products(self, run_id: int) -> int:
        conn = self._get_conn()
        row = conn.execute(
            "SELECT COUNT(*) as n FROM products WHERE run_id = ?", (run_id,),
        ).fetchone()
        return row["n"] if row else 0

    # ============== v8 时间范围查询 ==============
    @staticmethod
    def _parse_dt(s: str):
        """解析 'YYYY-MM-DD' 或 'YYYY-MM-DD HH:MM[:SS]' 为 ISO 字符串"""
        s = (s or "").strip()
        if not s:
            return None
        if len(s) == 10:  # 仅日期
            return s + "T00:00:00"
        if len(s) == 16:  # 日期+时分
            return s.replace(" ", "T") + ":00"
        if "T" in s:
            return s
        return s.replace(" ", "T")

    def get_runs_in_range(self, since: Optional[str] = None,
                          until: Optional[str] = None,
                          source_type: Optional[str] = None) -> List[RunRecord]:
        """按时间段查 runs（可选按 source_type 过滤）"""
        conn = self._get_conn()
        sql = "SELECT * FROM runs WHERE 1=1"
        params = []
        since_iso = self._parse_dt(since) if since else None
        until_iso = self._parse_dt(until) if until else None
        if since_iso:
            sql += " AND ts >= ?"
            params.append(since_iso)
        if until_iso:
            sql += " AND ts <= ?"
            params.append(until_iso)
        if source_type:
            sql += " AND source_type = ?"
            params.append(source_type)
        sql += " ORDER BY ts DESC, id DESC"
        rows = conn.execute(sql, params).fetchall()
        return [RunRecord(**dict(r)) for r in rows]

    def get_news_in_range(self, since: Optional[str] = None,
                          until: Optional[str] = None,
                          source_key: Optional[str] = None) -> List[Dict[str, Any]]:
        return self._query_range("news", "source_key", since, until, source_key)

    def get_posts_in_range(self, since: Optional[str] = None,
                           until: Optional[str] = None,
                           source_key: Optional[str] = None) -> List[Dict[str, Any]]:
        return self._query_range("posts", "source_key", since, until, source_key)

    def get_text_ads_in_range(self, since: Optional[str] = None,
                              until: Optional[str] = None,
                              source_key: Optional[str] = None) -> List[Dict[str, Any]]:
        return self._query_range("text_ads", "source_key", since, until, source_key)

    def get_frames_in_range(self, since: Optional[str] = None,
                            until: Optional[str] = None,
                            app_key: Optional[str] = None) -> List[Dict[str, Any]]:
        return self._query_range("frames", "app_key", since, until, app_key)

    def get_videos_in_range(self, since: Optional[str] = None,
                            until: Optional[str] = None,
                            source_key: Optional[str] = None) -> List[Dict[str, Any]]:
        return self._query_range("videos", "source_key", since, until, source_key)

    def get_diffs_in_range(self, since: Optional[str] = None,
                           until: Optional[str] = None,
                           app_key: Optional[str] = None) -> List[Dict[str, Any]]:
        """按时间段查 diffs（基于 run ts）"""
        conn = self._get_conn()
        sql = """
            SELECT d.* FROM diffs d
            JOIN runs r ON d.new_run_id = r.id
            WHERE 1=1
        """
        params = []
        since_iso = self._parse_dt(since) if since else None
        until_iso = self._parse_dt(until) if until else None
        if since_iso:
            sql += " AND r.ts >= ?"
            params.append(since_iso)
        if until_iso:
            sql += " AND r.ts <= ?"
            params.append(until_iso)
        if app_key:
            sql += " AND d.app_key = ?"
            params.append(app_key)
        sql += " ORDER BY d.ts DESC"
        rows = conn.execute(sql, params).fetchall()
        results = []
        for r in rows:
            item = dict(r)
            if "payload_json" in item and item["payload_json"]:
                try:
                    item["payload"] = json.loads(item["payload_json"])
                except (json.JSONDecodeError, TypeError):
                    item["payload"] = {}
            results.append(item)
        return results

    def _query_range(self, table: str, key_col: str,
                     since: Optional[str], until: Optional[str],
                     key: Optional[str]) -> List[Dict[str, Any]]:
        # v10.3 防御: 表名/列名白名单校验——拼 SQL 前拒绝任何非法输入
        if table not in _KNOWN_TABLES:
            raise ValueError(f"非法表名: {table!r}")
        if not re.fullmatch(r"[a-z_][a-z0-9_]*", key_col or ""):
            raise ValueError(f"非法列名: {key_col!r}")
        conn = self._get_conn()
        sql = f"""
            SELECT t.* FROM {table} t
            JOIN runs r ON t.run_id = r.id
            WHERE 1=1
        """
        params = []
        since_iso = self._parse_dt(since) if since else None
        until_iso = self._parse_dt(until) if until else None
        if since_iso:
            sql += " AND r.ts >= ?"
            params.append(since_iso)
        if until_iso:
            sql += " AND r.ts <= ?"
            params.append(until_iso)
        if key:
            sql += f" AND t.{key_col} = ?"
            params.append(key)
        sql += " ORDER BY r.ts DESC, t.id DESC"
        rows = conn.execute(sql, params).fetchall()
        return [dict(r) for r in rows]

    # ============== 工具 ==============
    @staticmethod
    def _hash_image(path: str) -> str:
        """SHA256 of image bytes (用于 diff)

        BUG FIX(v7.5-23): 曾在"文件不存在"和"读取异常"两条路径都返回 ""，
        于是所有读不到的帧共享同一个哈希值 —— 任何基于 image_hash 的去重/比对
        都会把它们判为同一张图。且只取 16 位十六进制（64 bit）偏短。
        现返回 32 位，并对读取失败给出可区分的标记值。
        """
        if not path or not os.path.exists(path):
            return ""  # 语义：没有图片，调用方已按空串处理
        h = hashlib.sha256()
        try:
            with open(path, "rb") as f:
                for chunk in iter(lambda: f.read(8192), b""):
                    h.update(chunk)
        except Exception:
            # 有文件但读不出来（占用/权限/损坏）：用路径哈希做可区分标记，
            # 避免与其它失败帧撞成同一个值
            return "unreadable:" + hashlib.sha256(path.encode("utf-8", "replace")).hexdigest()[:20]
        return h.hexdigest()[:32]

    def close(self):
        if hasattr(self._local, "conn") and self._local.conn is not None:
            self._local.conn.close()
            self._local.conn = None

    # ============== v10.2 源健康度 ==============
    def insert_source_status(self, run_id: int, records: List[SourceStatusRecord]) -> int:
        """批量写入一次 run 的逐源采集状态，返回写入条数"""
        if not records:
            return 0
        ts = datetime.now().isoformat(timespec="seconds")
        with self._tx() as conn:
            conn.executemany(
                "INSERT INTO source_status (run_id, source_key, source_name, source_type, "
                "category, ok, error_type, error_text, ts) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                [(run_id, r.source_key, r.source_name, r.source_type, r.category,
                  1 if r.ok else 0, r.error_type or "", (r.error_text or "")[:500],
                  r.ts or ts) for r in records],
            )
        return len(records)

    def get_recent_source_status(self, last_runs: int = 10,
                                 source_key: Optional[str] = None) -> List[dict]:
        """取最近 N 次 run 的逐源状态（按 run ts 升序返回，供连续失败/成功率计算）。

        Args:
            last_runs: 回看的 run 数
            source_key: 只看某个源（None = 全部源）
        """
        conn = self._get_conn()
        params: list = []
        sql = (
            "SELECT s.* FROM source_status s "
            "JOIN (SELECT id FROM runs ORDER BY ts DESC, id DESC LIMIT ?) recent "
            "ON s.run_id = recent.id"
        )
        params.append(int(last_runs))
        if source_key:
            sql += " WHERE s.source_key = ?"
            params.append(source_key)
        sql += " ORDER BY (SELECT ts FROM runs WHERE id = s.run_id) ASC, s.id ASC"
        return [dict(r) for r in conn.execute(sql, params).fetchall()]

    # ============== v10.2 广告强度趋势计数 ==============
    def get_intensity_counts(self, run_id: int) -> List[dict]:
        """取一次 run 中各 app_key 的强度分四维计数（frames/products/text_ads/modules）。

        供 competitor_comparator.intensity_trend 用 DB 数据近似复算四维加权强度分，
        与内存版 compute_metric 使用同一公式。
        """
        conn = self._get_conn()
        merged: Dict[str, dict] = {}

        rows = conn.execute(
            "SELECT app_key, MAX(app_name) AS app_name, COUNT(*) AS frame_count, "
            "COUNT(DISTINCT CASE WHEN image_hash != '' THEN image_hash END) AS unique_hash, "
            "SUM(CASE WHEN vision_slogan IS NOT NULL AND vision_slogan != '' THEN 1 ELSE 0 END) AS verified "
            "FROM frames WHERE run_id = ? GROUP BY app_key",
            (run_id,),
        ).fetchall()
        for r in rows:
            merged[r["app_key"]] = {
                "app_key": r["app_key"], "app_name": r["app_name"] or r["app_key"],
                "frame_count": r["frame_count"], "unique_hash": r["unique_hash"] or 0,
                "verified": r["verified"] or 0,
                "product_count": 0, "text_ad_count": 0, "module_count": 0,
                "intent_kinds": 0,
            }

        for r in conn.execute(
                "SELECT app_key, COUNT(*) AS n FROM products WHERE run_id = ? GROUP BY app_key",
                (run_id,)):
            merged.setdefault(r["app_key"], {
                "app_key": r["app_key"], "app_name": r["app_key"],
                "frame_count": 0, "unique_hash": 0, "verified": 0,
                "product_count": 0, "text_ad_count": 0, "module_count": 0,
                "intent_kinds": 0,
            })["product_count"] = r["n"]

        for r in conn.execute(
                "SELECT source_key, COUNT(*) AS n, "
                "COUNT(DISTINCT CASE WHEN ad_intent != '' AND ad_intent != '其他' THEN ad_intent END) AS kinds "
                "FROM text_ads WHERE run_id = ? GROUP BY source_key",
                (run_id,)):
            merged.setdefault(r["source_key"], {
                "app_key": r["source_key"], "app_name": r["source_key"],
                "frame_count": 0, "unique_hash": 0, "verified": 0,
                "product_count": 0, "text_ad_count": 0, "module_count": 0,
                "intent_kinds": 0,
            })
            merged[r["source_key"]]["text_ad_count"] = r["n"]
            merged[r["source_key"]]["intent_kinds"] = r["kinds"] or 0

        for r in conn.execute(
                "SELECT app_key, COUNT(*) AS n FROM page_modules WHERE run_id = ? GROUP BY app_key",
                (run_id,)):
            merged.setdefault(r["app_key"], {
                "app_key": r["app_key"], "app_name": r["app_key"],
                "frame_count": 0, "unique_hash": 0, "verified": 0,
                "product_count": 0, "text_ad_count": 0, "module_count": 0,
                "intent_kinds": 0,
            })["module_count"] = r["n"]

        return list(merged.values())

    # ============== v10.5 舆情异动预警快照 ==============
    def get_run_texts(self, run_id: int) -> Dict[str, Any]:
        """取一次 run 的文本快照：新闻文本、帖子文本+热度计数、广告量。

        供 alert_engine 与上期快照对比（负面占比/热帖均值/广告量环比）。
        """
        conn = self._get_conn()
        news_texts = [
            "{} {}".format(r["title"] or "", r["summary"] or "").strip()
            for r in conn.execute(
                "SELECT title, summary FROM news WHERE run_id = ?", (run_id,))
        ]
        post_texts = []
        post_hot = []
        for r in conn.execute(
                "SELECT title, content, like_count, reply_count, view_count "
                "FROM posts WHERE run_id = ?", (run_id,)):
            post_texts.append("{} {}".format(r["title"] or "", r["content"] or "").strip())
            post_hot.append((r["like_count"] or 0, r["reply_count"] or 0, r["view_count"] or 0))
        frame_count = conn.execute(
            "SELECT COUNT(*) FROM frames WHERE run_id = ?", (run_id,)).fetchone()[0] or 0
        text_ad_count = conn.execute(
            "SELECT COUNT(*) FROM text_ads WHERE run_id = ?", (run_id,)).fetchone()[0] or 0
        return {
            "news_texts": news_texts,
            "post_texts": post_texts,
            "post_hot": post_hot,
            "ad_count": int(frame_count) + int(text_ad_count),
        }


def save_results_to_storage(storage: RunStorage, run_id: int,
                            results: list) -> dict:
    """把 ScrapeResult 列表写入 storage

    Args:
        storage: RunStorage 实例
        run_id: 已有 run_id
        results: list[ScrapeResult]

    Returns:
        {"frames": n, "products": n, "modules": 0}
    """
    total_frames = 0
    total_products = 0
    total_modules = 0
    total_news = 0
    total_posts = 0
    total_text_ads = 0
    total_videos = 0
    total_slots = 0
    for r in results:
        # v10: 主路径统一走 bulk 单事务（此前逐条 insert_frame 200 帧 = 200 事务）
        frames = r.carousel_frames
        if frames:
            total_frames += storage.bulk_insert_frames(run_id, [
                FrameRecord(
                    app_key=r.app_key, app_name=r.app_name,
                    frame_index=f.frame_index, image_path=f.image_path,
                    image_url=f.image_url, ocr_text=f.ocr_text,
                    ocr_confidence=f.ocr_confidence, link_url=f.link_url,
                    page_position=f.page_position, vision_slogan=(
                        f.vision_result.get("ad_slogan", "") if f.vision_result else ""),
                    ad_score=getattr(f, "ad_score", 0) or 0,
                    ad_intent=getattr(f, "ad_intent", "") or "",
                ) for f in frames
            ])
        products = r.products
        if products:
            total_products += storage.bulk_insert_products(run_id, [
                ProductRecord(
                    app_key=r.app_key, app_name=r.app_name,
                    name=p.name, type=p.product_type,
                    yield_rate=getattr(p, "yield_rate", "") or "",
                    risk_level=getattr(p, "risk_level", "") or "",
                    page_position=p.page_position, detail_url=p.detail_url,
                ) for p in products
            ])
        # BUG FIX: page_modules 之前不入库（modules: 0），导致 add_page_module_summary 读取时为空。
        modules = getattr(r, "page_modules", None) or []
        if modules:
            total_modules += storage.bulk_insert_modules(run_id, [
                ModuleRecord(
                    app_key=r.app_key,
                    kind=getattr(m, "kind", ""),
                    label=getattr(m, "label", ""),
                    link_url=getattr(m, "link_url", ""),
                ) for m in modules
            ])

        # ===== v8 多数据源入库（bulk 单事务）=====
        source_name = getattr(r, "app_name", "") or getattr(r, "app_key", "")
        news_items = getattr(r, "news", None) or []
        if news_items:
            total_news += storage.bulk_insert_news(run_id, [
                NewsRecord(
                    source_key=r.app_key, source_name=source_name,
                    title=getattr(n, "title", ""), url=getattr(n, "url", ""),
                    publish_time=getattr(n, "publish_time", ""),
                    summary=getattr(n, "summary", ""), author=getattr(n, "author", ""),
                    content_hash=(getattr(n, "content_hash", "")
                                  or _text_hash(getattr(n, "title", "") + getattr(n, "summary", ""))),
                    sentiment=getattr(n, "sentiment", ""), tags=getattr(n, "tags", ""),
                ) for n in news_items
            ])
        post_items = getattr(r, "posts", None) or []
        if post_items:
            total_posts += storage.bulk_insert_posts(run_id, [
                PostRecord(
                    source_key=r.app_key, source_name=source_name,
                    title=getattr(p, "title", ""), url=getattr(p, "url", ""),
                    content=getattr(p, "content", ""),
                    author=getattr(p, "author", ""),
                    publish_time=getattr(p, "publish_time", ""),
                    reply_count=getattr(p, "reply_count", 0) or 0,
                    like_count=getattr(p, "like_count", 0) or 0,
                    view_count=getattr(p, "view_count", 0) or 0,
                    content_hash=(getattr(p, "content_hash", "")
                                  or _text_hash(getattr(p, "title", "") + getattr(p, "content", ""))),
                    sentiment=getattr(p, "sentiment", ""),
                ) for p in post_items
            ])
        ad_items = getattr(r, "text_ads", None) or []
        if ad_items:
            total_text_ads += storage.bulk_insert_text_ads(run_id, [
                TextAdRecord(
                    source_key=r.app_key, source_name=source_name,
                    ad_text=getattr(t, "ad_text", ""), link_url=getattr(t, "link_url", ""),
                    page_position=getattr(t, "page_position", ""),
                    content_hash=(getattr(t, "content_hash", "")
                                  or _text_hash(getattr(t, "ad_text", ""))),
                    ad_score=getattr(t, "ad_score", 0) or 0,
                    ad_intent=getattr(t, "ad_intent", "") or "",
                ) for t in ad_items
            ])
        # v11: 归一化广告位统一入库（若上游未提取则此处兜底，保证不丢数据）
        slot_items = getattr(r, "slots", None) or []
        if not slot_items:
            try:
                from ad_slot_extractor import build_ad_slots
                slot_items = build_ad_slots(r)
            except Exception:
                slot_items = []
        if slot_items:
            total_slots += storage.bulk_insert_ad_slots(run_id, [
                AdSlotRecord(
                    source_key=r.app_key, source_name=source_name,
                    source_type=getattr(r, "source_type", "app") or "app",
                    category=getattr(r, "category", "") or "",
                    slot_id=getattr(s, "slot_id", ""), slot_type=getattr(s, "slot_type", ""),
                    slot_label=getattr(s, "slot_label", ""),
                    raw_position=getattr(s, "raw_position", ""),
                    normalized_position=getattr(s, "normalized_position", ""),
                    page_index=getattr(s, "page_index", 0) or 0,
                    page_url=getattr(s, "page_url", ""),
                    item_count=getattr(s, "item_count", 0) or 0,
                    ad_score=getattr(s, "ad_score", 0) or 0,
                    ad_intent=getattr(s, "ad_intent", "") or "",
                    ad_text_samples=getattr(s, "ad_text_samples", None) or [],
                    image_paths=getattr(s, "image_paths", None) or [],
                    link_urls=getattr(s, "link_urls", None) or [],
                    content_hashes=getattr(s, "content_hashes", None) or [],
                ) for s in slot_items
            ])

        video_items = getattr(r, "videos", None) or []
        if video_items:
            total_videos += storage.bulk_insert_videos(run_id, [
                VideoRecord(
                    source_key=r.app_key, source_name=source_name,
                    title=getattr(v, "title", ""), video_url=getattr(v, "video_url", ""),
                    video_path=getattr(v, "video_path", ""),
                    poster_path=getattr(v, "poster_path", ""),
                    frame_paths=";".join(getattr(v, "frame_paths", []) or []),
                    transcript=getattr(v, "transcript", ""),
                    ocr_combined=getattr(v, "ocr_combined", ""),
                    duration_sec=getattr(v, "duration_sec", 0.0) or 0.0,
                    publish_time=getattr(v, "publish_time", ""),
                    content_hash=(getattr(v, "content_hash", "")
                                  or _text_hash(getattr(v, "title", "") + getattr(v, "video_url", ""))),
                ) for v in video_items
            ])
    return {"frames": total_frames, "products": total_products, "modules": total_modules,
            "news": total_news, "posts": total_posts, "text_ads": total_text_ads,
            "videos": total_videos, "ad_slots": total_slots}


def _text_hash(text: str) -> str:
    """v8：文本内容哈希（news/posts/text_ads 的 content_hash），32 位 hex"""
    return hashlib.sha256((text or "").encode("utf-8", "replace")).hexdigest()[:32]


if __name__ == "__main__":
    # 自测
    import tempfile
    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
        db = f.name
    s = RunStorage(db)
    rid = s.insert_run("test", word_path="/tmp/x.docx", success_count=1, failure_count=0)
    s.insert_frame(rid, FrameRecord(app_key="tiantian_fund", app_name="天天基金", frame_index=1, image_path="", ocr_text="新年理财"))
    s.insert_product(rid, ProductRecord(app_key="tiantian_fund", app_name="天天基金", name="基金A", type="基金"))
    print("runs:", s.list_runs())
    print("frames:", s.get_frames(rid, "tiantian_fund"))
    print("products:", s.get_products(rid, "tiantian_fund"))
    s.close()
    os.unlink(db)
    print("✅ storage self-test passed")



