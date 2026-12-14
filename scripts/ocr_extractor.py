# -*- coding: utf-8 -*-
"""
ocr_extractor.py - 轮播广告图OCR提取广告语

使用 Tesseract（chi_sim+eng）对轮播广告图做OCR，提取图中的广告语文字。
返回 {text, confidence}，置信度低于阈值的标记为"需视觉模型校验"。

依赖：系统安装 Tesseract OCR + chi_sim.traineddata
  - Windows: https://github.com/UB-Mannheim/tesseract/wiki
  - 安装后需将 tesseract.exe 路径配置到 PATH 或通过 TESSERACT_CMD 环境变量指定
"""

import hashlib
import json
import os
import re
import sys
import time
import unicodedata
from typing import Dict, List, Optional

try:
    import pytesseract
    from PIL import Image, ImageEnhance, ImageFilter
    OCR_AVAILABLE = True
except ImportError:
    OCR_AVAILABLE = False

# Tesseract 可执行文件路径（通过环境变量或默认PATH查找）
TESSERACT_CMD = os.environ.get("TESSERACT_CMD", "")

# 置信度阈值：低于此值的OCR结果标记为"需视觉模型校验"
CONFIDENCE_THRESHOLD = 60.0
# v10: 逐词低置信度阈值（低于此值的词视为可疑，占比高时强制校验）
WORD_CONF_THRESHOLD = 40.0

# v10: OCR 结果缓存目录（以图片内容 hash 为键，跨 run 复用）
_SKILL_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OCR_CACHE_DIR = os.path.join(_SKILL_DIR, "data", "ocr_cache")


def _ensure_tesseract():
    """确保Tesseract可用，配置可执行文件路径和tessdata"""
    global OCR_AVAILABLE
    if not OCR_AVAILABLE:
        return False
    if TESSERACT_CMD:
        pytesseract.pytesseract.tesseract_cmd = TESSERACT_CMD

    # 检测skill目录下的自定义tessdata（含chi_sim），设置TESSDATA_PREFIX
    skill_tessdata = os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "assets", "tessdata"
    )
    if os.path.exists(os.path.join(skill_tessdata, "chi_sim.traineddata")):
        try:
            # 如果路径含非ASCII字符（如中文），复制到临时英文目录
            # 避免tesseract输出路径时用GBK编码导致pytesseract UTF-8解码失败
            if not skill_tessdata.isascii():
                import tempfile
                import shutil as _shutil
                tmp_tessdata = os.path.join(
                    tempfile.gettempdir(), "app_home_monitor_tessdata", "tessdata"
                )
                os.makedirs(tmp_tessdata, exist_ok=True)
                for f in os.listdir(skill_tessdata):
                    if f.endswith('.traineddata'):
                        dst = os.path.join(tmp_tessdata, f)
                        if not os.path.exists(dst):
                            _shutil.copy(os.path.join(skill_tessdata, f), dst)
                # tesseract 5.x: TESSDATA_PREFIX 指向 tessdata 目录本身
                os.environ["TESSDATA_PREFIX"] = tmp_tessdata
            else:
                os.environ["TESSDATA_PREFIX"] = skill_tessdata
        except Exception:
            pass

    try:
        # 测试tesseract是否可调用
        pytesseract.get_tesseract_version()
        return True
    except Exception:
        # 尝试Windows常见安装路径自动检测
        windows_paths = [
            r"C:\Program Files\Tesseract-OCR\tesseract.exe",
            r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
            os.path.join(os.environ.get("LOCALAPPDATA", ""), "Tesseract-OCR", "tesseract.exe"),
        ]
        for path in windows_paths:
            if os.path.exists(path):
                pytesseract.pytesseract.tesseract_cmd = path
                try:
                    pytesseract.get_tesseract_version()
                    return True
                except Exception:
                    continue
        return False


def preprocess_image(image_path: str) -> "Image.Image":
    """图片预处理以提升OCR精度（v7.5 增强）

    流程：
    - 转灰度
    - 自适应放大（小图2x，大图1.5x，避免过度放大噪声）
    - 对比度增强
    - 轻度锐化
    - 自适应二值化（对低对比度广告图效果显著）
    """
    img = Image.open(image_path)
    # 转灰度
    if img.mode != "L":
        img = img.convert("L")
    # 自适应放大：小图放大更多，大图适度放大
    w, h = img.size
    if w < 400 or h < 200:
        scale = 2.5  # 小图需要更大放大
    elif w > 1200:
        scale = 1.5  # 大图避免过度放大
    else:
        scale = 2.0
    img = img.resize((int(w * scale), int(h * scale)), Image.LANCZOS)
    # 对比度增强
    enhancer = ImageEnhance.Contrast(img)
    img = enhancer.enhance(1.5)
    # 轻度锐化
    img = img.filter(ImageFilter.SHARPEN)
    # 自适应二值化：提升低对比度文字的识别率
    try:
        import numpy as np
        arr = np.array(img)
        # 使用局部均值阈值（简化版自适应阈值）
        # 对于广告图（通常文字颜色与背景对比明显），全局 Otsu 阈值效果好
        threshold = _otsu_threshold(arr)
        if threshold > 0:
            # 只在对比度较低时应用二值化
            std_dev = arr.std()
            if std_dev < 60:  # 低对比度图片
                arr = ((arr > threshold) * 255).astype(arr.dtype)
                img = Image.fromarray(arr)
    except ImportError:
        pass  # numpy not available, skip adaptive threshold
    return img


def _otsu_threshold(arr) -> int:
    """计算 Otsu 全局最优阈值"""
    try:
        import numpy as np
        hist, _ = np.histogram(arr.flatten(), bins=256, range=(0, 256))
        total = arr.size
        sum_total = np.sum(np.arange(256) * hist)
        sum_bg = 0.0
        weight_bg = 0
        max_variance = 0.0
        threshold = 0
        for t in range(256):
            weight_bg += hist[t]
            if weight_bg == 0:
                continue
            weight_fg = total - weight_bg
            if weight_fg == 0:
                break
            sum_bg += t * hist[t]
            mean_bg = sum_bg / weight_bg
            mean_fg = (sum_total - sum_bg) / weight_fg
            variance = weight_bg * weight_fg * (mean_bg - mean_fg) ** 2
            if variance > max_variance:
                max_variance = variance
                threshold = t
        return threshold
    except Exception:
        return 0


def _normalize_ocr_text(text: str) -> str:
    """v10: OCR 文本归一化（NFKC 全半角统一 + 去多余空白 + 去噪声符号）。"""
    if not text:
        return ""
    text = unicodedata.normalize("NFKC", text)
    # 全角空格/不间断空格 → 半角
    text = text.replace("\u3000", " ").replace("\xa0", " ")
    # 压缩连续空白
    text = re.sub(r"[ \t]+", " ", text)
    # 去除行首尾噪声符号（·|—|● 等装饰符）
    text = re.sub(r"^[\s·•|｜—\-_*●○◆◇【】]+", "", text)
    text = re.sub(r"[\s·•|｜—\-_*●○◆◇【】]+$", "", text)
    return text.strip()


def _image_cache_key(image_path: str) -> str:
    """v10: 图片内容 hash（缓存键）。读取失败返回空串（不缓存）。"""
    try:
        h = hashlib.md5()
        with open(image_path, "rb") as f:
            for chunk in iter(lambda: f.read(65536), b""):
                h.update(chunk)
        return h.hexdigest()
    except Exception:
        return ""


def _load_ocr_cache(image_path: str) -> Optional[Dict]:
    """v10: 按图片 hash 读取 OCR 缓存（跨 run 复用，避免重复识别）。"""
    key = _image_cache_key(image_path)
    if not key:
        return None
    cache_file = os.path.join(OCR_CACHE_DIR, f"{key}.json")
    if os.path.exists(cache_file):
        try:
            # v10.3 修复: with 管理句柄（并发 OCR 线程同读缓存时避免句柄堆积）
            with open(cache_file, encoding="utf-8") as f:
                data = json.loads(f.read())
            if data.get("text") is not None:
                return data
        except Exception:
            pass
    return None


def _save_ocr_cache(image_path: str, data: Dict):
    """v10: 写入 OCR 缓存。"""
    key = _image_cache_key(image_path)
    if not key:
        return
    try:
        os.makedirs(OCR_CACHE_DIR, exist_ok=True)
        cache_file = os.path.join(OCR_CACHE_DIR, f"{key}.json")
        payload = {
            "text": data.get("text", ""),
            "confidence": data.get("confidence", 0.0),
            "needs_vision_verify": data.get("needs_vision_verify", True),
            "ts": int(time.time()),
        }
        with open(cache_file, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False)
    except Exception:
        pass


def _detect_orientation(img: "Image.Image") -> int:
    """v10: OSD 方向检测，返回需旋转角度（0/90/180/270）。失败返回 0。"""
    try:
        osd = pytesseract.image_to_osd(img)
        m = re.search(r"Rotate:\s*(\d+)", osd)
        return int(m.group(1)) if m else 0
    except Exception:
        return 0


def _ocr_single_channel(img: "Image.Image", lang: str, psm: int) -> Dict:
    """v10: 单通道 OCR（指定 psm），返回 {text, confidence, raw_data, low_conf_ratio}。"""
    data = pytesseract.image_to_data(
        img, lang=lang, config=f"--psm {psm}",
        output_type=pytesseract.Output.DICT)

    lines: Dict[int, List[str]] = {}
    confidences: List[int] = []
    low_conf_words = 0
    total_words = 0
    raw_data = []
    n = len(data["text"])
    for i in range(n):
        text = data["text"][i].strip()
        conf = int(data["conf"][i])
        if text and conf >= 0:
            line_num = data["line_num"][i]
            if line_num not in lines:
                lines[line_num] = []
            lines[line_num].append(text)
            confidences.append(conf)
            total_words += 1
            # v10: 逐词置信度过滤信号
            if conf < WORD_CONF_THRESHOLD:
                low_conf_words += 1
            raw_data.append({
                "text": text,
                "confidence": conf,
                "block": data["block_num"][i],
                "line": line_num,
            })

    line_texts = []
    for line_num in sorted(lines.keys()):
        line_texts.append(" ".join(lines[line_num]))
    full_text = _normalize_ocr_text("\n".join(line_texts))
    avg_conf = sum(confidences) / len(confidences) if confidences else 0.0
    low_conf_ratio = low_conf_words / total_words if total_words else 0.0
    return {
        "text": full_text,
        "confidence": round(avg_conf, 2),
        "raw_data": raw_data,
        "low_conf_ratio": round(low_conf_ratio, 3),
    }


def extract_text_from_image(image_path: str, lang: str = "chi_sim+eng",
                            use_cache: bool = True) -> Dict:
    """对单张图片做OCR提取文字

    v10 增强：
    - OSD 方向检测（竖排/旋转图自动回正）
    - PSM 多通道重试（psm 3 → 5/6/11 取最高置信度，覆盖竖排/稀疏文本）
    - 逐词置信度过滤（低置信度词占比高时强制标记 needs_vision_verify）
    - NFKC 文本归一化（全半角统一）
    - image_hash 缓存（跨 run 复用，默认开启）

    Args:
        image_path: 图片文件路径
        lang: Tesseract语言，默认 chi_sim+eng
        use_cache: 是否使用 OCR 结果缓存（默认 True）

    Returns:
        {
            "text": str,
            "confidence": float,
            "needs_vision_verify": bool,
            "raw_data": list,
            "error": str or None,
            "cached": bool  # v10: 是否命中缓存
        }
    """
    result = {
        "text": "",
        "confidence": 0.0,
        "needs_vision_verify": True,
        "raw_data": [],
        "error": None,
        "cached": False,
    }

    # 入参校验必须排在依赖校验之前：
    # 路径错误属于调用方 bug，若被"依赖未安装"抢先返回，用户会去装包而查不出真因
    if not image_path or not os.path.exists(image_path):
        result["error"] = f"图片文件不存在: {image_path}"
        return result

    if not OCR_AVAILABLE:
        result["error"] = "pytesseract或Pillow未安装，请运行 pip install pytesseract Pillow"
        return result

    if not _ensure_tesseract():
        result["error"] = "Tesseract OCR未安装或不可用。请安装Tesseract并配置PATH或设置TESSERACT_CMD环境变量。"
        return result

    # v10: 缓存命中直接返回
    if use_cache:
        cached = _load_ocr_cache(image_path)
        if cached:
            result.update({
                "text": cached.get("text", ""),
                "confidence": cached.get("confidence", 0.0),
                "needs_vision_verify": cached.get("needs_vision_verify", True),
                "cached": True,
            })
            return result

    try:
        img = preprocess_image(image_path)

        # v10: OSD 方向检测 — 旋转图回正（竖排广告/倒置截图）
        try:
            angle = _detect_orientation(img)
            if angle in (90, 180, 270):
                img = img.rotate(-angle, expand=True)
        except Exception:
            pass

        # v10: PSM 多通道 — 默认全自动，低置信度时尝试竖排/稀疏模式取最优
        best = _ocr_single_channel(img, lang, psm=3)
        if best["confidence"] < CONFIDENCE_THRESHOLD:
            for psm in (5, 6, 11):  # 5=竖排块, 6=统一块, 11=稀疏文本
                try:
                    candidate = _ocr_single_channel(img, lang, psm=psm)
                    if candidate["confidence"] > best["confidence"]:
                        best = candidate
                except Exception:
                    continue

        result["text"] = best["text"]
        result["confidence"] = best["confidence"]
        result["raw_data"] = best["raw_data"]
        # v10: 逐词低置信度占比 ≥40% 时强制校验（即使平均分达标）
        low_conf_ratio = best["low_conf_ratio"]
        result["needs_vision_verify"] = (
            best["confidence"] < CONFIDENCE_THRESHOLD
            or (best["text"] and low_conf_ratio >= 0.4))

    except Exception as e:
        result["error"] = f"OCR处理失败: {e}"

    # v10: 写缓存（无错误且非空时）
    if use_cache and not result["error"]:
        _save_ocr_cache(image_path, result)

    return result


def extract_text_batch(image_paths: List[str], lang: str = "chi_sim+eng",
                       use_cache: bool = True) -> List[Dict]:
    """批量对多张图片做OCR（轮播广告图每一帧）"""
    results = []
    for i, path in enumerate(image_paths):
        print(f"  OCR处理第 {i+1}/{len(image_paths)} 帧: {os.path.basename(path)}")
        r = extract_text_from_image(path, lang=lang, use_cache=use_cache)
        if r["cached"]:
            print(f"    [缓存命中] 识别文字: {r['text'][:50]}...")
        elif r["text"]:
            print(f"    识别文字: {r['text'][:50]}... (置信度 {r['confidence']})")
        elif r["error"]:
            print(f"    错误: {r['error']}")
        else:
            print(f"    未识别到文字")
        results.append(r)
    return results


def check_ocr_environment() -> Dict:
    """检查OCR环境是否就绪（供SKILL.md运行时检测调用）"""
    status = {
        "pytesseract_installed": OCR_AVAILABLE,
        "tesseract_available": False,
        "tesseract_version": None,
        "chi_sim_available": False,
        "error": None,
    }
    if not OCR_AVAILABLE:
        status["error"] = "pytesseract/Pillow未安装"
        return status

    if not _ensure_tesseract():
        status["error"] = "Tesseract未安装或不可用"
        return status

    try:
        status["tesseract_available"] = True
        status["tesseract_version"] = str(pytesseract.get_tesseract_version())
        # 检查chi_sim语言包
        langs = pytesseract.get_languages()
        status["chi_sim_available"] = "chi_sim" in langs
        if not status["chi_sim_available"]:
            status["error"] = "chi_sim语言包未安装，需下载chi_sim.traineddata"
    except Exception as e:
        status["error"] = str(e)

    return status


if __name__ == "__main__":
    # 自测：检查环境
    print("OCR环境检查：")
    status = check_ocr_environment()
    for k, v in status.items():
        print(f"  {k}: {v}")
    if status["error"]:
        print("\n安装指引：")
        print("  1. pip install pytesseract Pillow")
        print("  2. Windows: 安装 Tesseract-OCR (https://github.com/UB-Mannheim/tesseract/wiki)")
        print("  3. 安装时勾选 Chinese (Simplified) 语言包")
        print("  4. 设置环境变量 TESSERACT_CMD=<tesseract.exe路径> 或加入PATH")
