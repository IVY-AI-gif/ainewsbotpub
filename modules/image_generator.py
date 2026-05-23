"""
配图生成模块
调用 MiniMax image-01 文生图 API，根据 prompt 生成小红书/公众号尺寸的配图
"""

import os
import logging
import time
from pathlib import Path

import requests

logger = logging.getLogger(__name__)

# MiniMax 图像生成 API
# 官方文档：https://platform.minimaxi.com/docs/api-reference/image-generation-intro
MINIMAX_IMAGE_BASE = "https://api.minimax.chat/v1"
IMAGE_MODEL = "image-01"

# 平台尺寸映射：aspect_ratio 对应 MiniMax 支持的 3:4, 21:9 等
PLATFORM_ASPECT = {
    "xiaohongshu": "3:4",   # 小红书首图 1080×1440
    "gongzhonghao": "21:9", # 公众号首图 900×383 近似
}


def generate_image(
    prompt: str,
    platform: str = "xiaohongshu",
    output_dir: str | Path | None = None,
) -> str | None:
    """
    根据 prompt 生成配图，返回图片 URL 或保存到本地后的路径

    Args:
        prompt: 配图描述（50–80 字，含场景+风格+主体）
        platform: 目标平台，xiaohongshu | gongzhonghao
        output_dir: 若提供，将图片下载保存到此目录

    Returns:
        图片 URL，或保存后的本地路径；失败返回 None
    """
    api_key = os.getenv("MINIMAX_API_KEY")
    if not api_key:
        logger.error("缺少 MINIMAX_API_KEY 环境变量")
        return None

    aspect = PLATFORM_ASPECT.get(platform, "3:4")
    url = f"{MINIMAX_IMAGE_BASE}/images/generations"

    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    payload = {
        "model": IMAGE_MODEL,
        "prompt": prompt[:1500],
        "aspect_ratio": aspect,
        "response_format": "url",
        "n": 1,
    }

    try:
        resp = requests.post(url, json=payload, headers=headers, timeout=60)
        resp.raise_for_status()
        data = resp.json()
    except requests.RequestException as e:
        logger.error("MiniMax 文生图请求失败: %s", e)
        return None
    except Exception as e:
        logger.error("MiniMax 文生图解析失败: %s", e)
        return None

    # 兼容多种响应结构
    image_url = None
    if isinstance(data, dict):
        if "data" in data and isinstance(data["data"], list) and data["data"]:
            image_url = data["data"][0].get("url") or data["data"][0].get("b64_json")
        elif "images" in data and data["images"]:
            image_url = data["images"][0].get("url") or data["images"][0].get("b64_json")
        elif "url" in data:
            image_url = data["url"]

    if not image_url:
        logger.warning("MiniMax 响应中未找到图片 URL: %s", data)
        return None

    if output_dir:
        path = _download_image(image_url, Path(output_dir))
        return str(path) if path else image_url

    return image_url


def _download_image(url: str, output_dir: Path) -> Path | None:
    """将图片 URL 下载到本地"""
    output_dir.mkdir(parents=True, exist_ok=True)
    filename = f"cover_{int(time.time())}.png"
    path = output_dir / filename

    try:
        resp = requests.get(url, timeout=30)
        resp.raise_for_status()
        path.write_bytes(resp.content)
        logger.info("配图已保存: %s", path)
        return path
    except Exception as e:
        logger.error("下载配图失败: %s", e)
        return None


def generate_images_for_items(
    items: list[dict],
    platform: str = "xiaohongshu",
    output_dir: str | Path | None = None,
) -> list[dict]:
    """
    为多条 Notion 条目批量生成配图

    Args:
        items: 含 image_prompt 的结构化列表（来自 ai_processor）
        platform: 目标平台
        output_dir: 保存目录，可为 None 仅返回 URL

    Returns:
        每条对应的 {image_url, success, error?}
    """
    results = []
    for i, item in enumerate(items):
        prompt = item.get("image_prompt", "") or ""
        if not prompt:
            results.append({"image_url": None, "success": False, "error": "无配图描述"})
            continue

        subdir = Path(output_dir) / f"item_{i+1}" if output_dir else None
        url = generate_image(prompt, platform=platform, output_dir=subdir)
        results.append({
            "image_url": url,
            "success": url is not None,
        })
        if not url:
            results[-1]["error"] = "生成失败"

    return results
