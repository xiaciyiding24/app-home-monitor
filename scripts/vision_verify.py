# -*- coding: utf-8 -*-
"""
vision_verify.py - 视觉模型校验（对OCR低置信度结果做多模态LLM校验）

当OCR置信度低于阈值时，调用多模态视觉模型（OpenAI兼容API）对广告图做识别，
同时提取广告语和产品信息。视觉模型精度更高（95%+），作为OCR的校验补充。

环境变量配置：
  VISION_API_KEY   - API密钥
  VISION_API_BASE  - API基础URL（如 https://open.bigmodel.cn/api/paas/v4）
  VISION_MODEL     - 视觉模型名（如 glm-4v / gpt-4o / claude-3-5-sonnet）

缺失时降级为纯OCR，在Word中标注"视觉校验未启用"。
"""

import os
import io
import base64
import hashlib
import json
import random
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Dict, List, Optional

# 视觉模型环境变量
VISION_API_KEY = os.environ.get("VISION_API_KEY", "")
VISION_API_BASE = os.environ.get("VISION_API_BASE", "https://open.bigmodel.cn/api/paas/v4")
VISION_MODEL = os.environ.get("VISION_MODEL", "glm-4v")
# v10: 并发与重试配置
VISION_WORKERS = int(os.environ.get("VISION_WORKERS", "5"))   # 并发数
VISION_RETRIES = int(os.environ.get("VISION_RETRIES", "2"))   # 失败重试次数
VISION_MAX_EDGE = 1568                                        # 图片长边压缩上限（降 token）
VISION_TIMEOUT_SEC = float(os.environ.get("VISION_TIMEOUT", "60"))  # v10.3: API 超时（默认 SDK 600s 会拖垮并发批量）

# v10: 校验结果缓存目录（以图片 hash 为键，跨 run 复用避免重复付费调用）
_SKILL_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VISION_CACHE_DIR = os.path.join(_SKILL_DIR, "data", "vision_cache")

# 提示词：要求视觉模型提取广告语和产品信息
VISION_PROMPT = """请仔细分析这张金融APP首页轮播广告图，提取以下信息并以JSON格式返回：
{
  "ad_slogan": "广告语/宣传文案（图中所有文字内容，按阅读顺序）",
  "product_name": "推荐的产品或服务名称（如有）",
  "product_type": "产品类型（基金/保险/理财/信用卡/贷款/活动推广/其他）",
  "call_to_action": "行动号召语（如'立即购买''点击了解'等，如有）",
  "description": "对广告图内容的简要描述"
}
只返回JSON，不要其他内容。如果某字段无法识别则填空字符串。"""

# v10: product_type 枚举白名单（schema 校验）
VALID_PRODUCT_TYPES = {"基金", "保险", "理财", "信用卡", "贷款", "活动推广", "其他"}

# v10.1: 页面截图分析 prompt（截图兜底帧是整页/轮播区截图，不是单张广告图，
# 用此 prompt 避免按"单张广告"误判）
PAGE_SHOT_PROMPT = """请分析这张金融 APP 页面截图（可能包含轮播广告区、推荐位、导航等），
提取图中出现的广告/推广信息，以 JSON 返回：
{
  "ad_slogan": "图中最突出的广告语/宣传文案（如有多条按重要程度合并）",
  "product_name": "主推的产品或服务名称（如有）",
  "product_type": "产品类型（基金/保险/理财/信用卡/贷款/活动推广/其他）",
  "call_to_action": "行动号召语（如'立即购买''点击了解'等，如有）",
  "description": "对截图内容的简要描述（含轮播/推荐位布局）"
}
只返回JSON，不要其他内容。无法识别的字段填空字符串。"""


def is_vision_available() -> bool:
    """检查视觉模型API是否可用

    BUG FIX(v7.5-15): 曾用 bool(VISION_API_KEY) 不去空白 —— Windows 下
    `set VISION_API_KEY= ` 会存进一个空格，判为可用后每一帧都发请求吃 401。
    commentary_engine.llm_summary_available 早已正确 .strip()，此处对齐。
    """
    return bool((VISION_API_KEY or "").strip())


def _image_cache_key(image_path: str) -> str:
    """v10: 图片内容 hash（缓存键）。"""
    try:
        h = hashlib.md5()
        with open(image_path, "rb") as f:
            for chunk in iter(lambda: f.read(65536), b""):
                h.update(chunk)
        return h.hexdigest()
    except Exception:
        return ""


def _load_vision_cache(image_path: str) -> Optional[Dict]:
    """v10: 读取校验结果缓存（同图跨 run 复用，省 API 调用）。"""
    key = _image_cache_key(image_path)
    if not key:
        return None
    cache_file = os.path.join(VISION_CACHE_DIR, f"{key}.json")
    if os.path.exists(cache_file):
        try:
            data = json.loads(open(cache_file, encoding="utf-8").read())
            if data.get("verified"):
                return data
        except Exception:
            pass
    return None


def _save_vision_cache(image_path: str, data: Dict):
    """v10: 写入校验结果缓存。"""
    key = _image_cache_key(image_path)
    if not key:
        return
    try:
        os.makedirs(VISION_CACHE_DIR, exist_ok=True)
        cache_file = os.path.join(VISION_CACHE_DIR, f"{key}.json")
        payload = {
            "ad_slogan": data.get("ad_slogan", ""),
            "product_name": data.get("product_name", ""),
            "product_type": data.get("product_type", ""),
            "call_to_action": data.get("call_to_action", ""),
            "description": data.get("description", ""),
            "verified": data.get("verified", False),
            "ts": int(time.time()),
        }
        with open(cache_file, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False)
    except Exception:
        pass


def _prepare_image(image_path: str) -> str:
    """v10: 图片压缩为 base64 data URI（长边 ≤1568，降 token/提速）。

    v10.3 修复: 模式转换提前到 resize 之前——P/RGBA 模式先 convert("RGB")
    再 LANCZOS 缩放，避免调色板图缩放伪影/异常。
    """
    try:
        from PIL import Image
        img = Image.open(image_path)
        # 统一转 JPEG（webp 等格式部分模型不支持）；转换必须在 resize 之前
        if img.mode in ("RGBA", "P", "LA"):
            img = img.convert("RGB")
        w, h = img.size
        longest = max(w, h)
        if longest > VISION_MAX_EDGE:
            scale = VISION_MAX_EDGE / longest
            img = img.resize((int(w * scale), int(h * scale)), Image.LANCZOS)
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=90)
        b64 = base64.b64encode(buf.getvalue()).decode("utf-8")
        return f"data:image/jpeg;base64,{b64}"
    except Exception:
        # 压缩失败回退原图 base64（v10.3 修复: with 管理句柄）
        with open(image_path, "rb") as f:
            return f"data:image/jpeg;base64,{base64.b64encode(f.read()).decode('utf-8')}"


def _get_image_mime(image_path: str) -> str:
    """根据扩展名获取MIME类型"""
    ext = os.path.splitext(image_path)[1].lower()
    return {
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".png": "image/png",
        ".gif": "image/gif",
        ".webp": "image/webp",
        ".bmp": "image/bmp",
    }.get(ext, "image/jpeg")


def _validate_parsed(parsed: Dict) -> Dict:
    """v10: schema 校验（product_type 枚举白名单，字段长度限制）。"""
    cleaned = dict(parsed)
    ptype = (cleaned.get("product_type") or "").strip()
    if ptype and ptype not in VALID_PRODUCT_TYPES:
        cleaned["product_type"] = "其他"
    for field in ("ad_slogan", "product_name", "call_to_action", "description"):
        val = (cleaned.get(field) or "").strip()
        cleaned[field] = val[:200]
    return cleaned


def verify_image(image_path: str, ocr_text: str = "",
                 use_cache: bool = True,
                 is_page_shot: bool = False) -> Dict:
    """用视觉模型校验单张广告图

    v10 增强：
    - 图片压缩（长边 ≤1568）降 token
    - 失败指数退避重试（默认 2 次）
    - 结果按图片 hash 缓存（跨 run 复用，省 API 调用）
    - product_type 枚举白名单 schema 校验

    v10.1 增强：
    - is_page_shot=True 时使用整页截图 prompt（截图兜底帧适用，
      避免"单张广告图"prompt 对整页截图误判）

    Args:
        image_path: 广告图文件路径
        ocr_text: OCR已提取的文字（作为参考传给视觉模型）
        use_cache: 是否使用结果缓存（默认 True）
        is_page_shot: v10.1 是否为页面/轮播区截图（默认 False）

    Returns:
        {
            "ad_slogan": str,
            "product_name": str,
            "product_type": str,
            "call_to_action": str,
            "description": str,
            "verified": bool,
            "error": str or None,
            "cached": bool
        }
    """
    result = {
        "ad_slogan": "",
        "product_name": "",
        "product_type": "",
        "call_to_action": "",
        "description": "",
        "verified": False,
        "error": None,
        "cached": False,
    }

    if not is_vision_available():
        result["error"] = "视觉模型API未配置（设置 VISION_API_KEY 环境变量以启用）"
        return result

    if not os.path.exists(image_path):
        result["error"] = f"图片文件不存在: {image_path}"
        return result

    # v10: 缓存命中直接返回
    if use_cache:
        cached = _load_vision_cache(image_path)
        if cached:
            result.update({
                "ad_slogan": cached.get("ad_slogan", ""),
                "product_name": cached.get("product_name", ""),
                "product_type": cached.get("product_type", ""),
                "call_to_action": cached.get("call_to_action", ""),
                "description": cached.get("description", ""),
                "verified": cached.get("verified", False),
                "cached": True,
            })
            return result

    try:
        from openai import OpenAI
    except ImportError:
        result["error"] = "openai库未安装，请运行 pip install openai"
        return result

    client = OpenAI(api_key=VISION_API_KEY, base_url=VISION_API_BASE,
                    timeout=VISION_TIMEOUT_SEC)
    data_uri = _prepare_image(image_path)

    # v10.1: 页面截图模式用专用 prompt
    prompt = PAGE_SHOT_PROMPT if is_page_shot else VISION_PROMPT
    # 构造多模态消息
    user_content = [
        {"type": "image_url", "image_url": {"url": data_uri}},
        {"type": "text",
         "text": prompt + (f"\n\n参考OCR结果（可能有误）：{ocr_text}" if ocr_text else "")},
    ]

    # v10: 失败指数退避重试
    last_error: Optional[str] = None
    for attempt in range(VISION_RETRIES + 1):
        try:
            response = client.chat.completions.create(
                model=VISION_MODEL,
                messages=[{"role": "user", "content": user_content}],
                temperature=0.1,
                max_tokens=800,
            )

            # v10.3 修复: message.content 可能为 None（安全过滤/token 用尽），or "" 防 AttributeError
            content = (response.choices[0].message.content or "").strip()
            # 尝试解析JSON（模型可能返回带```json标记的内容）
            if "```json" in content:
                content = content.split("```json")[1].split("```")[0].strip()
            elif "```" in content:
                content = content.split("```")[1].split("```")[0].strip()

            parsed = json.loads(content)
            parsed = _validate_parsed(parsed)
            result.update({
                "ad_slogan": parsed.get("ad_slogan", ""),
                "product_name": parsed.get("product_name", ""),
                "product_type": parsed.get("product_type", ""),
                "call_to_action": parsed.get("call_to_action", ""),
                "description": parsed.get("description", ""),
                "verified": True,
            })
            break

        except json.JSONDecodeError:
            # JSON解析失败，尝试直接用原始内容作为广告语
            # BUG FIX(v7.5-22): 曾无条件 verified=True —— 即使 content 为空
            # （模型什么都没返回）也标成"已校验"，调用方 run.py 看到 vision_result
            # 已设就不再重试，一条空结果被当成有效校验结果写进报告。
            # 现在只有真的拿到文本才算校验通过。
            raw = (content or "").strip()
            result["ad_slogan"] = raw
            result["verified"] = bool(raw)
            result["error"] = ("视觉模型返回非JSON，已用原始文本作为广告语"
                               if raw else "视觉模型返回空内容，未能校验")
            break
        except Exception as e:
            last_error = str(e)
            if attempt < VISION_RETRIES:
                time.sleep((2 ** attempt) + random.uniform(0.3, 1.0))
                continue
            result["error"] = f"视觉模型调用失败: {last_error}"

    # v10: 写缓存（校验成功时）
    if use_cache and result.get("verified"):
        _save_vision_cache(image_path, result)

    return result


def verify_batch(items: List[Dict], max_workers: int = 0,
                 use_cache: bool = True) -> List[Dict]:
    """批量校验（v10: ThreadPoolExecutor 并发，默认 VISION_WORKERS 线程）

    items: [{"image_path": str, "ocr_text": str, "needs_vision_verify": bool}, ...]
    仅对 needs_vision_verify=True 的项调用视觉模型；OCR 置信度足够的直接跳过。
    """
    workers = max_workers or VISION_WORKERS
    results: List[Dict] = [None] * len(items)  # 按输入序占位

    need_verify = []
    for i, item in enumerate(items):
        if not item.get("needs_vision_verify", False):
            # OCR置信度足够，无需视觉校验
            results[i] = {
                "ad_slogan": item.get("ocr_text", ""),
                "verified": False,
                "skipped": True,
                "error": None,
                "cached": False,
            }
        else:
            need_verify.append((i, item))

    if need_verify:
        def _one(idx_item):
            idx, item = idx_item
            print(f"  视觉校验 [{idx+1}/{len(items)}]: {os.path.basename(item['image_path'])}")
            return idx, verify_image(item["image_path"], item.get("ocr_text", ""),
                                     use_cache=use_cache)

        with ThreadPoolExecutor(max_workers=min(workers, 8)) as ex:
            futures = [ex.submit(_one, pair) for pair in need_verify]
            for fut in as_completed(futures):
                try:
                    idx, r = fut.result()
                    results[idx] = r
                    if r.get("verified"):
                        print(f"    广告语: {r['ad_slogan'][:50]}...")
                    elif r.get("error"):
                        print(f"    错误: {r['error']}")
                except Exception as e:
                    print(f"    校验异常: {e}")

    return results


def check_vision_environment() -> Dict:
    """检查视觉模型环境（供SKILL.md运行时检测调用）"""
    status = {
        "vision_enabled": is_vision_available(),
        "api_base": VISION_API_BASE,
        "model": VISION_MODEL,
        "openai_installed": False,
        "error": None,
    }
    try:
        import openai
        status["openai_installed"] = True
    except ImportError:
        status["error"] = "openai库未安装"
    if not is_vision_available():
        if not status["error"]:
            status["error"] = "VISION_API_KEY未设置（可选，缺失时降级纯OCR）"
    return status


if __name__ == "__main__":
    print("视觉模型环境检查：")
    status = check_vision_environment()
    for k, v in status.items():
        print(f"  {k}: {v}")
    if not status["vision_enabled"]:
        print("\n启用视觉校验（可选）：")
        print("  export VISION_API_KEY=<your-api-key>")
        print("  export VISION_API_BASE=https://open.bigmodel.cn/api/paas/v4  # 智谱GLM-4V")
        print("  export VISION_MODEL=glm-4v")
        print("  未配置时将降级为纯OCR")
