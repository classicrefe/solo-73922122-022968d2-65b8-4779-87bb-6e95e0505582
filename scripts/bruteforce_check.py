"""暴力穷举对照测试：随机生成小区间，用笛卡尔积穷举校验 scoring 引擎。

运行：python -I scripts/bruteforce_check.py
"""

from __future__ import annotations

import itertools
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.scoring import (
    Stone,
    enumerate_removal_outcomes,
    find_feasible,
    score_of,
)


def brute_feasible(stones, target):
    """穷举所有区间内整数赋值，判断 target 是否可达，可达时返回一组赋值。"""
    ranges = [range(s.lower, s.upper + 1) for s in stones]
    for combo in itertools.product(*ranges):
        distances = {s.id: v for s, v in zip(stones, combo)}
        if score_of(stones, distances) == target:
            return distances
    return None


def brute_removal(stones, disputed, original):
    """按修复后语义穷举移除后比分：

    只遍历能重现原比分 original 的完整赋值（含争议壶），删除争议壶、
    其余壶距离照用，收集删除后比分；每个比分附一组完整见证距离。
    """
    remaining = [s for s in stones if s.id != disputed]
    outcomes = {}
    ranges = [range(s.lower, s.upper + 1) for s in stones]
    for combo in itertools.product(*ranges):
        full = {s.id: v for s, v in zip(stones, combo)}
        if score_of(stones, full) != original:
            continue
        kept = {s.id: full[s.id] for s in remaining}
        sc = score_of(remaining, kept)
        outcomes.setdefault(sc, full)
    return outcomes


def random_stones(rng):
    n = rng.randint(0, 8)
    stones = []
    for i in range(n):
        color = "red" if rng.random() < 0.5 else "yellow"
        lo = rng.randint(1, 8)
        width = rng.randint(0, 2)
        stones.append(Stone(f"S{i}", color, lo, lo + width))
    return stones


def main():
    rng = random.Random(20261127)
    failures = 0
    trials = 2500

    all_targets = [(r, y) for r in range(9) for y in range(9) if not (r and y)]

    for t in range(trials):
        stones = random_stones(rng)
        for target in all_targets:
            got = find_feasible(stones, target)
            want = brute_feasible(stones, target)
            ok_got = got is not None
            ok_want = want is not None
            if ok_got != ok_want:
                failures += 1
                print(
                    f"[FEASIBLE MISMATCH] stones={stones} target={target} "
                    f"engine={ok_got} brute={ok_want}"
                )
                continue
            if ok_got:
                # 引擎给出的赋值必须合法且确实重现 target
                d = got.distances
                assert all(s.lower <= d[s.id] <= s.upper for s in stones)
                assert score_of(stones, d) == target

        if stones:
            disputed = rng.choice(stones).id
            # 原分只取当前区间下确实可重现的比分，否则移除复核无定义域
            feasible_targets = [
                t for t in all_targets if brute_feasible(stones, t) is not None
            ]
            for original in feasible_targets:
                got_outcomes = dict(
                    enumerate_removal_outcomes(stones, disputed, original)
                )
                want_outcomes = brute_removal(stones, disputed, original)
                if set(got_outcomes) != set(want_outcomes):
                    failures += 1
                    print(
                        f"[REMOVAL MISMATCH] stones={stones} disputed={disputed} "
                        f"original={original} engine={sorted(got_outcomes)} "
                        f"brute={sorted(want_outcomes)}"
                    )
                    continue
                remaining = [s for s in stones if s.id != disputed]
                for sc, assignment in got_outcomes.items():
                    d = assignment.distances
                    # 见证含全部壶且落在各自闭区间内
                    assert all(s.lower <= d[s.id] <= s.upper for s in stones)
                    # 保留全部壶必须复算原分
                    assert score_of(stones, d) == original
                    # 仅删争议壶、其余距离照用，必须复算所列新分
                    kept = {s.id: d[s.id] for s in remaining}
                    assert score_of(remaining, kept) == sc

    # 定向边界用例：等距、无壶、单队、区间交恰为一点
    fixed = [
        ([], (0, 0), True),
        ([Stone("a", "red", 5, 5)], (1, 0), True),
        ([Stone("a", "red", 5, 5), Stone("b", "yellow", 5, 5)], (0, 0), True),
        ([Stone("a", "red", 5, 5), Stone("b", "yellow", 6, 6)], (1, 0), True),
        ([Stone("a", "red", 6, 6), Stone("b", "yellow", 5, 5)], (0, 1), True),
        # 区间只在端点处相交 -> 平局可行
        ([Stone("a", "red", 1, 5), Stone("b", "yellow", 5, 9)], (0, 0), True),
        # 区间不相交，平局不可行
        ([Stone("a", "red", 1, 4), Stone("b", "yellow", 5, 9)], (0, 0), False),
        # 红 2 枚都必须能严格小于黄队最近
        (
            [
                Stone("r1", "red", 1, 2),
                Stone("r2", "red", 3, 4),
                Stone("y1", "yellow", 4, 6),
            ],
            (2, 0),
            True,
        ),
        # r2 下界 4 与 y1 下界 4：y1 可取 6 使 r2(4) 严格更近 -> 2:0 可行；
        # 但 r2 无法取到 <4，所以若 y1 固定为 4 则红队只有 1 分（由随机用例覆盖）
        (
            [
                Stone("r1", "red", 1, 2),
                Stone("r2", "red", 4, 8),
                Stone("y1", "yellow", 4, 6),
            ],
            (2, 0),
            True,
        ),
        # r2 下界 7，而 y1 最多 6：r2 不可能严格小于黄队最近壶 -> 红最多 1 分
        (
            [
                Stone("r1", "red", 1, 2),
                Stone("r2", "red", 7, 8),
                Stone("y1", "yellow", 4, 6),
            ],
            (2, 0),
            False,
        ),
    ]
    for stones, target, expect in fixed:
        got = find_feasible(stones, target) is not None
        if got != expect:
            failures += 1
            print(f"[FIXED MISMATCH] stones={stones} target={target} "
                  f"engine={got} expect={expect}")

    print(f"trials={trials} fixed_cases={len(fixed)} failures={failures}")
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
