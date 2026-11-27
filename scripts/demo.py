#!/usr/bin/env python3
"""无第三方依赖的演示脚本（标准库 urllib），等价于 demo_requests.sh。

用法：
    docker compose up -d --build
    python3 -I scripts/demo.py
"""

from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request

BASE_URL = os.getenv("BASE_URL", "http://localhost:8000")


def call(method: str, path: str, body: dict | None = None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(
        BASE_URL + path,
        data=data,
        method=method,
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req) as resp:
            payload = json.loads(resp.read().decode())
            print(f"{method} {path} -> {resp.status}")
            return payload
    except urllib.error.HTTPError as exc:
        print(f"{method} {path} -> {exc.code} {exc.read().decode()}")
        return None


def show(title: str, payload) -> None:
    print(f"\n== {title} ==")
    if payload is not None:
        print(json.dumps(payload, ensure_ascii=False, indent=2))


def main() -> int:
    show("0. 健康检查", call("GET", "/health"))

    end = call("POST", "/ends", {
        "original_red": 1,
        "original_yellow": 0,
        "stones": [
            {"stone_no": "r1", "color": "red", "lower_mm": 1, "upper_mm": 2},
            {"stone_no": "r2", "color": "red", "lower_mm": 10, "upper_mm": 12},
            {"stone_no": "y1", "color": "yellow", "lower_mm": 5, "upper_mm": 8},
        ],
    })
    show("1. 录入一局（原分 1:0 可重现，受理）", end)
    end_id = end["id"]

    show("2. 查分（含重现原分的具体测距）", call("GET", f"/ends/{end_id}"))
    call("POST", "/ends", {
        "original_red": 2, "original_yellow": 0,
        "stones": [
            {"stone_no": "r1", "color": "red", "lower_mm": 1, "upper_mm": 2},
            {"stone_no": "r2", "color": "red", "lower_mm": 10, "upper_mm": 12},
            {"stone_no": "y1", "color": "yellow", "lower_mm": 5, "upper_mm": 8},
        ],
    })
    print("   （上面 2:0 预期 422 整单退回）")

    review = call("POST", f"/ends/{end_id}/removal-reviews",
                  {"disputed_stone_no": "r2"})
    show("3. 移除远壶 r2 的复核结论（只可能 1:0）", review)
    show("4. 确认移除 r2",
         call("POST", f"/removal-reviews/{review['id']}/confirm"))

    review2 = call("POST", f"/ends/{end_id}/removal-reviews",
                   {"disputed_stone_no": "r1"})
    show("5. 移除得分壶 r1：改分 0:1 的见证距离，禁止确认", review2)
    call("POST", f"/removal-reviews/{review2['id']}/confirm")
    print("   （确认预期 409）")

    # 重叠区间专项：r1[1,5] 与 y1[4,6] 在 4/5 处重叠，原分仍为 1:0。
    # 移除远壶 r2 时，所有能重现 1:0 的完整测距里 r1 恒严格近于 y1，
    # 故移除后只可能 1:0，必须允许确认（旧引擎曾误报 0:0/0:1 改分）。
    overlap_end = call("POST", "/ends", {
        "original_red": 1,
        "original_yellow": 0,
        "stones": [
            {"stone_no": "r1", "color": "red", "lower_mm": 1, "upper_mm": 5},
            {"stone_no": "r2", "color": "red", "lower_mm": 7, "upper_mm": 9},
            {"stone_no": "y1", "color": "yellow", "lower_mm": 4, "upper_mm": 6},
        ],
    })
    show("6. 重叠区间局录入（原分 1:0 可重现）", overlap_end)
    overlap_id = overlap_end["id"]
    overlap_review = call(
        "POST", f"/ends/{overlap_id}/removal-reviews",
        {"disputed_stone_no": "r2"},
    )
    show("7. 重叠区间下移除远壶 r2：只可能 1:0，允许确认", overlap_review)
    show("8. 确认移除 r2",
         call("POST", f"/removal-reviews/{overlap_review['id']}/confirm"))

    pending = call("POST", f"/ends/{end_id}/removal-reviews",
                   {"disputed_stone_no": "r2"})
    call("PATCH", f"/ends/{end_id}/measurements",
         {"stones": [{"stone_no": "r2", "lower_mm": 9, "upper_mm": 13}]})
    call("POST", f"/removal-reviews/{pending['id']}/confirm")
    print("   （旧版请求确认预期 409 退回）")
    show("9. 查询旧请求：STALE + 新版本 latest_conclusion",
         call("GET", f"/removal-reviews/{pending['id']}"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
