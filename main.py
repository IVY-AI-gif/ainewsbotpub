"""
AI News Bot — 主程序入口
从 Twitter List 获取推文 → MiniMax M2.5 筛选改写 → 写入 Notion 数据库
"""

import logging
import sys

from dotenv import load_dotenv

from modules.data_fetcher import fetch_tweets
from modules.ai_processor import process_content
from modules.notion_writer import save_to_notion

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s — %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("ainewsbot")


def main():
    load_dotenv()

    # ---- Step 1: 从 Twitter List 拉取最新 20 条推文 ----
    logger.info("====== Step 1/3: 获取 Twitter 推文 ======")
    tweets = fetch_tweets()
    if not tweets:
        logger.warning("未获取到任何推文，流程结束")
        return

    # ---- Step 2: MiniMax M2.5 筛选 + 改写 ----
    logger.info("====== Step 2/3: AI 筛选与改写 ======")
    processed = process_content(tweets)
    if not processed:
        logger.warning("AI 未返回有效结果，流程结束")
        return

    # ---- Step 3: 写入 Notion 数据库 ----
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
