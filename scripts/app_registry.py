# -*- coding: utf-8 -*-
"""
app_registry.py - 金融APP首页监控配置表（全覆盖版）

数据源构成 = APP 注册表（_CONFIGS）+ 4 个外置注册表（官网/媒体/论坛/自媒体），
按类别/来源类型/可爬性的计数一律调 source_stats() 取，不在注释或文档里手写
（历史上有过 150+/151/210/274 四个互相矛盾的硬编码数字）。

仅爬取非登录公开Web页面，不存储任何登录态/个人信息。
无公开Web版的机构标注 scrapable=none，在Word中给出说明。
"""

import sys
from collections import Counter
from dataclasses import dataclass, field
from typing import Dict, List, Optional


def _warn(msg: str) -> None:
    """告警走 stderr，不占 stdout。

    resolve_apps / resolve_sources 会被 mcp_server 的工具调用命中，而 stdio
    模式下 stdout 是 JSON-RPC 帧通道 —— 库里往 stdout 说话会撕坏协议帧。
    """
    print(msg, file=sys.stderr, flush=True)


@dataclass
class AppConfig:
    """单个数据源的爬取配置（v8 起支持多数据源）"""
    key: str
    name: str
    category: str
    url: str
    scrapable: str                  # full(✅) / partial(🟡) / none(❌)
    needs_js: bool
    ua_type: str                    # mobile / desktop
    product_selector: str
    carousel_selector: str
    notes: str
    manual_hint: Optional[str] = None
    render_wait: int = 5            # JS 渲染额外等待秒数（SPA 站点建议 8-10s）
    pages: List[str] = field(default_factory=lambda: [""])  # v7.4: 多个页面路径（相对 url，空串=仅首页）
    # ===== v8 多数据源扩展字段（全部带默认值，现有 151 条配置零改动）=====
    source_type: str = "app"        # app / website / media / social / forum
    website_of: Optional[str] = None  # website 类型：复用既有 app 的 url（避免重复 URL）
    list_selector: str = ""         # media/forum/social：列表容器选择器
    item_selector: str = ""         # media/forum/social：单条 item 选择器
    content_selector: str = ""      # media/forum/social：正文选择器
    date_selector: str = ""         # 发布时间选择器
    search_url: str = ""            # 栏目/搜索 URL 模板（{} 占位关键词）
    max_items: int = 20             # 每源最多抓取条数
    ad_types: List[str] = field(default_factory=lambda: ["image"])  # image/text/video
    account: str = ""               # social：账号标识（bilibili uid / space url）


# 通用选择器（银行/券商官网门户通用）
_BANK_PRODUCT_SEL = ".pro-list li, .prd-item, .product-list a, .hot-product a, .fund-list li"
_BANK_CAROUSEL_SEL = ".banner img, .swiper-slide img, .focus img, [class*='banner'] img"
_BROKER_PRODUCT_SEL = ".product-item, .fund-list li, .info-list a, .product-list a"
_BROKER_CAROUSEL_SEL = ".banner img, .swiper-slide img, [class*='banner'] img"
_INSURANCE_PRODUCT_SEL = ".product-item, .pro-list li, .plan-list a"
_INSURANCE_CAROUSEL_SEL = ".banner img, .swiper-slide img, .focus img"

# 蚂蚁财富手动截图指引
_ANT_HINT = ("蚂蚁财富无公开Web首页，建议手动操作：1) 在支付宝APP打开「财富」频道首页；"
             "2) 截图首页推荐产品区域；3) 逐帧截图轮播广告图；4) 将截图放入 data/carousel_images/蚂蚁财富/ 后重新导出")


# ============================================================
# 紧凑配置：(key, name, category, url, scrapable, needs_js, notes, pages)
#   pages: 多个相对路径分号分隔（可选，第 8 项），如 "/fund/;/wealth/"
#   ua_type 默认 desktop，选择器按类别自动填充
# v7.4 加 pages 字段（第八项，可选；未填则默认仅首页）
# ============================================================

_CONFIGS = [
    # ===== 第三方销售（3家）=====
    ("tiantian_fund", "天天基金", "第三方销售", "https://fund.eastmoney.com/", "full", False,
     "静态HTML可见推荐基金（名称+代码+收益率）和广告位，优先实现", "fund.html;data/fundranking.html;topic.html"),
    ("ant_fortune", "蚂蚁财富", "第三方销售", "https://www.antfortune.com/", "none", True,
     "无公开Web产品门户，纯App/支付宝内嵌"),
    ("jd_finance", "京东金融", "第三方销售", "https://m.jr.jd.com/", "partial", True,
     "H5版SPA需JS渲染，免登录内容有限，可能触发滑块验证码；render_wait 建议 8-10s"),
    # v10.7 新增：第三方销售补充
    ("weilaitong", "未来通", "第三方销售", "https://www.wlt999.com/", "partial", False,
     "第三方基金销售平台，独立基金销售机构"),
    ("yinhe_fund", "银河基金", "第三方销售", "https://www.gwy.cn/", "partial", False,
     "银河金控旗下基金销售平台，公开Web有产品推荐"),
    ("jinxin_fund", "金信基金", "第三方销售", "https://www.jxfunds.cn/", "partial", False,
     "独立基金销售牌照机构，公开Web有基金产品"),

    # ===== 基金销售（9+ 家，含本方案新增的主流基金销售平台）=====
    ("danjuan", "蛋卷基金", "基金销售", "https://www.danjuanfunds.com/", "partial", True,
     "雪球旗下基金销售平台，Web版可能需JS渲染"),
    ("xueqiu", "雪球", "基金销售", "https://xueqiu.com/", "partial", True,
     "投资社区+基金销售，Web版SPA需JS渲染"),
    ("qieman", "且慢", "基金销售", "https://www.qieman.com/", "partial", True,
     "盈米财富旗下基金投顾平台"),
    ("howbuy", "好买基金", "基金销售", "https://www.howbuy.com/", "full", False,
     "基金研究+销售平台，Web版有基金推荐"),
    ("zlfund", "众禄基金", "基金销售", "https://www.zlfund.cn/", "partial", False,
     "基金销售平台"),
    ("eastmoney", "东方财富网", "基金销售", "https://www.eastmoney.com/", "full", False,
     "综合财经门户，有基金/理财推荐和广告位"),
    ("10jqka", "同花顺财经", "基金销售", "https://www.10jqka.com.cn/", "full", False,
     "综合财经门户，有基金推荐和广告", "fundfund/index.html;news/index.html;stock/"),
    ("qian_qq", "腾讯理财通", "基金销售", "https://qian.qq.com/", "partial", True,
     "腾讯理财平台，Web版可能需JS渲染"),
    ("duxiaoman", "度小满", "基金销售", "https://www.duxiaoman.com/", "partial", True,
     "百度旗下金融平台"),
    # 本方案新增：和讯（财经门户 + 基金频道）
    ("hexun", "和讯", "基金销售", "https://www.hexun.com/", "partial", True,
     "综合财经门户，首页含基金/股票推荐 + 轮播广告；需 JS 渲染，render_wait 建议 8-10s"),
    # 本方案新增：主流独立基金销售平台
    ("noah", "诺亚财富", "基金销售", "https://www.noahwm.com/", "partial", True,
     "独立财富管理 + 基金销售；首页有产品推荐"),
    ("yiren", "宜人财富", "基金销售", "https://www.yirendai.com/", "partial", True,
     "宜人贷旗下财富管理平台；基金推荐页"),
    # 本方案新增：基金公司直销（多为 partial 或 none）
    ("harvest", "嘉实基金", "基金销售", "https://www.jsfund.cn/", "partial", False,
     "基金公司直销，首页有产品推荐"),
    ("efund", "易方达", "基金销售", "https://www.efunds.com.cn/", "partial", False,
     "基金公司直销，首页有产品推荐"),
    ("hxfund", "华夏基金", "基金销售", "https://www.chinaamc.com/", "partial", False,
     "基金公司直销，首页有产品推荐"),
    ("southernfund", "南方基金", "基金销售", "https://www.nffund.com/", "partial", False,
     "基金公司直销，首页有产品推荐"),
    ("bosera", "博时基金", "基金销售", "https://www.bosera.com/", "partial", False,
     "基金公司直销，首页有产品推荐"),
    ("fullgoal", "富国基金", "基金销售", "https://www.fullgoal.com.cn/", "partial", False,
     "基金公司直销，首页有产品推荐"),
    # v10.7 新增：基金销售补充（不同 URL，避免与既有机构重复）
    ("yinhe_fund_co", "银河基金", "基金销售", "https://www.china-galaxy.com/", "partial", False,
     "银河金控旗下基金公司，公开Web有基金产品"),
    ("yingda", "Dataf Fund", "基金销售", "https://www.chinaamc-dataf.com/", "partial", False,
     "Dataf Fund公司，公开Web有基金产品"),

    # ===== 互联网理财（7家，已排除停服的网易有钱/新浪微财富）=====
    ("lu", "陆金所", "互联网理财", "https://www.lu.com/", "partial", True,
     "平安旗下综合理财平台，SPA需JS渲染"),
    ("suning_jr", "苏宁金融", "互联网理财", "https://jinrong.suning.com/", "partial", True,
     "已更名星图金融，SPA需JS渲染"),
    ("360f", "360金融", "互联网理财", "https://www.360f.com/", "partial", False,
     "360数科旗下金融平台"),
    ("meituan_jr", "美团金融", "互联网理财", "https://xiaodai.meituan.com/", "none", True,
     "美团体系内，无独立财富门户首页"),
    ("didi_jr", "滴滴金融", "互联网理财", "https://www.didichuxing.com/", "none", True,
     "滴滴体系内，无独立金融门户"),
    ("jd_tech", "京东数科", "互联网理财", "https://www.jddglobal.com/", "none", False,
     "已更名京东科技，域名可能已变更"),
    ("feidee", "随手网", "互联网理财", "https://www.feidee.com/", "none", False,
     "随手科技，个人记账为主，无理财推荐首页"),
    # v10.7 新增：互联网理财补充
    ("baidu_jr", "百度金融", "互联网理财", "https://jinrong.baidu.com/", "partial", True,
     "百度旗下金融服务平台，公开Web有产品推荐"),
    ("weixin_jr", "微信理财通", "互联网理财", "https://lct.tencent.com/", "partial", True,
     "微信生态内的理财通，公开Web有产品推荐"),

    # ===== 互联网保险（4家，本方案新增）=====
    ("zhongan", "众安保险", "互联网保险", "https://www.zhongan.com/", "partial", True,
     "互联网保险头部，H5版SPA需JS渲染"),
    ("shuidi", "水滴保", "互联网保险", "https://www.shuidihuanbao.com/", "partial", True,
     "水滴公司旗下互联网保险平台，首页有产品推荐"),
    ("huize", "慧择", "互联网保险", "https://www.huize.com/", "partial", True,
     "互联网保险经纪平台，公开Web有保险推荐"),
    # v10.3 数据修复: 微保 URL 原为 "https://www.web.com/"（无关域名停放站，
    # 采集会写入无关内容）。微保无稳定公开 Web 官网（以微信小程序为主），
    # 改为 none + 手动指引，URL 留其历史官网域名（仅展示，none 状态不爬）
    ("weibao", "微保WeSure", "互联网保险", "https://www.wesure.com/", "none", False,
     "腾讯系互联网保险平台，无稳定公开Web官网（以微信小程序为主），入口在微信内搜索\"微保\""),

    # ===== 财富管理（3家，本方案新增）=====
    ("jupai", "钜派", "财富管理", "https://www.jpxd.com/", "partial", True,
     "第三方财富管理平台，公开Web有产品推荐"),
    ("hengtian", "恒天财富", "财富管理", "https://www.chtwm.com/", "partial", True,
     "第三方财富管理平台，公开Web有产品推荐"),
    ("puxin", "普信资产", "财富管理", "https://www.puxin.com/", "partial", True,
     "第三方财富管理平台，公开Web有产品推荐"),
    # v10.7 新增：财富管理补充
    ("yixin_caifu", "宜信财富", "财富管理", "https://www.yixinfund.com/", "partial", True,
     "宜信旗下财富管理平台，公开Web有产品推荐"),
    ("haoyin_caifu", "好买财富", "财富管理", "https://www.howbuywm.com/", "partial", False,
     "好买财富管理平台，公开Web有产品推荐"),
    ("haiyin_caifu", "海银财富", "财富管理", "https://www.hy.win/", "partial", False,
     "海银财富管理，公开Web有产品推荐"),
    ("kunlun_caifu", "昆仑财富", "财富管理", "https://www.kunlun-fund.com/", "partial", False,
     "昆仑财富管理，公开Web有产品推荐"),

    # ===== 券商（39家，本方案新增 4 家中小券商独立 APP）=====
    ("citics", "中信证券", "券商", "https://www.citics.com/", "full", False,
     "静态HTML含产品信息和广告标语", "newsite/cpws/;newsite/lyys/;newsite/zxrz/"),
    ("haitong", "海通证券", "券商", "https://www.gtht.com/", "partial", True,
     "已合并为国泰海通证券，JS渲染SPA"),
    ("chinastock", "银河证券", "券商", "https://www.chinastock.com.cn/", "partial", True,
     "JS渲染SPA，需Playwright渲染"),
    ("htsc", "华泰证券", "券商", "https://www.htsc.com/", "partial", True, ""),
    ("gtja", "国泰君安", "券商", "https://www.gtja.com/", "partial", True, ""),
    ("cicc", "中金公司", "券商", "https://www.cicc.com/", "partial", True, ""),
    ("cmschina", "招商证券", "券商", "https://www.cmschina.com/", "partial", True, ""),
    ("gf_zq", "广发证券", "券商", "https://www.gf.com.cn/", "partial", True, ""),
    ("swhysc", "申万宏源", "券商", "https://www.swhysc.com/", "partial", True, ""),
    ("csc108", "中信建投", "券商", "https://www.csc108.com/", "partial", True, ""),
    ("guosen", "国信证券", "券商", "https://www.guosen.com.cn/", "partial", True, ""),
    ("xyzq", "兴业证券", "券商", "https://www.xyzq.com.cn/", "partial", True, ""),
    ("dfzq", "东方证券", "券商", "https://www.dfzq.com.cn/", "partial", True, ""),
    ("foundersc", "方正证券", "券商", "https://www.foundersc.com/", "partial", True, ""),
    ("95579", "长江证券", "券商", "https://www.95579.com/", "partial", True, ""),
    ("essence", "安信证券", "券商", "https://www.essence.com.cn/", "partial", True, ""),
    ("swsc", "西南证券", "券商", "https://www.swsc.com.cn/", "partial", True, ""),
    ("dwzq", "东吴证券", "券商", "https://www.dwzq.com.cn/", "partial", True, ""),
    ("dxzq", "东兴证券", "券商", "https://www.dxzq.net/", "partial", True, ""),
    ("ebscn", "光大证券", "券商", "https://www.ebscn.com/", "partial", True, ""),
    ("hx168", "华西证券", "券商", "https://www.hx168.com.cn/", "partial", True, ""),
    ("zts", "中泰证券", "券商", "https://www.zts.com.cn/", "partial", True, ""),
    ("gyzq", "国元证券", "券商", "https://www.gyzq.com.cn/", "partial", True, ""),
    ("hazq", "华安证券", "券商", "https://www.hazq.com/", "partial", True, ""),
    ("i618", "山西证券", "券商", "https://www.i618.com.cn/", "partial", True, ""),
    ("west95582", "西部证券", "券商", "https://www.west95582.com/", "partial", True, ""),
    ("chinalions", "华林证券", "券商", "https://www.chinalions.com/", "partial", True, ""),
    ("ctsec", "财通证券", "券商", "https://www.ctsec.com/", "partial", True, ""),
    ("tfzq", "天风证券", "券商", "https://www.tfzq.com/", "partial", True, ""),
    ("ghzq", "国海证券", "券商", "https://www.ghzq.com.cn/", "partial", True, ""),
    ("cgws", "长城证券", "券商", "https://www.cgws.com/", "partial", True, ""),
    ("njzq", "南京证券", "券商", "https://www.njzq.com.cn/", "partial", True, ""),
    ("hczq", "华创证券", "券商", "https://www.hczq.com/", "partial", True, ""),
    ("kysec", "开源证券", "券商", "https://www.kysec.cn/", "partial", True, ""),
    ("huajinsc", "华金证券", "券商", "https://www.huajinsc.cn/", "partial", True, ""),
    # 本方案新增 4 家中小券商独立 APP
    ("dfzq_zq", "东方财富证券", "券商", "https://www.18.cn/", "partial", True,
     "东方财富旗下券商（官网 18.cn），首页有产品推荐；"
     "v7.5 修正：曾误填与基金销售类东方财富网相同的 eastmoney.com，导致同一页被抓两遍出重复帧"),
    ("huaxin", "华鑫证券", "券商", "https://www.cfsc.com.cn/", "partial", True,
     "中小券商独立APP，公开Web有产品推荐"),
    ("xiangcai", "湘财证券", "券商", "https://www.xcsc.com/", "partial", True,
     "中小券商，公开Web有产品推荐"),
    ("bosc_zq", "中银证券", "券商", "https://www.bocichina.com/", "partial", False,
     "中国银行旗下券商，公开Web有产品推荐"),
    # v10.7 新增：券商补充
    ("guojun_zq", "国君证券", "券商", "https://www.gjzq.com.cn/", "partial", True,
     "国君证券（已合并海通），公开Web有产品推荐"),
    ("ruixin_zq", "瑞信证券", "券商", "https://www.credit-suisse.com/", "partial", True,
     "瑞信证券（瑞士信贷），外资背景"),
    ("morgan_zq", "摩根士丹利证券", "券商", "https://www.morganstanley.com.cn/", "partial", False,
     "摩根士丹利证券中国，外资合资券商"),
    ("goldman_zq", "高盛高华证券", "券商", "https://www.gsgh.cn/", "partial", False,
     "高盛高华证券，外资合资券商"),
    ("ubs_zq", "瑞银证券", "券商", "https://www.ubs.com/cn/", "partial", False,
     "瑞银证券中国，外资合资券商"),
    ("boci_zq", "中银国际证券", "券商", "https://www.bocintl.com/", "partial", False,
     "中银国际证券，外资合资券商"),

    # ===== 保险（10家）=====
    ("chinalife", "中国人寿", "保险", "https://www.chinalife.com.cn/", "partial", False, ""),
    ("pingan", "中国平安", "保险", "https://www.pingan.com/", "partial", True, "综合金融集团门户"),
    ("cpic", "太平洋保险", "保险", "https://www.cpic.com.cn/", "partial", False, ""),
    ("newchinalife", "新华保险", "保险", "https://www.newchinalife.com/", "partial", False, ""),
    ("taikang", "泰康保险", "保险", "https://www.taikang.com/", "partial", True, ""),
    ("picc", "中国人保", "保险", "https://www.picc.com.cn/", "partial", False, ""),
    ("aia", "友邦保险", "保险", "https://www.aia.com.cn/", "partial", True, ""),
    ("sinosig", "阳光保险", "保险", "https://www.sinosig.com/", "partial", False, ""),
    ("taiping_life", "太平人寿", "保险", "https://life.cntaiping.com/", "partial", False, ""),
    ("guohua", "国华人寿", "保险", "https://www.95549.cn/", "partial", False, ""),
    # v10.7 新增：保险补充
    ("manulife", "宏利保险", "保险", "https://www.manulife.com.cn/", "partial", False,
     "宏利金融（中国），外资合资保险公司"),
    ("pramerica", "保德信保险", "保险", "https://www.pramerica.com.cn/", "partial", False,
     "保德信金融集团，外资合资保险公司"),
    ("axaic_jr", "安盛保险经纪", "保险", "https://www.axa.cn/", "partial", False,
     "安盛保险经纪，外资保险公司"),
    ("yingjia", "英大人寿", "保险", "https://www.ydlife.com/", "partial", False,
     "英大人寿，国有保险公司"),
    ("taikang_xz", "泰康在线", "保险", "https://www.taikangonline.com/", "partial", True,
     "泰康在线，互联网保险公司"),
    ("kangzhi", "康志保险", "保险", "https://www.kangzhibao.com/", "partial", False,
     "康志保险，公开Web有产品推荐"),

    # ===== 期货（5家）=====
    ("yafco", "永安期货", "期货", "https://www.yafco.com/", "partial", False, ""),
    ("citicfutures", "中信期货", "期货", "https://www.citicfutures.com/", "partial", False, ""),
    ("gtjaqh", "国泰君安期货", "期货", "https://www.gtjaqh.com/", "partial", False, ""),
    ("htfc", "华泰期货", "期货", "https://www.htfc.com/", "partial", False, ""),
    ("gfqh", "广发期货", "期货", "https://www.gfqh.com.cn/", "partial", False, ""),
    # 本方案新增 3 家期货
    ("haitongqh", "海通期货", "期货", "https://www.htqh.com.cn/", "partial", False,
     "海通证券旗下期货公司，公开Web有产品推荐"),
    ("yinheqh", "银河期货", "期货", "https://www.yhqh.com.cn/", "partial", False,
     "银河证券旗下期货公司，公开Web有产品推荐"),
    ("huishangqh", "徽商期货", "期货", "https://www.hsqh.net.cn/", "partial", False,
     "中小期货公司，公开Web有产品推荐"),
    # v10.7 新增：期货补充
    ("nanhuaqh", "南华期货", "期货", "https://www.nanhua.net/", "partial", False,
     "南华期货，公开Web有产品推荐"),
    ("ruidaqh", "瑞达期货", "期货", "https://www.rdqh.com/", "partial", False,
     "瑞达期货，公开Web有产品推荐"),
    ("jiayiqh", "嘉益期货", "期货", "https://www.jiaiyqh.com/", "partial", False,
     "嘉益期货，公开Web有产品推荐"),

    # ===== 国有大行（6家）=====
    ("icbc", "工商银行", "国有大行", "https://www.icbc.com.cn/", "partial", False,
     "贵金属/外汇+广告可爬，基金/保险需登录"),
    ("abc", "农业银行", "国有大行", "https://www.abchina.com/cn/", "full", False,
     "推荐产品名称具体，轮播广告带广告语", "cn/BRP/;cn/ABCSJP/;cn/ABCXYK/"),
    ("boc", "中国银行", "国有大行", "https://www.boc.cn/", "full", False,
     "推荐产品名称具体，数据质量高"),
    ("ccb", "建设银行", "国有大行", "https://www.ccb.com/cn/home/indexv3.html", "partial", True,
     "JS重定向，轮播纯图片需OCR"),
    ("bocom", "交通银行", "国有大行", "https://www.bankcomm.com/BankCommSite/default.shtml", "partial", True,
     "JS路由，轮播JS渲染需OCR"),
    ("psbc", "邮政储蓄银行", "国有大行", "https://www.psbc.com/cn/", "full", False,
     "推荐产品数据最丰富（基金代码/风险/基准）"),

    # ===== 股份制（12家）=====
    ("cmb", "招商银行", "股份制", "https://www.cmbchina.com/", "full", False,
     "特色产品+轮播广告可爬"),
    ("cib", "兴业银行", "股份制", "https://www.cib.com.cn/", "partial", False,
     "首页推荐多为板块入口"),
    ("cmbc", "民生银行", "股份制", "https://www.cmbc.com.cn/", "full", False,
     "热点产品名称具体，轮播广告带广告语"),
    ("spdb", "浦发银行", "股份制", "https://www.spdb.com.cn/", "partial", False, ""),
    ("citicbank", "中信银行", "股份制", "https://www.citicbank.com/", "partial", False, ""),
    ("cebbank", "光大银行", "股份制", "https://www.cebbank.com/", "partial", False, ""),
    ("hxb", "华夏银行", "股份制", "https://www.hxb.com.cn/", "partial", False, ""),
    ("pingan_bank", "平安银行", "股份制", "https://bank.pingan.com/", "partial", True, ""),
    ("cgb", "广发银行", "股份制", "https://www.cgbchina.com.cn/", "partial", False, ""),
    ("czbank", "浙商银行", "股份制", "https://www.czbank.com/", "partial", False, ""),
    ("cbhb", "渤海银行", "股份制", "https://www.cbhb.com.cn/", "partial", False, ""),
    ("hfbank", "恒丰银行", "股份制", "https://www.hfbank.com.cn/", "partial", False, ""),
    # v10.7 新增：股份制银行补充
    ("weihai_bank", "威海市商业银行", "股份制", "https://www.whccb.com/", "partial", False,
     "威海市商业银行，公开Web有产品推荐"),
    ("wuxi_bank", "无锡农商行", "股份制", "https://www.wuxibank.com/", "partial", False,
     "无锡农商行（无锡农村商业银行），公开Web有产品推荐"),

    # ===== 政策性银行（3家）=====
    ("cdb", "国家开发银行", "政策性银行", "https://www.cdb.com.cn/", "partial", False,
     "政策性银行，以信息发布为主，个人理财产品少"),
    # v10.3 数据修复: http → https（该站已强制 HTTPS，明文请求白挨一次 301）
    ("eximbank", "中国进出口银行", "政策性银行", "https://www.eximbank.gov.cn/", "partial", False,
     "政策性银行，以信息发布为主"),
    ("adbc", "中国农业发展银行", "政策性银行", "https://www.adbc.com.cn/", "partial", False,
     "政策性银行，以信息发布为主"),

    # ===== 城商行（20家）=====
    ("bankofbeijing", "北京银行", "城商行", "https://www.bankofbeijing.com.cn/", "partial", False, ""),
    ("bosc", "上海银行", "城商行", "https://www.bosc.cn/", "partial", False, ""),
    ("jsbchina", "江苏银行", "城商行", "https://www.jsbchina.cn/", "partial", False, ""),
    ("nbcb", "宁波银行", "城商行", "https://www.nbcb.com.cn/", "partial", False, ""),
    ("njcb", "南京银行", "城商行", "https://www.njcb.com.cn/", "partial", False, ""),
    ("hzbank", "杭州银行", "城商行", "https://www.hzbank.com.cn/", "partial", False, ""),
    ("bocd", "成都银行", "城商行", "https://www.bocd.com.cn/", "partial", False, ""),
    ("bankofchangsha", "长沙银行", "城商行", "https://www.bankofchangsha.com/", "partial", False, ""),
    ("zzbank", "郑州银行", "城商行", "https://www.zzbank.cn/", "partial", False, ""),
    ("cqcbank", "重庆银行", "城商行", "https://www.cqcbank.com/", "partial", False, ""),
    ("bankoftianjin", "天津银行", "城商行", "https://www.bankoftianjin.com/", "partial", False, ""),
    ("hrbb", "哈尔滨银行", "城商行", "https://www.hrbb.com.cn/", "partial", False, ""),
    ("shengjingbank", "盛京银行", "城商行", "https://www.shengjingbank.com.cn/", "partial", False, ""),
    ("zybank", "中原银行", "城商行", "https://www.zybank.com.cn/", "partial", False, ""),
    ("hkbchina", "汉口银行", "城商行", "https://www.hkbchina.com/", "partial", False, ""),
    ("gzcb", "广州银行", "城商行", "https://www.gzcb.com.cn/", "partial", False, ""),
    ("dongguanbank", "东莞银行", "城商行", "https://www.dongguanbank.cn/", "partial", False, ""),
    ("bankgy", "贵阳银行", "城商行", "https://www.bankgy.cn/", "partial", False, ""),
    ("xacbank", "西安银行", "城商行", "https://www.xacbank.com/", "partial", False, ""),
    ("qdccb", "青岛银行", "城商行", "https://www.qdccb.com/", "partial", False, ""),

    # ===== 农商行（10家）=====
    ("cqrcb", "重庆农商行", "农商行", "https://www.cqrcb.com/", "partial", False, ""),
    ("grcbank", "广州农商行", "农商行", "https://www.grcbank.com/", "partial", False, ""),
    ("shrcb", "上海农商行", "农商行", "https://www.shrcb.com/", "partial", False, ""),
    ("bjrcb", "北京农商行", "农商行", "https://www.bjrcb.com/", "partial", False, ""),
    ("szrcb", "深圳农商行", "农商行", "https://www.4001961200.com/", "partial", False, ""),
    ("cdrcb", "成都农商行", "农商行", "https://www.cdrcb.com/", "partial", False, ""),
    ("trcbank", "天津农商行", "农商行", "https://www.trcbank.com.cn/", "partial", False, ""),
    ("whrcbank", "武汉农商行", "农商行", "https://www.whrcbank.com/", "partial", False, ""),
    ("zjrcbank", "紫金农商行", "农商行", "https://www.zjrcbank.com/", "partial", False, ""),
    ("drcbank", "东莞农商行", "农商行", "https://www.drcbank.com/", "partial", False, ""),
    # v10.7 新增：城商行补充
    ("nb_cbn", "湘江银行", "城商行", "https://www.bankofxiangjiang.com/", "partial", False,
     "湖南湘江银行（湘江新区银行）"),
    ("hb_cbn", "湖北银行", "城商行", "https://www.hb-bank.com/", "partial", False,
     "湖北银行（湖北省级城商行）"),
    ("ah_cbn", "徽商银行", "城商行", "https://www.hsbank.com.cn/", "partial", False,
     "徽商银行（安徽省级城商行）"),
    ("jl_cbn", "吉林银行", "城商行", "https://www.jlbank.com.cn/", "partial", False,
     "吉林银行（吉林省级城商行）"),
    ("ln_cbn", "辽沈银行", "城商行", "https://www.liaoshenbank.com/", "partial", False,
     "辽沈银行（辽宁省级城商行）"),
    ("sx_cbn", "晋商银行", "城商行", "https://www.jinshangbank.com/", "partial", False,
     "晋商银行（山西省级城商行）"),
    ("nx_cbn", "宁夏银行", "城商行", "https://www.bankofnx.com.cn/", "partial", False,
     "宁夏银行（宁夏省级城商行）"),
    ("qh_cbn", "青海银行", "城商行", "https://www.bankqh.com/", "partial", False,
     "青海银行（青海省级城商行）"),
    ("xj_cbn", "乌鲁木齐银行", "城商行", "https://www.uccb.com.cn/", "partial", False,
     "乌鲁木齐银行"),
    ("hh_cbn", "黄河银行", "城商行", "https://www.bankyellowriver.com/", "partial", False,
     "宁夏黄河农商行"),
    ("dl_cbn", "大连银行", "城商行", "https://www.bankofdl.com/", "partial", False,
     "大连银行（计划单列城商行）"),
    ("qd_cbn", "青岛银行", "城商行", "https://www.qdccb.com.cn/", "partial", False,
     "青岛银行（计划单列城商行）"),
    # v10.7 新增：民营银行补充
    ("xinan_cbn", "新安银行", "民营银行", "https://www.xinanbank.com/", "partial", False,
     "安徽新安银行（民营银行）"),
    ("zhongyuan_cbn", "众邦银行", "民营银行", "https://www.zbank.com/", "partial", False,
     "众邦银行（湖北民营银行）"),
    ("zheshangbank_cbn", "众民银行", "民营银行", "https://www.zmbank.com/", "partial", False,
     "众民银行（民营银行）"),
    ("hnl_cbn", "华通银行", "民营银行", "https://www.hua-tong-bank.com/", "partial", False,
     "华通银行（湖南民营银行）"),
    ("yrl_cbn", "亿联银行", "民营银行", "https://www.yillionbank.com/", "partial", False,
     "亿联银行（民营银行）"),
    ("xiehe_cbn", "希望银行", "民营银行", "https://www.cqxbk.com/", "partial", False,
     "重庆希望银行（民营银行）"),
    ("idnl_cbn", "IDeaibank", "民营银行", "https://www.ideaibank.com/", "partial", False,
     "IDeaibank（民营银行，黑龙江）"),

    # ===== 民营银行（8家）=====
    ("webank", "微众银行", "民营银行", "https://www.webank.com/", "partial", True, "腾讯旗下民营银行", "fintech;weilidai;news/"),
    ("mybank", "网商银行", "民营银行", "https://www.mybank.cn/", "partial", True, "蚂蚁旗下民营银行", "fintech;weilidai;news/"),
    ("fbank", "富民银行", "民营银行", "https://www.fbank.com/", "partial", False, "重庆富民银行"),
    ("xwbank", "新网银行", "民营银行", "https://www.xwbank.com/", "partial", True, ""),
    ("suningbank", "苏商银行", "民营银行", "https://www.suningbank.com/", "partial", True, "原苏宁银行，已更名苏商银行"),
    ("shrbank", "华瑞银行", "民营银行", "https://www.shrbank.com/", "partial", False, "上海华瑞银行"),
    ("csxbank", "三湘银行", "民营银行", "https://www.csxbank.com/", "partial", False, "湖南三湘银行"),
    ("wegobank", "蓝海银行", "民营银行", "https://www.wegobank.cn/", "partial", False, "威海蓝海银行"),
]

# 类别 -> 默认选择器
_CATEGORY_SELECTORS = {
    "国有大行": (_BANK_PRODUCT_SEL, _BANK_CAROUSEL_SEL, "desktop"),
    "股份制": (_BANK_PRODUCT_SEL, _BANK_CAROUSEL_SEL, "desktop"),
    "政策性银行": (_BANK_PRODUCT_SEL, _BANK_CAROUSEL_SEL, "desktop"),
    "城商行": (_BANK_PRODUCT_SEL, _BANK_CAROUSEL_SEL, "desktop"),
    "农商行": (_BANK_PRODUCT_SEL, _BANK_CAROUSEL_SEL, "desktop"),
    "民营银行": (_BANK_PRODUCT_SEL, _BANK_CAROUSEL_SEL, "desktop"),
    "券商": (_BROKER_PRODUCT_SEL, _BROKER_CAROUSEL_SEL, "desktop"),
    "保险": (_INSURANCE_PRODUCT_SEL, _INSURANCE_CAROUSEL_SEL, "desktop"),
    "期货": (_BROKER_PRODUCT_SEL, _BROKER_CAROUSEL_SEL, "desktop"),
    "第三方销售": (_BROKER_PRODUCT_SEL, _BROKER_CAROUSEL_SEL, "mobile"),
    "基金销售": (_BROKER_PRODUCT_SEL, _BROKER_CAROUSEL_SEL, "desktop"),
    "互联网理财": (_BROKER_PRODUCT_SEL, _BROKER_CAROUSEL_SEL, "desktop"),
    "互联网保险": (_INSURANCE_PRODUCT_SEL, _INSURANCE_CAROUSEL_SEL, "desktop"),
    "财富管理": (_BROKER_PRODUCT_SEL, _BROKER_CAROUSEL_SEL, "desktop"),
}


# v10.1: 深度调研过的 APP 轮播选择器精配覆盖（来自 references/app_selectors.md）
# 类别模板兜不住的特殊选择器（如天天基金 .banner_box / #top_banner）在此落地。
_CAROUSEL_OVERRIDES = {
    "tiantian_fund": ".banner_box img, .swiper-slide img, #top_banner img, .hp_lb_nvidia img",
    "jd_finance": ".banner img, .swiper-slide img, .carousel img, [class*='banner'] img",
    "citics": ".banner img, .swiper-slide img, .carousel img, [class*='banner'] img",
    "haitong": ".banner img, .swiper-slide img, [class*='banner'] img, .focus img",
    "chinastock": ".banner img, .swiper-slide img, [class*='banner'] img, .focus img",
    "icbc": ".banner img, .swiper-slide img, .focus img, .banner-text a img",
    "abc": ".banner img, .swiper-slide img, .focus img, [class*='banner'] img",
    "boc": ".banner img, .swiper-slide img, .focus img, [class*='banner'] img",
    "ccb": ".banner img, .swiper-slide img, .focus img, [class*='banner'] img",
    "bocom": ".banner img, .swiper-slide img, .focus img, [class*='banner'] img",
    "psbc": ".banner img, .swiper-slide img, .focus img, [class*='banner'] img",
    "cmb": ".banner img, .swiper-slide img, .focus img, [class*='banner'] img",
    "cib": ".banner img, .swiper-slide img, .focus img, [class*='banner'] img",
    "cmbc": ".banner img, .swiper-slide img, .focus img, [class*='banner'] img",
}


def _build_app_config(cfg_tuple) -> AppConfig:
    """将紧凑配置元组转为 AppConfig"""
    key, name, category, url, scrapable, needs_js, notes = cfg_tuple[:7]
    # v7.4 新增：pages 字段为可选第 8 项（分号分隔的相对路径）
    pages_raw = cfg_tuple[7] if len(cfg_tuple) > 7 else ""
    pages_list = [p.strip() for p in pages_raw.split(";") if p.strip() != ""]
    pages = pages_list if pages_list else [""]  # 至少首页
    prod_sel, car_sel, default_ua = _CATEGORY_SELECTORS.get(
        category, (_BROKER_PRODUCT_SEL, _BROKER_CAROUSEL_SEL, "desktop")
    )
    # v10.1: 深度调研 APP 的轮播选择器精配覆盖类别模板
    if key in _CAROUSEL_OVERRIDES:
        car_sel = _CAROUSEL_OVERRIDES[key]
    # 第三方销售中天天基金用desktop
    if key == "tiantian_fund":
        default_ua = "desktop"
    elif key == "jd_finance":
        default_ua = "mobile"

    manual_hint = None
    if key == "ant_fortune":
        manual_hint = _ANT_HINT

    # v8 多数据源：紧凑元组可选第 9 项为 source_type（默认 app）
    source_type = cfg_tuple[8] if len(cfg_tuple) > 8 else "app"
    # v8 多数据源：website 类型可选第 10 项为 website_of（关联既有 app key，url 运行时派生）
    website_of = cfg_tuple[9] if len(cfg_tuple) > 9 else None

    # SPA 重站延长 render_wait（需要更久让 JS 渲染完）
    render_wait = 5  # 默认
    if needs_js:
        # 重 SPA 站点（已知）10s
        # BUG FIX(v7.5-3): 曾误写 "cmbchina" / "huatai" —— 这两个 key 在 APPS 中
        # 根本不存在（真实 key 是招商证券 cmschina、华泰证券 htsc），导致这两家
        # 一直只拿到 5s 渲染等待，SPA 没渲染完就截图。
        # tests/test_bugfix_v75.py 已加断言：heavy_spa 每个 key 必须存在于 APPS。
        heavy_spa = {"jd_finance", "hexun", "xueqiu", "danjuan", "lu", "suning_jr",
                     "webank", "mybank", "pingan_bank", "ebscn", "cmschina",
                     "htsc", "csc108", "guosen", "gtja", "cicc", "haitong"}
        if key in heavy_spa:
            render_wait = 10

    return AppConfig(
        key=key, name=name, category=category, url=url,
        scrapable=scrapable, needs_js=needs_js, ua_type=default_ua,
        product_selector=prod_sel, carousel_selector=car_sel,
        notes=notes, manual_hint=manual_hint, render_wait=render_wait,
        pages=pages,
        source_type=source_type, website_of=website_of,
    )


# 构建 APPS 字典
APPS: Dict[str, AppConfig] = {cfg[0]: _build_app_config(cfg) for cfg in _CONFIGS}




# ============================================================
# v7.4 新增：把 pages 列表展开成完整 URL 列表
# ============================================================
from urllib.parse import urlparse


def expand_app_pages(app: AppConfig) -> List[str]:
    """把 AppConfig.pages 展开成完整 URL 列表

    首页 url 在最前；scrapable='none' 时只返回首页。
    pages 里的 path 若不是以 http(s) 开头，按相对 url 的 netloc 拼成完整 URL。
    """
    urls = [app.url]
    if app.scrapable == "none" or not app.pages:
        return urls
    parsed = urlparse(app.url)
    base = f"{parsed.scheme}://{parsed.netloc}"
    for path in app.pages:
        if not path:
            continue
        if path.startswith(("http://", "https://")):
            urls.append(path)
        else:
            if not path.startswith("/"):
                path = "/" + path
            urls.append(base + path)
    return urls

# ============================================================
# 类别顺序（Word文档章节顺序）
# ============================================================
CATEGORY_ORDER = [
    "第三方销售", "基金销售", "互联网理财", "互联网保险",
    "财富管理",
    "券商", "保险", "期货",
    "国有大行", "股份制", "政策性银行",
    "城商行", "农商行", "民营银行",
    # v8 新增类别（追加在末尾，不改变既有类别索引）
    "基金公司", "财经媒体", "财经论坛", "自媒体",
]


# ============================================================
# 小白套餐（小白用户首次跑，零参数自动展开）
# 涵盖：第三方销售 / 基金销售 / 互联网理财 三类
# 8 家：含 4 个点名 APP（天天/京东/和讯/蚂蚁）+ 4 家主流基金销售
# ============================================================
BEGINNER_PRESET = [
    "tiantian_fund",   # 天天基金（基金销售 / full）
    "jd_finance",      # 京东金融（第三方销售 / partial）
    "ant_fortune",     # 蚂蚁财富（第三方销售 / none，manual_hint 占位）
    "hexun",           # 和讯（基金销售 / partial，本方案新增）
    "danjuan",         # 蛋卷基金（基金销售 / partial）
    "xueqiu",          # 雪球（基金销售 / partial）
    "eastmoney",       # 东方财富网（基金销售 / full）
    "10jqka",          # 同花顺财经（基金销售 / full）
]


# 预设别名（用户口语化输入）
PRESET_ALIASES = {
    "推荐": "beginner",
    "小白": "beginner",
    "小白套餐": "beginner",
    "beginner": "beginner",
    "主流": "beginner",
    "基金销售": "fund_sales",
    "fund_sales": "fund_sales",
    "第三方": "third_party",
    "third_party": "third_party",
    "互联网": "internet_finance",
    "internet_finance": "internet_finance",
    "全量机构": "full_market",
    "核心全量": "full_market",
    "全量": "full_market",
    "full_market": "full_market",
}

# v11: 全量核心机构 = 第三方销售 + 券商 + 六类银行（一次覆盖 131 家）
FULL_MARKET_CATEGORIES = (
    "第三方销售", "券商",
    "国有大行", "股份制", "政策性银行", "城商行", "农商行", "民营银行",
)


def get_preset_apps(preset_name: str = "beginner") -> List[str]:
    """根据预设名返回 APP key 列表"""
    preset = preset_name.lower()
    if preset == "beginner":
        return list(BEGINNER_PRESET)
    if preset == "fund_sales":
        return [k for k, app in APPS.items() if app.category == "基金销售"]
    if preset == "third_party":
        return [k for k, app in APPS.items() if app.category == "第三方销售"]
    if preset == "internet_finance":
        return [k for k, app in APPS.items() if app.category == "互联网理财"]
    if preset == "full_market":
        return get_full_market_apps()
    return [preset]


def get_full_market_apps() -> List[str]:
    """v11: 返回全量核心机构 key（第三方销售 + 券商 + 银行六类）。

    与 --apps "第三方销售,券商,银行" 等价，但给定一个入口便于定时批量跑。
    计数以注册表为准，不写死数字。
    """
    cats = set(FULL_MARKET_CATEGORIES)
    return [k for k, app in APPS.items() if app.category in cats]


# ============================================================
# 辅助函数
# ============================================================

def get_app(key: str) -> AppConfig:
    return APPS[key]

def get_all_apps() -> Dict[str, AppConfig]:
    return APPS

def get_apps_by_category(category: str) -> Dict[str, AppConfig]:
    return {k: v for k, v in APPS.items() if v.category == category}

def get_scrapable_apps(level: str = "all") -> Dict[str, AppConfig]:
    if level == "all":
        return APPS
    return {k: v for k, v in APPS.items() if v.scrapable == level}

def get_app_keys() -> List[str]:
    return list(APPS.keys())

def get_app_names() -> List[str]:
    return [app.name for app in APPS.values()]

def get_apps_sorted() -> List[AppConfig]:
    result = []
    for cat in CATEGORY_ORDER:
        for app in APPS.values():
            if app.category == cat:
                result.append(app)
    return result

def resolve_apps(spec: str) -> Dict[str, AppConfig]:
    """解析要爬取的APP
    spec: "all" / "天天基金,招行" / "券商" / "银行"
    支持中文名、英文key、类别名
    """
    if spec.strip().lower() == "all":
        return APPS

    result = {}
    name_to_key = {app.name: k for k, app in APPS.items()}
    # 类别名映射（支持简称）
    category_map = {
        "第三方销售": "第三方销售", "第三方": "第三方销售",
        "基金销售": "基金销售", "基金": "基金销售",
        "互联网理财": "互联网理财", "互联网": "互联网理财",
        "互联网保险": "互联网保险", "互联网保": "互联网保险",
        "财富管理": "财富管理", "财富": "财富管理",
        "券商": "券商", "证券": "券商",
        "保险": "保险",
        "期货": "期货",
        "国有大行": "国有大行", "国有银行": "国有大行", "国有": "国有大行",
        "股份制": "股份制", "股份制银行": "股份制",
        "政策性银行": "政策性银行", "政策性": "政策性银行", "政策银行": "政策性银行",
        "城商行": "城商行", "城市银行": "城商行",
        "农商行": "农商行", "农村银行": "农商行",
        "民营银行": "民营银行", "民营": "民营银行",
        "银行": "ALL_BANKS",  # 特殊：所有银行类别
    }

    # 常见机构简称映射（v7.2 BUG 修复：用户口语习惯 "招行/建行/工行" 应能识别）
    short_name_map = {
        # 银行
        "招行": "cmb", "招行银行": "cmb", "招商银行": "cmb",
        "工行": "icbc", "工商银行": "icbc",
        "农行": "abc", "农行银行": "abc", "农业银行": "abc",
        "中行": "boc", "中行银行": "boc", "中国银行": "boc",
        "建行": "ccb", "建行银行": "ccb", "建设银行": "ccb",
        "交行": "bocom", "交行银行": "bocom", "交通银行": "bocom",
        "邮储": "psbc", "邮政储蓄": "psbc", "邮储银行": "psbc",
        "民生": "cmbc", "民生银行": "cmbc",
        "兴业": "cib", "兴业银行": "cib",
        "浦发": "spdb", "浦发银行": "spdb",
        "中信": "citicbank", "中信银行": "citicbank",
        "光大": "cebbank", "光大银行": "cebbank",
        "华夏": "hxb", "华夏银行": "hxb",
        "平安": "pingan_bank", "平安银行": "pingan_bank",
        "广发": "cgb", "广发银行": "cgb",
        "浙商": "czbank", "浙商银行": "czbank",
        "渤海": "cbhb", "渤海银行": "cbhb",
        "恒丰": "hfbank", "恒丰银行": "hfbank",
        "微众": "webank", "微众银行": "webank",
        "网商": "mybank", "网商银行": "mybank",
        # 券商
        "中信证券": "citics",
        "海通": "haitong", "海通证券": "haitong",
        "国泰": "gtja", "国泰君安": "gtja",
        "招商证券": "cmschina",
        "广发证券": "gf_zq",
        "华泰": "htsc", "华泰证券": "htsc",
        "银河": "chinastock", "银河证券": "chinastock",
        "建投": "csc108", "中信建投": "csc108",
        "国信": "guosen", "国信证券": "guosen",
        # 基金销售
        "天天基金": "tiantian_fund", "天天": "tiantian_fund",
        "蛋卷": "danjuan", "蛋卷基金": "danjuan",
        "蚂蚁财富": "ant_fortune", "蚂蚁基金": "ant_fortune", "蚂蚁": "ant_fortune",
        "京东金融": "jd_finance", "京东": "jd_finance",
        "理财通": "qian_qq",
        "和讯网": "hexun", "和讯": "hexun",
        "东方财富": "eastmoney",
        # v7.4 新增（互联网保险/券商补充/期货补充/财富管理）
        "众安": "zhongan", "众安保险": "zhongan",
        "水滴": "shuidi", "水滴保": "shuidi",
        "慧择": "huize",
        "微保": "weibao", "wesure": "weibao",
        "东方财富证券": "dfzq_zq",
        "华鑫": "huaxin", "华鑫证券": "huaxin",
        "湘财": "xiangcai", "湘财证券": "xiangcai",
        "中银证券": "bosc_zq",
        "海通期货": "haitongqh",
        "银河期货": "yinheqh",
        "徽商期货": "huishangqh",
        "钜派": "jupai",
        "恒天": "hengtian", "恒天财富": "hengtian",
        "普信": "puxin", "普信资产": "puxin",
    }

    all_bank_cats = {"国有大行", "股份制", "政策性银行", "城商行", "农商行", "民营银行"}

    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        if part in APPS:
            result[part] = APPS[part]
        elif part in name_to_key:
            k = name_to_key[part]
            result[k] = APPS[k]
        elif part in category_map:
            cat = category_map[part]
            if cat == "ALL_BANKS":
                for k, app in APPS.items():
                    if app.category in all_bank_cats:
                        result[k] = app
            else:
                for k, app in APPS.items():
                    if app.category == cat:
                        result[k] = app
        elif part in short_name_map:
            # v7.2 BUG 修复：常见简称（如"招行"/"建行"/"工行"）能直接匹配
            k = short_name_map[part]
            if k in APPS:
                result[k] = APPS[k]
        elif part in PRESET_ALIASES:
            # BUG FIX(v7.5-11): PRESET_ALIASES 定义了却从没人查 —— 只有 run.py
            # 自己在调用前展开，任何其它调用方传 "推荐"/"小白"/"主流" 都会撞到
            # "未识别的APP或类别" 然后返回空。
            # 注意必须放在 category_map / name_to_key 之后兜底：别名里的
            # "基金销售"/"第三方" 与类别名重名，若前置展开会把「整个类别 18 家」
            # 缩水成「预设子集」，属行为回退。
            for k in get_preset_apps(PRESET_ALIASES[part]):
                if k in APPS:
                    result[k] = APPS[k]
        else:
            _warn(f"  ⚠️ 未识别的APP或类别: {part}")
    return result


# ============================================================
# v8 多数据源注册表（惰性加载，避免循环导入）
# ============================================================
_EXTRA_REGISTRIES = ("registry_websites", "registry_media", "registry_forums", "registry_social")


def _load_extra_configs() -> List[AppConfig]:
    """加载各数据源注册表模块的配置（惰性导入，模块不存在时跳过）"""
    configs: List[AppConfig] = []
    for mod_name in _EXTRA_REGISTRIES:
        try:
            mod = __import__(mod_name, fromlist=["*"])
        except ImportError:
            continue
        for attr in ("WEBSITE_CONFIGS", "MEDIA_CONFIGS", "FORUM_CONFIGS", "SOCIAL_CONFIGS", "EXTRAS"):
            cfg = getattr(mod, attr, None)
            if cfg:
                configs.extend(cfg)
    return configs


def all_configs() -> Dict[str, AppConfig]:
    """全部数据源（app + website + media + forum + social）"""
    merged = dict(APPS)
    for cfg in _load_extra_configs():
        # website_of 复用既有 app 的 url
        if cfg.website_of and (not cfg.url or cfg.url == ""):
            base = APPS.get(cfg.website_of)
            if base:
                cfg = AppConfig(**{**cfg.__dict__, "url": base.url})
        merged[cfg.key] = cfg
    return merged


SOURCE_TYPE_CN = {
    "app": "APP", "website": "官网", "media": "媒体",
    "forum": "论坛", "social": "自媒体",
}
_SOURCE_TYPE_ORDER = ["app", "website", "media", "forum", "social"]


def source_stats() -> Dict[str, object]:
    """数据源计数唯一真源。

    文档（SKILL.md / agents/openai.yaml）里任何"多少个源"的数字都必须由这里
    得出，不得手写 —— scripts/selfcheck.py 会反向对账，不一致即 FAIL。
    历史教训：v10.7 文档写 274、openai.yaml 写 210、参考文件段写 151，
    而注册表实际是 272。
    """
    srcs = all_configs()
    by_type = Counter(c.source_type for c in srcs.values())
    by_category = Counter(c.category for c in srcs.values())
    by_scrapable = Counter(c.scrapable for c in srcs.values())
    searchable = sum(1 for c in srcs.values()
                     if c.search_url and c.search_url.strip())
    parts = [f"{by_type.get(t, 0)} {SOURCE_TYPE_CN.get(t, t)}"
             for t in _SOURCE_TYPE_ORDER if by_type.get(t)]
    return {
        "total": len(srcs),
        "by_source_type": dict(by_type),
        "by_category": dict(by_category),
        "by_scrapable": dict(by_scrapable),
        "app_count": by_type.get("app", 0),
        "scrapable_count": len(srcs) - by_scrapable.get("none", 0),
        "searchable_count": searchable,
        "headline": f"{len(srcs)} 个数据源（{' + '.join(parts)}）",
    }


def get_source_url(config: AppConfig) -> str:
    """解析数据源 URL：website_of 关联的 app 优先，其次自身 url"""
    if config.url and config.url != "":
        return config.url
    if config.website_of:
        base = APPS.get(config.website_of)
        if base and base.url:
            return base.url
    return config.url


# ============================================================
# v8：多数据源解析（resolve_apps 的泛化，支持媒体/论坛/自媒体/基金公司）
# ============================================================
def resolve_sources(spec: str) -> Dict[str, AppConfig]:
    """解析数据源（v11 统一入口：合并 APP 类别/简称 + v8 外源类别 + 预设）

    spec: "all" / "第三方销售,券商,银行" / "基金销售" / "财经媒体" /
          "招行" / "天天基金" / "full_market" / 逗号多选
    """
    if spec.strip().lower() == "all":
        return all_configs()

    sources = all_configs()
    result: Dict[str, AppConfig] = {}

    # 名称 → key
    name_to_key = {c.name: k for k, c in sources.items()}

    # 新增类别名映射（与 resolve_apps 的 category_map 同风格）
    extra_category_map = {
        "基金公司": "基金公司", "基金公司官网": "基金公司",
        "财经媒体": "财经媒体", "媒体": "财经媒体", "新闻媒体": "财经媒体",
        "财经论坛": "财经论坛", "论坛": "财经论坛", "股吧": "财经论坛",
        "自媒体": "自媒体", "social": "自媒体", "社交平台": "自媒体",
        "官网": "官网深爬", "官网深爬": "官网深爬", "机构官网": "官网深爬",
    }
    # 媒体简称 → key（同 short_name_map 风格）
    media_short_map = {
        "中国证券报": "csb_cn", "证券时报": "stcn", "上海证券报": "cnstock",
        "证券日报": "zqrb", "中国基金报": "chinafund_cn", "财联社": "cls",
        "第一财经": "yicai", "金融界": "jrj",
        "东方财富股吧": "guba_eastmoney", "天天基金吧": "fundbar",
        "雪球讨论": "xueqiu_disc", "知乎": "zhihu_fin", "贴吧": "tieba_fund",
    }

    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        # v11: 预设名（含中文别名）在逗号组合的任意位置都展开
        if part in PRESET_ALIASES:
            for k in get_preset_apps(PRESET_ALIASES[part]):
                if k in sources:
                    result[k] = sources[k]
            continue
        if part in sources:
            result[part] = sources[part]
        elif part in name_to_key:
            result[name_to_key[part]] = sources[name_to_key[part]]
        elif part in extra_category_map:
            cat = extra_category_map[part]
            for k, c in sources.items():
                if c.category == cat:
                    result[k] = c
        elif part in media_short_map:
            k = media_short_map[part]
            if k in sources:
                result[k] = sources[k]
        elif part in APPS:
            # 兜底：现有 app key
            result[part] = APPS[part]
        elif part in {app.name for app in APPS.values()}:
            k = name_to_key[part]
            result[k] = sources[k]
        else:
            # v11: APP 类别与简称统一由 resolve_apps 提供（单一真源，避免两处映射漂移）
            legacy = resolve_apps(part)
            if legacy:
                for k, cfg in legacy.items():
                    if k in sources:
                        result[k] = sources[k]
            else:
                _warn(f"  ⚠️ 未识别的数据源或类别: {part}")
    return result


if __name__ == "__main__":
    st = source_stats()
    print(f"数据源总计: {st['headline']}")
    print(f"可爬（排除 none）: {st['scrapable_count']}")
    print(f"APP 注册表: {len(APPS)}")
    print("=" * 70)
    for cat in CATEGORY_ORDER:
        apps = get_apps_by_category(cat)
        if not apps:
            continue
        full = sum(1 for a in apps.values() if a.scrapable == "full")
        partial = sum(1 for a in apps.values() if a.scrapable == "partial")
        none = sum(1 for a in apps.values() if a.scrapable == "none")
        print(f"\n【{cat}】({len(apps)}家) ✅{full} 🟡{partial} ❌{none}")
        for app in apps.values():
            emoji = {"full": "✅", "partial": "🟡", "none": "❌"}[app.scrapable]
            print(f"  {emoji} {app.name}")
