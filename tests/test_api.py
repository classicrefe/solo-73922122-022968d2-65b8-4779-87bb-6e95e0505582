"""API 端到端测试。"""

from __future__ import annotations

from app.database import ReviewRecord, SessionLocal
from app.scoring import Stone, score_of


def _overlap_payload():
    # 重叠区间用例：r1[1,5] 红、r2[7,9] 红、y1[4,6] 黄，原分 1:0。
    # r1 与 y1 在 4/5 处重叠：旧引擎在剩余壶上自由赋值，会把 r1=y1 的
    # 等距（完整局其实是 0:0）误算成移除 r2 后的可能比分。
    return {
        "original_red": 1,
        "original_yellow": 0,
        "stones": [
            {"stone_no": "r1", "color": "red", "lower_mm": 1, "upper_mm": 5},
            {"stone_no": "r2", "color": "red", "lower_mm": 7, "upper_mm": 9},
            {"stone_no": "y1", "color": "yellow", "lower_mm": 4, "upper_mm": 6},
        ],
    }


def _end_payload():
    # 原分 1:0：r1 近、r2 远，黄队 y1 居中。
    # r1 [1,2] < y1 [5,8] <= r2 [10,12] 时红队恰好 1 分。
    return {
        "original_red": 1,
        "original_yellow": 0,
        "stones": [
            {"stone_no": "r1", "color": "red", "lower_mm": 1, "upper_mm": 2},
            {"stone_no": "r2", "color": "red", "lower_mm": 10, "upper_mm": 12},
            {"stone_no": "y1", "color": "yellow", "lower_mm": 5, "upper_mm": 8},
        ],
    }


def test_health(client):
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}


def test_create_end_reproducible(client):
    r = client.post("/ends", json=_end_payload())
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["measurement_version"] == 1
    assert body["original_reproducible"] is True
    witness = body["original_witness_distances_mm"]
    assert witness == {"r1": 1, "r2": 10, "y1": 5}


def test_create_end_unreproducible_is_rejected(client):
    payload = _end_payload()
    # 原分 2:0 不可能：r2 最小 10，而 y1 最大 8，r2 永远无法严格小于黄队最近壶
    payload["original_red"] = 2
    r = client.post("/ends", json=payload)
    assert r.status_code == 422
    assert "整单退回" in r.json()["detail"]


def test_input_validation(client):
    # 超过 8 枚壶
    payload = _end_payload()
    payload["stones"] = [
        {"stone_no": f"s{i}", "color": "red", "lower_mm": 1, "upper_mm": 2}
        for i in range(9)
    ]
    assert client.post("/ends", json=payload).status_code == 422

    # 下界大于上界
    payload = _end_payload()
    payload["stones"][0]["upper_mm"] = 0
    assert client.post("/ends", json=payload).status_code == 422

    # 壶编号重复
    payload = _end_payload()
    payload["stones"][1] = dict(payload["stones"][0])
    assert client.post("/ends", json=payload).status_code == 422

    # 两队同时正分
    payload = _end_payload()
    payload["original_yellow"] = 1
    assert client.post("/ends", json=payload).status_code == 422


def test_removal_of_irrelevant_stone_keeps_score_and_confirms(client):
    end_id = client.post("/ends", json=_end_payload()).json()["id"]

    # 拿掉远壶 r2：剩余 r1[1,2] 与 y1[5,8]，r1 恒严格更近，只能是 1:0
    r = client.post(
        f"/ends/{end_id}/removal-reviews",
        json={"disputed_stone_no": "r2"},
    )
    assert r.status_code == 201, r.text
    review = r.json()
    concl = review["conclusion"]
    assert concl["possible_scores_after_removal"] == [{"red": 1, "yellow": 0}]
    assert concl["can_change_score"] is False
    assert concl["change_witness"] is None
    assert concl["all_equal_original"] is True
    assert concl["confirmation_allowed"] is True

    r2 = client.post(f"/removal-reviews/{review['id']}/confirm")
    assert r2.status_code == 200, r2.text
    assert r2.json()["status"] == "CONFIRMED"

    # 重复确认被拒
    r3 = client.post(f"/removal-reviews/{review['id']}/confirm")
    assert r3.status_code == 409


def test_removal_of_scoring_stone_offers_change_and_blocks_confirm(client):
    end_id = client.post("/ends", json=_end_payload()).json()["id"]

    # 拿掉近壶 r1：剩余 r2[10,12] 与 y1[5,8]，黄队恒更近 -> 0:1
    r = client.post(
        f"/ends/{end_id}/removal-reviews",
        json={"disputed_stone_no": "r1"},
    )
    review = r.json()
    concl = review["conclusion"]
    assert concl["possible_scores_after_removal"] == [{"red": 0, "yellow": 1}]
    assert concl["can_change_score"] is True
    witness = concl["change_witness"]
    assert witness["score"] == {"red": 0, "yellow": 1}
    # 见证距离必须落在剩余壶的区间内
    assert 10 <= witness["witness_distances_mm"]["r2"] <= 12
    assert 5 <= witness["witness_distances_mm"]["y1"] <= 8
    assert concl["confirmation_allowed"] is False

    r2 = client.post(f"/removal-reviews/{review['id']}/confirm")
    assert r2.status_code == 409
    # 被拒后状态落库
    r3 = client.get(f"/removal-reviews/{review['id']}")
    assert r3.json()["status"] == "REJECTED"


def test_tie_zero_zero_and_single_team_rules(client):
    # 两队最近壶可等距：r 与 y 都是 [5,5] -> 0:0 可重现
    payload = {
        "original_red": 0,
        "original_yellow": 0,
        "stones": [
            {"stone_no": "r", "color": "red", "lower_mm": 5, "upper_mm": 5},
            {"stone_no": "y", "color": "yellow", "lower_mm": 5, "upper_mm": 5},
        ],
    }
    r = client.post("/ends", json=payload)
    assert r.status_code == 201
    end_id = r.json()["id"]

    # 拿掉 r 后只剩黄队，按规则数该队全部壶 -> 0:1，存在改分
    rv = client.post(
        f"/ends/{end_id}/removal-reviews",
        json={"disputed_stone_no": "r"},
    ).json()
    assert rv["conclusion"]["possible_scores_after_removal"] == [
        {"red": 0, "yellow": 1}
    ]
    assert rv["conclusion"]["can_change_score"] is True


def test_single_team_counts_all_stones(client):
    payload = {
        "original_red": 3,
        "original_yellow": 0,
        "stones": [
            {"stone_no": f"r{i}", "color": "red",
             "lower_mm": i + 1, "upper_mm": i + 1}
            for i in range(3)
        ],
    }
    r = client.post("/ends", json=payload)
    assert r.status_code == 201
    # 单方面 2:0 不应被接受（只有一队有壶时必须数全部）
    payload["original_red"] = 2
    assert client.post("/ends", json=payload).status_code == 422


def test_measurement_correction_stales_pending_review(client):
    end_id = client.post("/ends", json=_end_payload()).json()["id"]
    review = client.post(
        f"/ends/{end_id}/removal-reviews",
        json={"disputed_stone_no": "r2"},
    ).json()
    review_id = review["id"]
    assert review["requested_version"] == 1

    # 更正 r2 区间（放宽但仍能重现 1:0），版本升到 2
    r = client.patch(
        f"/ends/{end_id}/measurements",
        json={"stones": [
            {"stone_no": "r2", "lower_mm": 9, "upper_mm": 13}
        ]},
    )
    assert r.status_code == 200, r.text
    assert r.json()["measurement_version"] == 2

    # 挂起请求已被标记 STALE，确认时按旧版退回
    r2 = client.post(f"/removal-reviews/{review_id}/confirm")
    assert r2.status_code == 409
    assert "退回" in r2.json()["detail"]
    assert client.get(f"/removal-reviews/{review_id}").json()["status"] == "STALE"

    # 查询旧请求时附带新版本下的结论
    r3 = client.get(f"/removal-reviews/{review_id}").json()
    latest = r3["latest_conclusion"]
    assert latest is not None
    assert latest["measurement_version"] == 2
    assert latest["confirmation_allowed"] is True

    # 可按新版本重新提交并确认
    new_review = client.post(
        f"/ends/{end_id}/removal-reviews",
        json={"disputed_stone_no": "r2"},
    ).json()
    assert new_review["requested_version"] == 2
    assert client.post(
        f"/removal-reviews/{new_review['id']}/confirm"
    ).status_code == 200


def test_correction_that_breaks_reproducibility_is_rejected(client):
    end_id = client.post("/ends", json=_end_payload()).json()["id"]
    # 把 r1 改到比 y1 还远：1:0 不再可重现
    r = client.patch(
        f"/ends/{end_id}/measurements",
        json={"stones": [
            {"stone_no": "r1", "lower_mm": 20, "upper_mm": 22}
        ]},
    )
    assert r.status_code == 422
    # 版本未变
    assert client.get(f"/ends/{end_id}").json()["measurement_version"] == 1


def test_remove_only_stone_leaves_empty_house(client):
    # 局内只有一枚红壶，原分 1:0；移除后双方无壶，按规则记 0:0（改分），禁止确认
    payload = {
        "original_red": 1,
        "original_yellow": 0,
        "stones": [
            {"stone_no": "only", "color": "red", "lower_mm": 3, "upper_mm": 3}
        ],
    }
    end_id = client.post("/ends", json=payload).json()["id"]
    review = client.post(
        f"/ends/{end_id}/removal-reviews",
        json={"disputed_stone_no": "only"},
    ).json()
    concl = review["conclusion"]
    assert concl["possible_scores_after_removal"] == [
        {"red": 0, "yellow": 0}
    ]
    assert concl["can_change_score"] is True
    assert concl["change_witness"]["score"] == {"red": 0, "yellow": 0}
    assert concl["all_equal_original"] is False
    assert concl["confirmation_allowed"] is False
    assert client.post(
        f"/removal-reviews/{review['id']}/confirm"
    ).status_code == 409


def test_unknown_end_and_stone_404(client):
    assert client.get("/ends/999").status_code == 404
    end_id = client.post("/ends", json=_end_payload()).json()["id"]
    r = client.post(
        f"/ends/{end_id}/removal-reviews",
        json={"disputed_stone_no": "ghost"},
    )
    assert r.status_code == 404


def test_overlapping_intervals_irrelevant_stone_only_reports_original(client):
    """回归：重叠区间下移除不影响原分的壶，不得报改分、不得拒绝确认。"""
    end_id = client.post("/ends", json=_overlap_payload()).json()["id"]
    r = client.post(
        f"/ends/{end_id}/removal-reviews",
        json={"disputed_stone_no": "r2"},
    )
    assert r.status_code == 201, r.text
    concl = r.json()["conclusion"]
    # 所有能重现 1:0 的完整测距里 r1 恒严格近于 y1，移除 r2 后只能仍是 1:0
    assert concl["possible_scores_after_removal"] == [{"red": 1, "yellow": 0}]
    assert concl["can_change_score"] is False
    assert concl["change_witness"] is None
    assert concl["all_equal_original"] is True
    assert concl["confirmation_allowed"] is True

    confirm = client.post(f"/removal-reviews/{r.json()['id']}/confirm")
    assert confirm.status_code == 200, confirm.text
    assert confirm.json()["status"] == "CONFIRMED"


def test_change_witness_reproduces_both_original_and_new_score(client):
    """改分见证必须是含争议壶的完整测距：全壶复算原分，删壶复算新分。"""
    end_id = client.post("/ends", json=_overlap_payload()).json()["id"]
    r = client.post(
        f"/ends/{end_id}/removal-reviews",
        json={"disputed_stone_no": "r1"},
    )
    concl = r.json()["conclusion"]
    assert concl["can_change_score"] is True
    witness = concl["change_witness"]
    assert witness["score"] == {"red": 0, "yellow": 1}
    distances = witness["witness_distances_mm"]
    # 见证包含争议壶 r1，且每枚壶距离都落在各自闭区间内
    assert set(distances) == {"r1", "r2", "y1"}
    stones = _overlap_payload()["stones"]
    for s in stones:
        assert s["lower_mm"] <= distances[s["stone_no"]] <= s["upper_mm"]

    stone_objs = [
        Stone(s["stone_no"], s["color"], s["lower_mm"], s["upper_mm"])
        for s in stones
    ]
    # 保留全部壶：复算原分 1:0
    assert score_of(stone_objs, distances) == (1, 0)
    # 仅删争议壶、其余距离照用：复算所报新分 0:1
    kept_objs = [s for s in stone_objs if s.id != "r1"]
    kept = {k: v for k, v in distances.items() if k != "r1"}
    assert score_of(kept_objs, kept) == (0, 1)
    assert concl["confirmation_allowed"] is False


def test_legacy_pending_same_version_snapshot_is_corrected_on_read(client):
    """修复前入库、仍与现行测距同版的 PENDING 请求：查询即给修正结论。"""
    end_id = client.post("/ends", json=_overlap_payload()).json()["id"]
    review_id = client.post(
        f"/ends/{end_id}/removal-reviews",
        json={"disputed_stone_no": "r2"},
    ).json()["id"]

    # 手工写入旧引擎风格的错误快照（含本不该出现的改分可能）
    db = SessionLocal()
    try:
        review = db.get(ReviewRecord, review_id)
        buggy = dict(review.conclusion)
        buggy["possible_scores_after_removal"] = [
            {"red": 0, "yellow": 0},
            {"red": 0, "yellow": 1},
            {"red": 1, "yellow": 0},
        ]
        buggy["can_change_score"] = True
        buggy["all_equal_original"] = False
        buggy["confirmation_allowed"] = False
        review.conclusion = buggy
        db.commit()
    finally:
        db.close()

    # GET 必须返回修正后的结论，并把修正结论持久化回该 PENDING 请求
    body = client.get(f"/removal-reviews/{review_id}").json()
    assert body["status"] == "PENDING"
    assert body["latest_conclusion"] is None  # 同版本不附带 latest
    fixed = body["conclusion"]
    assert fixed["possible_scores_after_removal"] == [{"red": 1, "yellow": 0}]
    assert fixed["can_change_score"] is False
    assert fixed["confirmation_allowed"] is True

    db = SessionLocal()
    try:
        stored = db.get(ReviewRecord, review_id).conclusion
        assert stored["possible_scores_after_removal"] == [
            {"red": 1, "yellow": 0}
        ]
        assert stored["confirmation_allowed"] is True
    finally:
        db.close()

    # 确认同样使用修正结论，予以放行
    confirm = client.post(f"/removal-reviews/{review_id}/confirm")
    assert confirm.status_code == 200, confirm.text
    assert confirm.json()["status"] == "CONFIRMED"


def test_legacy_stale_request_keeps_snapshot_but_latest_conclusion_corrected(
    client,
):
    """过期请求仍不能确认；历史快照保留，查询所附现版结论用修正引擎。"""
    end_id = client.post("/ends", json=_overlap_payload()).json()["id"]
    review_id = client.post(
        f"/ends/{end_id}/removal-reviews",
        json={"disputed_stone_no": "r2"},
    ).json()["id"]

    # 写入旧引擎错误快照后再升版本，使请求变为 STALE
    db = SessionLocal()
    try:
        review = db.get(ReviewRecord, review_id)
        buggy = dict(review.conclusion)
        buggy["can_change_score"] = True
        buggy["confirmation_allowed"] = False
        review.conclusion = buggy
        db.commit()
    finally:
        db.close()

    r = client.patch(
        f"/ends/{end_id}/measurements",
        json={"stones": [
            {"stone_no": "r2", "lower_mm": 7, "upper_mm": 10}
        ]},
    )
    assert r.status_code == 200, r.text

    # 过期请求确认仍被拒
    assert client.post(
        f"/removal-reviews/{review_id}/confirm"
    ).status_code == 409

    body = client.get(f"/removal-reviews/{review_id}").json()
    assert body["status"] == "STALE"
    # 历史快照原样保留
    assert body["conclusion"]["can_change_score"] is True
    # 现版结论已修正
    latest = body["latest_conclusion"]
    assert latest["measurement_version"] == 2
    assert latest["possible_scores_after_removal"] == [
        {"red": 1, "yellow": 0}
    ]
    assert latest["confirmation_allowed"] is True


def test_closed_reviews_keep_historical_snapshot_and_state(client):
    """已结案请求的状态与快照不被读取动作改写。"""
    end_id = client.post("/ends", json=_overlap_payload()).json()["id"]
    review_id = client.post(
        f"/ends/{end_id}/removal-reviews",
        json={"disputed_stone_no": "r1"},
    ).json()["id"]
    assert client.post(
        f"/removal-reviews/{review_id}/confirm"
    ).status_code == 409

    db = SessionLocal()
    try:
        review = db.get(ReviewRecord, review_id)
        assert review.status == "REJECTED"
        snapshot_before = dict(review.conclusion)
    finally:
        db.close()

    body = client.get(f"/removal-reviews/{review_id}").json()
    assert body["status"] == "REJECTED"
    db = SessionLocal()
    try:
        review = db.get(ReviewRecord, review_id)
        assert review.status == "REJECTED"
        assert review.conclusion == snapshot_before
    finally:
        db.close()

