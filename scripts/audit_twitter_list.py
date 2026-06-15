"""
临时审计脚本：把 Twitter List 的实际成员拉下来，跟 config/sources.json 的名片对比。
纯只读：只调 GET 接口，不修改任何东西。
用法：python3 scripts/audit_twitter_list.py
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import requests
from dotenv import load_dotenv

load_dotenv()

ROOT = Path(__file__).resolve().parent.parent
RAPIDAPI_HOST = "twitter241.p.rapidapi.com"
# twitter241 拉 List 成员的候选端点，逐个试到通为止
MEMBER_ENDPOINTS = ["/list-members", "/list-member", "/list/members"]


def _headers(key: str) -> dict:
    return {"X-RapidAPI-Key": key, "X-RapidAPI-Host": RAPIDAPI_HOST}


def fetch_members(key: str, list_id: str) -> list[dict]:
    """返回 [{'handle':..,'name':..}, ...]；翻页拉全。"""
    members: list[dict] = []
    for ep in MEMBER_ENDPOINTS:
        url = f"https://{RAPIDAPI_HOST}{ep}"
        cursor = None
        ok = False
        for _ in range(20):  # 最多翻 20 页兜底
            params = {"listId": list_id, "count": "100"}
            if cursor:
                params["cursor"] = cursor
            try:
                r = requests.get(url, headers=_headers(key), params=params, timeout=30)
            except requests.RequestException as e:
                print(f"  [{ep}] 请求异常: {e}")
                break
            if r.status_code != 200:
                print(f"  [{ep}] HTTP {r.status_code}，换下一个端点")
                break
            ok = True
            data = r.json()
            found, cursor = _extract_users(data)
            members.extend(found)
            if not cursor or not found:
                break
        if ok and members:
            print(f"  ✓ 成员接口命中: {ep}")
            return _dedupe(members)
    return _dedupe(members)


def _extract_users(data: dict):
    """从 twitter241 返回里挖出 user 列表 + 下一页 cursor，结构尽量兜底。"""
    users: list[dict] = []
    cursor = None
    instructions = (
        data.get("result", {}).get("timeline", {}).get("instructions", [])
        or data.get("timeline", {}).get("instructions", [])
    )
    for ins in instructions:
        for entry in ins.get("entries", []):
            content = entry.get("content", {})
            ic = content.get("itemContent", {})
            ur = ic.get("user_results", {}).get("result", {})
            legacy = ur.get("legacy", {})
            handle = legacy.get("screen_name")
            if handle:
                users.append({"handle": handle, "name": legacy.get("name", "")})
            ev = content.get("value")
            if content.get("cursorType") == "Bottom" and ev:
                cursor = ev
    return users, cursor


def _dedupe(members: list[dict]) -> list[dict]:
    seen = set()
    out = []
    for m in members:
        h = m["handle"].lower()
        if h not in seen:
            seen.add(h)
            out.append(m)
    return out


def main() -> int:
    key = os.getenv("RAPIDAPI_KEY")
    list_id = os.getenv("TWITTER_LIST_ID")
    if not key or not list_id:
        print("缺少 RAPIDAPI_KEY 或 TWITTER_LIST_ID")
        return 1

    print(f"正在拉取 List {list_id} 的实际成员……")
    members = fetch_members(key, list_id)
    if not members:
        print("没拉到成员（可能 twitter241 不支持成员接口，需换方案）。")
        return 2

    list_handles = {m["handle"].lower(): m for m in members}

    card_path = ROOT / "config" / "sources.json"
    cards = json.loads(card_path.read_text("utf-8")).get("accounts", [])
    card_handles = {c["handle"].lower(): c for c in cards}

    only_in_list = [h for h in list_handles if h not in card_handles]
    only_in_card = [h for h in card_handles if h not in list_handles]

    print("\n" + "=" * 50)
    print(f"List 实际成员：{len(list_handles)} 个")
    print(f"名片(sources.json)：{len(card_handles)} 个")
    print("=" * 50)

    print(f"\n【在 List 里、但名片没有】{len(only_in_list)} 个（建议补名片）：")
    for h in sorted(only_in_list):
        m = list_handles[h]
        print(f"  @{m['handle']}  {m['name']}")

    print(f"\n【名片有、但 List 里已经没有】{len(only_in_card)} 个（可能失效/被移出）：")
    for h in sorted(only_in_card):
        c = card_handles[h]
        print(f"  @{c['handle']}  {c.get('name','')}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
