"""
AI News Bot — 主程序入口

两步流水线：
1. ``brief``  — 多源聚合 → AI 素材简报（评分 + 摘要 + 角度提示）→ 全量写入 Notion Inbox
2. ``deep``   — 读取 Notion 中「选中待解读」的条目 → AI 深度解读（双线 + 视频脚本）→ 回写 Notion

默认同时执行两步：先 brief 新条目，再 deep 处理之前选中的条目。

用法：
    python main.py              # 两步都跑
    python main.py --brief-only # 只跑素材简报（Step 1）
    python main.py --deep-only  # 只跑深度解读（Step 2）
    python main.py --legacy     # 旧模式：一步到位（评分 + 筛选 + 双线解读一次完成）
"""

from __future__ import annotations

import argparse
import logging
import os
import sys

from dotenv import load_dotenv

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s — %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("ainewsbot")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="AI News Bot — 多源聚合 → AI 筛选 → 双线解读 → Notion",
    )
    group = parser.add_mutually_exclusive_group()
    group.add_argument(
        "--brief-only", action="store_true",
        help="只执行 Step 1：素材简报（抓取 + 评分 + 摘要 → Notion Inbox）",
    )
    group.add_argument(
        "--deep-only", action="store_true",
        help="只执行 Step 2：深度解读（读取选中条目 → 双线解读 → 回写 Notion）",
    )
    group.add_argument(
        "--legacy", action="store_true",
        help="旧模式：一步到位完成评分 + 筛选 + 双线解读",
    )
    return parser.parse_args()


def run_brief() -> int:
    """Step 1: 多源聚合 → AI 素材简报 → Notion Inbox。返回成功写入条数。"""
    from modules.data_fetcher import fetch_all
    from modules.ai_processor import brief_content
    from modules.notion_writer import fetch_existing_urls, save_briefs_to_notion

    logger.info("====== Step 1/2: 多源聚合 ======")
    items = fetch_all()
    if not items:
        logger.warning("所有数据源均无输出")
        return 0

    # 增量去重：跳过最近 N 天已入库的链接（DEDUP_LOOKBACK_DAYS=0 关闭）
    lookback = int(os.getenv("DEDUP_LOOKBACK_DAYS", "7"))
    existing_urls = fetch_existing_urls(lookback)
    if existing_urls:
        before = len(items)
        items = [it for it in items if not it.get("url") or it["url"] not in existing_urls]
        skipped = before - len(items)
        if skipped:
            logger.info("增量去重：跳过 %d 条已入库条目，剩余 %d 条", skipped, len(items))
    if not items:
        logger.info("所有候选条目均已入库，本次无新增")
        return 0

    logger.info("====== Step 1/2: AI 素材简报（%d 条候选）======", len(items))
    briefs = brief_content(items)
    if not briefs:
        logger.warning("AI 素材简报未返回有效结果")
        return 0

    logger.info("====== Step 1/2: 写入 Notion Inbox ======")
    results = save_briefs_to_notion(briefs)
    return sum(1 for r in results if r["success"])


def run_deep() -> int:
    """Step 2: 读取选中条目 → AI 深度解读 → 回写 Notion。返回成功条数。"""
    from modules.ai_processor import deep_process
    from modules.notion_writer import fetch_selected_items, update_with_deep_content

    logger.info("====== Step 2/2: 读取选中条目 ======")
    selected = fetch_selected_items()
    if not selected:
        logger.info("没有待深度解读的条目（在 Notion 中将「内容阶段」改为「选中待解读」即可触发）")
        return 0

    logger.info("====== Step 2/2: AI 深度解读（%d 条）======", len(selected))
    deep_results = deep_process(selected)
    if not deep_results:
        logger.warning("AI 深度解读未返回有效结果")
        return 0

    logger.info("====== Step 2/2: 回写 Notion ======")
    outcomes = update_with_deep_content(deep_results)
    return sum(1 for o in outcomes if o["success"])


def run_legacy() -> int:
    """旧模式：一步到位。"""
    from modules.data_fetcher import fetch_all
    from modules.ai_processor import process_content
    from modules.notion_writer import save_to_notion

    logger.info("====== [Legacy] Step 1/3: 多源聚合 ======")
    items = fetch_all()
    if not items:
        logger.warning("所有数据源均无输出，流程结束")
        return 0

    logger.info("====== [Legacy] Step 2/3: AI 筛选 + 双线改写 ======")
    processed = process_content(items)
    if not processed:
        logger.warning("AI 未返回有效结果，流程结束")
        return 0

    logger.info("====== [Legacy] Step 3/3: 写入 Notion ======")
    results = save_to_notion(processed)
    return sum(1 for r in results if r["success"])


def main() -> None:
    load_dotenv()
    args = parse_args()

    if args.legacy:
        count = run_legacy()
        logger.info("====== [Legacy] 全部完成: %d 条写入 Notion ======", count)
        return

    brief_count = 0
    deep_count = 0

    if not args.deep_only:
        brief_count = run_brief()
        logger.info("素材简报完成: %d 条入库", brief_count)

    if not args.brief_only:
        deep_count = run_deep()
        if deep_count > 0:
            logger.info("深度解读完成: %d 条回写", deep_count)

    logger.info("====== 全部完成: 素材 %d 条, 深度解读 %d 条 ======", brief_count, deep_count)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        logger.info("用户中断")
    except Exception as e:
        logger.exception("程序异常退出: %s", e)
        sys.exit(1)
