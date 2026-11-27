"""冰壶计分与距离区间约束求解核心。

规则（按题目给定口径）：
- 每枚营垒内的壶有一个到圆心的整数毫米距离 d_i，d_i 落在录入的闭区间
  [lower, upper] 内。
- 得分队只数比对方最近壶更近的壶。
- 两队最近壶等距，或双方都没有壶：0:0。
- 只有一队有壶：该队数全部壶。

求解思路（完备性可证）：
- 平局 0:0：等距距离 t 必须同时落在两队各至少一枚壶的区间内，取两队
  “可承接 t 的壶”的区间交判断。
- 某队得 k 分（双方都有壶）：设负方最近壶距离为阈值 t，则胜方恰有 k 枚壶
  可达 < t、其余壶可达 >= t，且负方至少一枚壶可达 == t。可行性只在各壶
  区间端点（及端点 +1）处发生变化，故枚举这些关键整数即可完备覆盖。
本模块只做纯函数计算，不依赖数据库或 Web 框架，便于单元测试。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Optional

RED = "red"
YELLOW = "yellow"
COLORS = (RED, YELLOW)


@dataclass(frozen=True)
class Stone:
    """一枚壶的测距信息。id 为壶编号，color 为队色。"""

    id: str
    color: str
    lower: int
    upper: int


@dataclass(frozen=True)
class Assignment:
    """一组让所有区间都成立的具体距离。"""

    distances: dict[str, int]


def score_of(stones: Iterable[Stone], distances: dict[str, int]) -> tuple[int, int]:
    """按给定距离计算比分，返回 (红队分, 黄队分)。"""
    red: list[int] = []
    yellow: list[int] = []
    for s in stones:
        d = distances[s.id]
        if s.color == RED:
            red.append(d)
        else:
            yellow.append(d)

    if red and yellow:
        mr, my = min(red), min(yellow)
        if mr == my:
            return (0, 0)
        if mr < my:
            return (sum(1 for d in red if d < my), 0)
        return (0, sum(1 for d in yellow if d < mr))
    if red:
        return (len(red), 0)
    if yellow:
        return (0, len(yellow))
    return (0, 0)


def _threshold_candidates(stones: list[Stone]) -> list[int]:
    """关键阈值整数：所有区间端点及端点 +1（去重升序）。

    对任一阈值 t，谓词“某壶能否取 <t / ==t / >=t”的真假只在 t 越过
    lower、upper、lower+1、upper+1 时改变；upper+1 对应负方最近壶落在所有
    壶区间之外的情形。枚举这些点即可完备覆盖。
    """
    points: set[int] = set()
    for s in stones:
        points.update((s.lower, s.lower + 1, s.upper, s.upper + 1))
    return sorted(points)


def _tie_assignment(stones: list[Stone]) -> Optional[dict[str, int]]:
    """构造两队最近壶等距的赋值（0:0 平局），无法等距时返回 None。

    t 必须被每队至少一枚壶的区间覆盖；取满足条件的最小整数 t，
    其余壶取 max(lower, t)，使两队最近壶都恰为 t。
    """
    red = [s for s in stones if s.color == RED]
    yellow = [s for s in stones if s.color == YELLOW]
    if not red or not yellow:
        return None

    for t in _threshold_candidates(stones):
        red_can = any(s.lower <= t <= s.upper for s in red)
        yel_can = any(s.lower <= t <= s.upper for s in yellow)
        # 所有壶都必须能取 >= t，否则会出现比 t 更近的壶，平局不成立
        all_ge = all(s.upper >= t for s in stones)
        if red_can and yel_can and all_ge:
            return {s.id: max(s.lower, t) for s in stones}
    return None


def _winning_assignment(
    stones: list[Stone],
    winners: list[Stone],
    losers: list[Stone],
    need: int,
    t: int,
) -> Optional[dict[str, int]]:
    """阈值 t 下构造胜方 need 枚壶严格小于 t 的赋值，不可行返回 None。

    条件：
    - 胜方至少 need 枚壶可达 <t（lower < t），且没有胜方壶被迫 <t 后仍溢出
      （被迫更近的壶数 <= need，即所有满足 upper < t 的胜方壶至多 need 枚）；
    - 负方至少一枚壶可达 ==t（lower <= t <= upper），且没有负方壶被迫 <t
      （所有负方壶 upper >= t）。
    其余壶一律取 >=t，保证计分壶恰为选中的 need 枚。
    """
    can_beat = [s for s in winners if s.lower < t]
    forced_beat = [s for s in winners if s.upper < t]
    if len(can_beat) < need or len(forced_beat) > need:
        return None
    if any(s.upper < t for s in losers):
        return None  # 负方存在被迫比 t 更近的壶
    if not any(s.lower <= t <= s.upper for s in losers):
        return None  # 负方最近壶无法落在 t

    # 被迫更近的壶必须入选，再从“可更近但不被迫”的壶中补齐到 need 枚
    chosen = {s.id for s in forced_beat}
    for s in can_beat:
        if len(chosen) >= need:
            break
        chosen.add(s.id)

    distances: dict[str, int] = {}
    for s in stones:
        if s.id in chosen:
            distances[s.id] = s.lower  # lower < t
        else:
            distances[s.id] = max(s.lower, t)  # >= t，负方承接壶恰为 t
    return distances


def find_feasible(
    stones: list[Stone], target: tuple[int, int]
) -> Optional[Assignment]:
    """寻找一组落在闭区间内、且比分为 target 的整数距离；找不到返回 None。"""
    red = [s for s in stones if s.color == RED]
    yellow = [s for s in stones if s.color == YELLOW]
    nr, ny = len(red), len(yellow)
    r_need, y_need = target

    # 基本形状检查
    if r_need < 0 or y_need < 0 or r_need > nr or y_need > ny:
        return None
    if r_need > 0 and y_need > 0:
        return None  # 规则下不可能两队同时得分

    if target == (0, 0):
        if not red and not yellow:
            return Assignment({})
        if not red or not yellow:
            return None  # 只有一队有壶时该队必得分，不可能 0:0
        tie = _tie_assignment(stones)
        return Assignment(tie) if tie is not None else None

    scoring_is_red = r_need > 0
    need = r_need if scoring_is_red else y_need

    # 只有一队有壶：该队全部壶计分，其余比分不可行
    if ny == 0:
        if scoring_is_red and need == nr:
            return Assignment({s.id: s.lower for s in stones})
        return None
    if nr == 0:
        if not scoring_is_red and need == ny:
            return Assignment({s.id: s.lower for s in stones})
        return None

    winners, losers = (red, yellow) if scoring_is_red else (yellow, red)
    for t in _threshold_candidates(stones):
        assignment = _winning_assignment(stones, winners, losers, need, t)
        if assignment is not None:
            return Assignment(assignment)
    return None


def enumerate_removal_outcomes(
    stones: list[Stone], disputed_id: str
) -> list[tuple[tuple[int, int], Assignment]]:
    """拿掉争议壶后枚举所有可能比分（去重），各附一组重现距离。

    可能比分空间有限：0:0（平局）、红队 1..剩余红壶数、黄队 1..剩余黄壶数。
    """
    remaining = [s for s in stones if s.id != disputed_id]
    red = [s for s in remaining if s.color == RED]
    yellow = [s for s in remaining if s.color == YELLOW]

    candidates: list[tuple[int, int]] = [(0, 0)]
    candidates.extend((k, 0) for k in range(1, len(red) + 1))
    candidates.extend((0, k) for k in range(1, len(yellow) + 1))

    outcomes: dict[tuple[int, int], Assignment] = {}
    for cand in candidates:
        found = find_feasible(remaining, cand)
        if found is not None:
            outcomes[cand] = found
    return sorted(outcomes.items())
