# -*- coding: utf-8 -*-
"""test_friendly_errors.py - 验证 5 个 ErrorCode 抛 FriendlyError + 中文提示"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))

import pytest
from errors import FriendlyError, ErrorCode, raise_friendly


def test_friendly_error_format():
    """FriendlyError 异常应含 code / why / next_step"""
    e = FriendlyError("X", "因为 A", "请做 B", detail="细节")
    s = str(e)
    assert "X" in s
    assert "因为 A" in s
    assert "请做 B" in s
    assert "细节" in s
    assert "❌" in s


def test_raise_friendly_ocr_missing():
    with pytest.raises(FriendlyError) as exc_info:
        raise_friendly(ErrorCode.OCR_MISSING)
    e = exc_info.value
    assert e.code == "OCR_MISSING"
    assert "Tesseract" in e.why or "tesseract" in e.why.lower()
    assert "下一步" in str(e) or "setup" in e.next_step.lower()


def test_raise_friendly_anticrawl():
    with pytest.raises(FriendlyError) as exc_info:
        raise_friendly(ErrorCode.ANTICRAWL_TRIGGERED)
    e = exc_info.value
    assert e.code == "ANTICRAWL_TRIGGERED"
    assert "机器人" in e.why or "反爬" in e.why


def test_raise_friendly_login_wall():
    with pytest.raises(FriendlyError) as exc_info:
        raise_friendly(ErrorCode.LOGIN_WALL)
    e = exc_info.value
    assert e.code == "LOGIN_WALL"
    assert "登录" in e.why


def test_raise_friendly_app_not_found():
    with pytest.raises(FriendlyError) as exc_info:
        raise_friendly(ErrorCode.APP_NOT_FOUND)
    e = exc_info.value
    assert e.code == "APP_NOT_FOUND"


def test_raise_friendly_with_detail():
    """raise_friendly 应支持 detail 覆盖"""
    with pytest.raises(FriendlyError) as exc_info:
        raise_friendly(ErrorCode.OCR_MISSING, detail="自定义详情")
    assert "自定义详情" in str(exc_info.value)
