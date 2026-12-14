# -*- coding: utf-8 -*-
"""
registry_social.py - 自媒体平台数据源注册表（v8 阶段2，source_type="social"）

原则：公开可爬为主 + 手动补充。
- 公开可爬的（B站官方号 space、美篇、公众号已公开文章）给 search_url/account 端点。
- 登录墙强反爬的（微信/抖音/快手/小红书/视频号）scrapable="none" + manual_hint，
  复用蚂蚁财富的「手动截图/收集 → 放目录 → 重新导出」机制。
"""

from app_registry import AppConfig


_SOCIAL_LOGIN_HINT = (
    "该平台需登录或强反爬，建议手动采集：1) 浏览器登录后进入官方账号主页；"
    "2) 截图置顶广告/视频/图文；3) 收集公开发布链接放入 data/social_manual/{name}/ 后重新导出"
)


SOCIAL_CONFIGS = [
    # ===== 公开可爬（B站/美篇）=====
    AppConfig(
        key="bili_fund", name="B站基金区", category="自媒体",
        url="https://space.bilibili.com/", scrapable="partial",
        needs_js=True, ua_type="desktop",
        product_selector="", carousel_selector="",
        notes="B站公开页面，视频元数据/封面/标题可爬",
        source_type="social",
        list_selector=".video-list-item, .bili-video-card, .small-item",
        item_selector=".video-list-item, .small-item",
        content_selector=".video-info-detail, .desc-info-text, .basic-desc-info",
        date_selector=".bili-video-card__info--date, .create-time, .date",
        search_url="https://search.bilibili.com/all?keyword={}",
        max_items=20, render_wait=8,
        account="bilibili",
    ),
    AppConfig(
        key="meipian", name="美篇", category="自媒体",
        url="https://www.meipian.cn/", scrapable="partial",
        needs_js=False, ua_type="desktop",
        product_selector="", carousel_selector="",
        notes="美篇公开图文，基金/理财科普长文可爬",
        source_type="social",
        list_selector=".list-item, .news-list li, .card-list li a",
        item_selector=".list-item, li",
        content_selector=".content, .article-content, .rich-text",
        date_selector=".date, .time, .article-date",
        search_url="https://www.meipian.cn/search?keyword={}",
        max_items=20,
    ),

    # ===== 登录墙/强反爬（scrapable="none" + manual_hint）=====
    AppConfig(
        key="wechat_oa", name="微信公众号", category="自媒体",
        url="https://mp.weixin.qq.com/", scrapable="none",
        needs_js=True, ua_type="desktop",
        product_selector="", carousel_selector="",
        notes="公众号文章需登录/搜索受限，走手动补充",
        source_type="social", manual_hint=_SOCIAL_LOGIN_HINT,
    ),
    AppConfig(
        key="douyin", name="抖音", category="自媒体",
        url="https://www.douyin.com/", scrapable="none",
        needs_js=True, ua_type="desktop",
        product_selector="", carousel_selector="",
        notes="抖音强反爬+登录墙，走手动补充（视频广告深度采集为阶段2 计划）",
        source_type="social", manual_hint=_SOCIAL_LOGIN_HINT,
    ),
    AppConfig(
        key="kuaishou", name="快手", category="自媒体",
        url="https://www.kuaishou.com/", scrapable="none",
        needs_js=True, ua_type="desktop",
        product_selector="", carousel_selector="",
        notes="快手强反爬+登录墙，走手动补充",
        source_type="social", manual_hint=_SOCIAL_LOGIN_HINT,
    ),
    AppConfig(
        key="xiaohongshu", name="小红书", category="自媒体",
        url="https://www.xiaohongshu.com/", scrapable="none",
        needs_js=True, ua_type="desktop",
        product_selector="", carousel_selector="",
        notes="小红书强反爬+登录墙，走手动补充",
        source_type="social", manual_hint=_SOCIAL_LOGIN_HINT,
    ),
    AppConfig(
        key="shipinhao", name="视频号", category="自媒体",
        url="https://channels.weixin.qq.com/", scrapable="none",
        needs_js=True, ua_type="desktop",
        product_selector="", carousel_selector="",
        notes="微信视频号需微信内登录，走手动补充",
        source_type="social", manual_hint=_SOCIAL_LOGIN_HINT,
    ),
]
