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
- 移除复核（本模块重点）：只考虑**能重现原比分的完整赋值**（含争议壶），
  在每一组这样的赋值里仅删除争议壶、其余壶距离原样保留，再取删除后比分
  的全部取值。完整赋值的结构只有“等距平局结构 T(t)”和“阈值取胜结构
  W(t, below)”两类，结构参数 t 只取区间端点及端点 +1，角色集合只是壶集合
  的子集，因此复杂度只与壶数（<=8）有关，**不随区间跨度增长**。

本模块只做纯函数计算，不依赖数据库或 Web 框架，便于单元测试。
"""

from __future__ import annotations

from dataclasses import dataclass
from itertools import combinations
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


# ---------------------------------------------------------------------------
# 移除复核：只在“能重现原比分的完整赋值”上移除争议壶
# ---------------------------------------------------------------------------


def _full_structures(
    stones: list[Stone], original: tuple[int, int]
) -> Iterable[tuple[str, dict]]:
    """枚举所有能重现原比分的完整赋值的“结构”。

    每个结构给出争议壶之外每枚壶必须满足的距离角色：
    - 平局结构 T(t)：所有壶取值 >= t，每队至少一枚恰为 t；
    - 取胜结构 W(t, below)：below 中胜方壶取值 < t，其余壶取值 >= t，
      负方至少一枚恰为 t，且 below 恰有 k=原分 枚。
    同一结构下只要各角色可行，就一定能构造出重现原分的完整赋值；
    结构参数 t 只取端点关键整数，角色只是壶集合的子集，与区间跨度无关。
    """
    red = [s for s in stones if s.color == RED]
    yellow = [s for s in stones if s.color == YELLOW]

    # 只有一队有壶：唯一结构是全部壶各自落在本区间内，删除后比分唯一
    if not red or not yellow:
        yield ("SINGLE", {})
        return

    if original == (0, 0):
        for t in _threshold_candidates(stones):
            if all(s.upper >= t for s in stones) and any(
                s.lower <= t <= s.upper for s in red
            ) and any(s.lower <= t <= s.upper for s in yellow):
                yield ("TIE", {"t": t})
        return

    scoring_is_red = original[0] > 0
    need = original[0] if scoring_is_red else original[1]
    winners = red if scoring_is_red else yellow
    losers = yellow if scoring_is_red else red
    winner_ids = {s.id for s in winners}

    for t in _threshold_candidates(stones):
        # 负方：无人被迫 < t，且至少一枚可承接 == t
        if any(s.upper < t for s in losers):
            continue
        if not any(s.lower <= t <= s.upper for s in losers):
            continue
        can_beat = [s for s in winners if s.lower < t]
        forced_beat = [s for s in winners if s.upper < t]
        if len(can_beat) < need or len(forced_beat) > need:
            continue
        forced_ids = {s.id for s in forced_beat}
        optional = [s for s in can_beat if s.id not in forced_ids]
        extra = need - len(forced_ids)
        for picked in combinations(optional, extra):
            below = forced_ids | {s.id for s in picked}
            # 防御性校验：角色集合必须与壶清单一致
            assert below <= winner_ids and len(below) == need
            yield ("WIN", {"t": t, "below": below,
                           "winners": winners, "losers": losers})


def _disputed_distance(
    disputed: Stone, kind: str, spec: dict
) -> Optional[int]:
    """为争议壶选一个满足完整结构角色的具体整数距离。"""
    if kind == "SINGLE":
        return disputed.lower
    if kind == "TIE":
        t = spec["t"]
        if disputed.upper < t:
            return None
        return max(disputed.lower, t)
    t = spec["t"]
    if disputed.id in spec["below"]:
        if disputed.lower >= t:
            return None
        return disputed.lower
    if disputed.upper < t:
        return None
    return max(disputed.lower, t)


def _restrict(stone: Stone, lo: int, hi: int) -> Optional[Stone]:
    """把壶区间与 [lo, hi] 相交，空集返回 None。"""
    new_lo = max(stone.lower, lo)
    new_hi = min(stone.upper, hi)
    if new_lo > new_hi:
        return None
    return Stone(stone.id, stone.color, new_lo, new_hi)


def _feasible_with_anchor(
    stones: list[Stone],
    target: tuple[int, int],
    t: int,
    require_eq_colors: set[str],
    forbid_eq_colors: set[str],
) -> Optional[dict[str, int]]:
    """在收窄后的区间上判定 target 可达，并附加 t 处的等距锚点约束。

    - require_eq_colors 中的队色必须至少有一枚壶恰取 t；
    - forbid_eq_colors 中的队色所有壶都必须严格避开 t（取 >t）。
    锚点只在 t 这一个整数上做区间成员判断，可行性本身仍走端点级阈值
    枚举，计算量与区间跨度无关。
    """
    red = [s for s in stones if s.color == RED]
    yellow = [s for s in stones if s.color == YELLOW]

    if target == (0, 0):
        if not stones:
            return {}
        if not red or not yellow:
            return None
        if RED in require_eq_colors and not any(
            s.lower <= t <= s.upper for s in red
        ):
            return None
        if YELLOW in require_eq_colors and not any(
            s.lower <= t <= s.upper for s in yellow
        ):
            return None
        if RED in forbid_eq_colors:
            red = [r for r in (_restrict(s, t + 1, s.upper) for s in red) if r]
            if len(red) != sum(1 for s in stones if s.color == RED):
                return None
        if YELLOW in forbid_eq_colors:
            yellow = [
                r for r in (_restrict(s, t + 1, s.upper) for s in yellow) if r
            ]
            if len(yellow) != sum(1 for s in stones if s.color == YELLOW):
                return None
        found = find_feasible(red + yellow, (0, 0))
        return found.distances if found is not None else None

    scoring_is_red = target[0] > 0
    need = target[0] if scoring_is_red else target[1]
    winner_color = RED if scoring_is_red else YELLOW
    loser_color = YELLOW if scoring_is_red else RED
    winners = [s for s in stones if s.color == winner_color]
    losers = [s for s in stones if s.color == loser_color]

    if not losers:
        # 剩余只有胜方一队：规则要求数全部壶，锚点只可能把取值推到 >t
        if need != len(winners):
            return None
        if winner_color in forbid_eq_colors:
            adjusted = [_restrict(s, t + 1, s.upper) for s in winners]
            if any(s is None for s in adjusted):
                return None
            winners = [s for s in adjusted if s is not None]
        return {s.id: s.lower for s in winners}

    if loser_color in forbid_eq_colors:
        adjusted_losers = [_restrict(s, t + 1, s.upper) for s in losers]
        if any(s is None for s in adjusted_losers):
            return None
        losers = [s for s in adjusted_losers if s is not None]
        found = find_feasible(winners + losers, target)
        return found.distances if found is not None else None

    if loser_color in require_eq_colors:
        # 负方必须有一枚恰为 t：直接在阈值 t 上做取胜构造并核对承接壶
        assignment = _winning_assignment(
            winners + losers, winners, losers, need, t
        )
        if assignment is None:
            return None
        if not any(
            s.lower <= t <= s.upper and assignment[s.id] == t for s in losers
        ):
            return None
        return assignment

    found = find_feasible(winners + losers, target)
    return found.distances if found is not None else None


def enumerate_removal_outcomes(
    stones: list[Stone],
    disputed_id: str,
    original: tuple[int, int],
) -> list[tuple[tuple[int, int], Assignment]]:
    """拿掉争议壶后枚举所有可能比分（去重），各附一组完整见证距离。

    语义（修复后）：
    - 只遍历**能重现原比分 original 的完整整数毫米测距**（含争议壶）；
    - 每组测距里仅删除争议壶，其余壶距离原样保留；
    - 收集删除后比分的全部取值；见证距离包含全部壶（含争议壶），
      删去争议壶即可复算所列比分，保留全部壶即可复算原比分。

    复杂度只依赖壶数 n（<=8）：完整赋值的结构只有 TIE/WIN（单队时仅一种），
    结构数为 O(2^n)；每个结构把剩余壶按角色收窄到端点级区间，再对 O(n) 个
    候选比分各做一次端点级可行性判定。阈值只枚举区间端点及端点 +1，
    **计算量不随区间跨度增长**。
    """
    disputed = next((s for s in stones if s.id == disputed_id), None)
    if disputed is None:
        raise ValueError(f"争议壶 {disputed_id} 不在壶清单中")

    remaining_stones = [s for s in stones if s.id != disputed_id]
    red_n = sum(1 for s in remaining_stones if s.color == RED)
    yel_n = sum(1 for s in remaining_stones if s.color == YELLOW)
    candidates = [(0, 0)]
    candidates.extend((k, 0) for k in range(1, red_n + 1))
    candidates.extend((0, k) for k in range(1, yel_n + 1))

    outcomes: dict[tuple[int, int], Assignment] = {}

    def _record(kept: dict[str, int], d_disputed: int) -> None:
        full = dict(kept)
        full[disputed_id] = d_disputed
        # 健全性：完整测距落在各壶闭区间内，且确实重现原分
        for s in stones:
            assert s.lower <= full[s.id] <= s.upper
        assert score_of(stones, full) == original
        score_after = score_of(remaining_stones, kept)
        outcomes.setdefault(score_after, Assignment(dict(full)))

    for kind, spec in _full_structures(stones, original):
        d_disputed = _disputed_distance(disputed, kind, spec)
        if d_disputed is None:
            continue

        if kind == "SINGLE":
            # 只有一队有壶：所有完整赋值结构相同，移除后比分唯一
            kept = {s.id: s.lower for s in remaining_stones}
            _record(kept, d_disputed)
            continue

        t = spec["t"]
        if kind == "TIE":
            # 角色：剩余壶全部 >=t
            restricted = [_restrict(s, t, s.upper) for s in remaining_stones]
            if any(s is None for s in restricted):
                continue
            restricted = [s for s in restricted if s is not None]
            red_restricted = [s for s in restricted if s.color == RED]
            yel_restricted = [s for s in restricted if s.color == YELLOW]
            disputed_covers = disputed.lower <= t <= disputed.upper

            # 显式枚举 t 的承接壶：每队各一枚（可由争议壶承接）。
            # 承接者之外的同队剩余壶必须避开 t，避免锚点被“顶替”。
            red_anchor_choices = [None] if disputed_covers and disputed.color == RED else []
            red_anchor_choices += [s.id for s in red_restricted
                                   if s.lower <= t <= s.upper]
            yel_anchor_choices = [None] if disputed_covers and disputed.color == YELLOW else []
            yel_anchor_choices += [s.id for s in yel_restricted
                                   if s.lower <= t <= s.upper]
            if not red_anchor_choices or not yel_anchor_choices:
                continue

            for red_anchor in red_anchor_choices:
                for yel_anchor in yel_anchor_choices:
                    forbid = set()
                    if red_anchor is None:
                        # 红队锚点是争议壶：红队剩余壶一律避开 t
                        forbid.add(RED)
                    if yel_anchor is None:
                        forbid.add(YELLOW)
                    anchored = []
                    for s in restricted:
                        if s.id in (red_anchor, yel_anchor):
                            anchored.append(Stone(s.id, s.color, t, t))
                        elif s.color in forbid:
                            r = _restrict(s, t + 1, s.upper)
                            if r is None:
                                break
                            anchored.append(r)
                        else:
                            anchored.append(s)
                    else:
                        for cand in candidates:
                            if cand in outcomes:
                                continue
                            kept = _feasible_with_anchor(
                                anchored, cand, t, set(), set()
                            )
                            if kept is not None:
                                _record(kept, d_disputed)
            continue

        # WIN 结构：below 中的胜方壶取 <t，其余壶取 >=t
        below = spec["below"]
        loser_color = spec["losers"][0].color
        restricted = []
        role_ok = True
        for s in remaining_stones:
            if s.id in below:
                r = _restrict(s, s.lower, t - 1)
            else:
                r = _restrict(s, t, s.upper)
            if r is None:
                role_ok = False
                break
            restricted.append(r)
        if not role_ok:
            continue

        disputed_is_loser_anchor = (
            disputed_id not in below
            and disputed.color == loser_color
            and disputed.lower <= t <= disputed.upper
        )
        require = set()
        forbid = set()
        if disputed_is_loser_anchor:
            # 争议壶承接 t：删除后剩余负方是否再取 t 都不破坏原结构，
            # 故既不要求也不禁止，让可行性判定自由枚举删除后的比分空间
            pass
        elif any(s.color == loser_color for s in restricted):
            # 负方承接壶仍在剩余壶中：必须有一枚剩余负方壶恰取 t
            require.add(loser_color)
        for cand in candidates:
            if cand in outcomes:
                continue
            kept = _feasible_with_anchor(
                restricted, cand, t, require, forbid
            )
            if kept is not None:
                _record(kept, d_disputed)

    return sorted(outcomes.items())
