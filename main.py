"""
AI News Bot — 主程序入口（多源 + 双线版本）

流程：
1. data_fetcher.fetch_all()    多源聚合（Twitter + Hacker News + Product Hunt + GitHub Trending + Reddit）
2. ai_processor.process_content() MiniMax M2.5 筛选 + 双线改写（小白线 + 独立开发者线）
3. notion_writer.save_to_notion()  写入 Notion 数据库
"""

from __future__ import annotations

import logging
import sys

from dotenv import load_dotenv

from modules.data_fetcher import fetch_all
from modules.ai_processor import process_content
from modules.notion_writer import save_to_notion

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s — %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("ainewsbot")


def main() -> None:
    load_dotenv()

    logger.info("====== Step 1/3: 多源聚合 ======")
    items = fetch_all()
    if not items:
        logger.warning("所有数据源均无输出，流程结束")
        return

    logger.info("====== Step 2/3: AI 筛选 + 双线改写 ======")
    processed = process_content(items)
    if not processed:
        logger.warning("AI 未返回有效结果，流程结束")
        return

    logger.info("====== Step 3/3: 写入 Notion ======")
    results = save_to_notion(processed)

    success = sum(1 for r in results if r["success"])
    logger.info("====== 全部完成: %d/%d 条成功写入 Notion ======", success, len(results))


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        logger.info("用户中断")
    except Exception as e:
        logger.exception("程序异常退出: %s", e)
        sys.exit(1)
