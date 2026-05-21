"""
多数据源采集包

每个数据源模块需提供一个 ``fetch()`` 函数（同步调用，无副作用），
返回 ``list[NormalizedItem]``，由 ``modules.data_fetcher`` 统一聚合。

可用数据源：
- twitter:        Twitter List（RapidAPI 代理）
- hackernews:     Hacker News（Firebase API，无需 Key）
- producthunt:    Product Hunt（GraphQL，需 OAuth Token）
- github_trending GitHub Trending（公开页 + Search API）
- reddit:         Reddit 公共 JSON（多 subreddit）
"""

from .base import NormalizedItem, build_item

__all__ = ["NormalizedItem", "build_item"]
