#!/usr/bin/env bash
# 冰壶复核 API 演示：查分 + 争议壶移除确认全流程。
# 用法：
#   docker compose up -d --build        # 先启动服务
#   ./scripts/demo_requests.sh         # 再运行本脚本
# 依赖：curl；可选 jq（没有 jq 时输出原始 JSON）。
set -euo pipefail

BASE_URL="${BASE_URL:-http://localhost:8000}"
pp() { if command -v jq >/dev/null 2>&1; then jq . || true; else cat; fi; }
# 从单行 JSON 中提取 "key":value 的数字字段（无 jq 环境兜底）
json_num() { python3 -c 'import json,sys; print(json.loads(sys.stdin.read())[sys.argv[1]])' "$1"; }

echo "== 0. 健康检查 =="
curl -sS "$BASE_URL/health"; echo

echo
echo "== 1. 录入一局：原分 1:0，3 枚营垒壶（测距为整数毫米闭区间） =="
# r1[1,2] 红、r2[10,12] 红、y1[5,8] 黄
# r1 恒比 y1 近、r2 恒比 y1 远 -> 存在重现 1:0 的距离，受理
END_JSON=$(curl -sS -X POST "$BASE_URL/ends" \
  -H 'Content-Type: application/json' \
  -d '{
        "original_red": 1,
        "original_yellow": 0,
        "stones": [
          {"stone_no": "r1", "color": "red",    "lower_mm": 1,  "upper_mm": 2},
          {"stone_no": "r2", "color": "red",    "lower_mm": 10, "upper_mm": 12},
          {"stone_no": "y1", "color": "yellow", "lower_mm": 5,  "upper_mm": 8}
        ]
      }')
echo "$END_JSON" | pp
END_ID=$(echo "$END_JSON" | json_num id)
echo "end_id=$END_ID"

echo
echo "== 2. 查分：查询该局及一组可重现原分的具体测距 =="
curl -sS "$BASE_URL/ends/$END_ID" | pp

echo
echo "== 3. 整单退回演示：录入无法重现的原分 2:0（r2 不可能比 y1 近） =="
curl -sS -o /dev/null -w "HTTP %{http_code}\n" -X POST "$BASE_URL/ends" \
  -H 'Content-Type: application/json' \
  -d '{
        "original_red": 2,
        "original_yellow": 0,
        "stones": [
          {"stone_no": "r1", "color": "red",    "lower_mm": 1,  "upper_mm": 2},
          {"stone_no": "r2", "color": "red",    "lower_mm": 10, "upper_mm": 12},
          {"stone_no": "y1", "color": "yellow", "lower_mm": 5,  "upper_mm": 8}
        ]
      }'

echo
echo "== 4. 争议壶 r2（远壶）移除复核：移除后只可能 1:0，允许确认 =="
REVIEW_JSON=$(curl -sS -X POST "$BASE_URL/ends/$END_ID/removal-reviews" \
  -H 'Content-Type: application/json' \
  -d '{"disputed_stone_no": "r2"}')
echo "$REVIEW_JSON" | pp
REVIEW_ID=$(echo "$REVIEW_JSON" | json_num id)

echo
echo "== 5. 确认移除 r2（全部可能比分都等于原分才放行） =="
curl -sS -X POST "$BASE_URL/removal-reviews/$REVIEW_ID/confirm" | pp

echo
echo "== 6. 另一枚争议壶 r1（得分壶）：移除后比分变成 0:1，给改分见证、禁止确认 =="
REVIEW2_JSON=$(curl -sS -X POST "$BASE_URL/ends/$END_ID/removal-reviews" \
  -H 'Content-Type: application/json' \
  -d '{"disputed_stone_no": "r1"}')
echo "$REVIEW2_JSON" | pp
REVIEW2_ID=$(echo "$REVIEW2_JSON" | json_num id)
curl -sS -o /dev/null -w "confirm HTTP %{http_code}（预期 409）\n" \
  -X POST "$BASE_URL/removal-reviews/$REVIEW2_ID/confirm"

echo
echo "== 7. 重叠区间回归：r1[1,5] 与 y1[4,6] 重叠，移除远壶 r2 不得误报改分 =="
OVERLAP_JSON=$(curl -sS -X POST "$BASE_URL/ends" \
  -H 'Content-Type: application/json' \
  -d '{
        "original_red": 1,
        "original_yellow": 0,
        "stones": [
          {"stone_no": "r1", "color": "red",    "lower_mm": 1, "upper_mm": 5},
          {"stone_no": "r2", "color": "red",    "lower_mm": 7, "upper_mm": 9},
          {"stone_no": "y1", "color": "yellow", "lower_mm": 4, "upper_mm": 6}
        ]
      }')
echo "$OVERLAP_JSON" | pp
OVERLAP_ID=$(echo "$OVERLAP_JSON" | json_num id)
OVERLAP_REVIEW=$(curl -sS -X POST "$BASE_URL/ends/$OVERLAP_ID/removal-reviews" \
  -H 'Content-Type: application/json' \
  -d '{"disputed_stone_no": "r2"}')
echo "$OVERLAP_REVIEW" | pp
echo "-- 只可能 1:0，确认预期 200 --"
OVERLAP_REVIEW_ID=$(echo "$OVERLAP_REVIEW" | json_num id)
curl -sS -o /dev/null -w "confirm HTTP %{http_code}（预期 200）\n" \
  -X POST "$BASE_URL/removal-reviews/$OVERLAP_REVIEW_ID/confirm"

echo
echo "== 8. 待确认期间更正测距：旧版移除请求退回，可查询新结论 =="
# 先建一个挂起请求
PENDING=$(curl -sS -X POST "$BASE_URL/ends/$END_ID/removal-reviews" \
  -H 'Content-Type: application/json' \
  -d '{"disputed_stone_no": "r2"}')
PENDING_ID=$(echo "$PENDING" | json_num id)
# 更正 r2 区间 -> 测距版本 1 升 2
curl -sS -X PATCH "$BASE_URL/ends/$END_ID/measurements" \
  -H 'Content-Type: application/json' \
  -d '{"stones": [{"stone_no": "r2", "lower_mm": 9, "upper_mm": 13}]}' | pp
echo "-- 按旧版提交的请求确认时退回 --"
curl -sS -o /dev/null -w "confirm HTTP %{http_code}（预期 409）\n" \
  -X POST "$BASE_URL/removal-reviews/$PENDING_ID/confirm"
echo "-- 查询旧请求，status=STALE，latest_conclusion 为新版本结论 --"
curl -sS "$BASE_URL/removal-reviews/$PENDING_ID" | pp
