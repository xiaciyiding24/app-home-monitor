# 各APP页面元素选择器配置说明

> 本文档说明 `scripts/app_registry.py` 中各APP的 CSS 选择器配置，
> 以及选择器失效时的调试方法。

> ⚠️ **本表仅覆盖深度调研过的少数 APP 特殊配置**。`app_registry.py` 已扩展到 150+ 家，
> 多数遵循「按类别自动填充统一选择器模板」原则（见 `app_registry.py` 中的
> `_CATEGORY_SELECTORS`），不再为每家单独配置。
> - **国有大行/股份制/政策性银行/城商行/农商行/民营银行** → 沿用 `_BANK_PRODUCT_SEL / _BANK_CAROUSEL_SEL` 通用模板
> - **券商/期货/财富管理** → 沿用 `_BROKER_PRODUCT_SEL / _BROKER_CAROUSEL_SEL`
> - **保险/互联网保险** → 沿用 `_INSURANCE_PRODUCT_SEL / _INSURANCE_CAROUSEL_SEL`
> - **第三方销售/基金销售/互联网理财** → 沿用 `_BROKER_*` 模板（少量特殊覆盖见下文说明）

> **完整 APP 清单获取**（含每家的 url/scrapable 评级）：
> ```
> python scripts/run.py --list-apps
> ```

## 选择器字段说明

每个APP配置包含两个选择器字段：
- `product_selector`：推荐产品的CSS选择器（多个用逗号分隔）
- `carousel_selector`：轮播广告图的CSS选择器（多个用逗号分隔）

## 选择器配置原则

1. **多选择器兜底**：每个字段配置多个选择器（逗号分隔），按顺序尝试，任一命中即可
2. **通用选择器兜底**：`scraper.py` 内置通用启发式提取，选择器全部失效时自动兜底
3. **轮播图兜底**：`carousel_extractor.py` 内置15+常见轮播选择器，配置选择器失效时自动尝试

## 各APP选择器配置

### 第三方销售

| APP | product_selector | carousel_selector | 备注 |
|-----|------------------|-------------------|------|
| 天天基金 | .fund_ul li, .hp_lb_nvidia a, .jjxq .item | .banner_box img, .swiper-slide img, #top_banner img | 静态HTML可见 |
| 蚂蚁财富 | (空) | (空) | 不可爬 |
| 京东金融 | .floor-item, .product-item, .goods-list li | .banner img, .swiper-slide img, .carousel img | SPA需JS渲染 |

### 券商

| APP | product_selector | carousel_selector | 备注 |
|-----|------------------|-------------------|------|
| 中信证券 | .product-list li, .fund-item, .info-list a | .banner img, .swiper-slide img, .carousel img | 静态HTML |
| 海通证券 | .product-item, .fund-list li, .info-list a | .banner img, .swiper-slide img | JS渲染SPA |
| 银河证券 | .product-item, .fund-list li, .info-list a | .banner img, .swiper-slide img | JS渲染SPA |

### 国有大行

| APP | product_selector | carousel_selector | 备注 |
|-----|------------------|-------------------|------|
| 工商银行 | .pro-list li, .prd-item, .banner-text | .banner img, .swiper-slide img, .focus img | 基金/保险需登录 |
| 农业银行 | .pro-list li, .prd-item, .product-list a | .banner img, .swiper-slide img, .focus img | 静态可爬 |
| 中国银行 | .pro-list li, .prd-item, .product-list a | .banner img, .swiper-slide img, .focus img | 数据质量高 |
| 建设银行 | .pro-list li, .prd-item, .search-hot a | .banner img, .swiper-slide img | 轮播纯图片需OCR |
| 交通银行 | .pro-list li, .prd-item, .product-list a | .banner img, .swiper-slide img | 轮播JS渲染需OCR |
| 邮政储蓄银行 | .pro-list li, .prd-item, .fund-list li | .banner img, .swiper-slide img, .focus img | 数据最丰富 |

### 股份制

| APP | product_selector | carousel_selector | 备注 |
|-----|------------------|-------------------|------|
| 招商银行 | .pro-list li, .prd-item, .feature-item | .banner img, .swiper-slide img, .focus img | 静态可爬 |
| 兴业银行 | .pro-list li, .prd-item, .platform-item | .banner img, .swiper-slide img | 板块入口需深入 |
| 民生银行 | .pro-list li, .prd-item, .hot-product a | .banner img, .swiper-slide img, .focus img | 静态可爬 |

## 选择器失效调试方法

当某个APP提取不到产品或轮播图时，按以下步骤调试：

### 1. 有头模式运行，观察页面

```
python scripts/run.py --apps "天天基金" --no-headless
```

### 2. 用浏览器开发者工具检查元素

打开对应APP官网，F12开发者工具，用元素选择器检查：
- 推荐产品区域的class/id
- 轮播图img标签的class和父级容器

### 3. 更新 app_registry.py

在 `scripts/app_registry.py` 中找到对应APP，更新 `product_selector` 或 `carousel_selector`。

### 4. 通用兜底机制

即使选择器全部失效，`scraper.py` 的 `_heuristic_extract_products` 会基于关键词（基金/理财/保险/收益等）启发式提取产品；`carousel_extractor.py` 的 `CAROUSEL_SELECTORS` 会尝试15+常见轮播选择器。因此通常不会完全提取不到内容。

## 注意事项

- 各金融网站会不定期改版，选择器可能失效，需定期检查
- JS渲染的APP（海通/银河/建行/交行）需确保Playwright执行JS（`needs_js=True`）
- 轮播图为纯图片的APP（建行/交行），广告语依赖OCR+视觉模型，选择器只负责定位图片
