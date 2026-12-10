"""双行者相遇 / 吸收的稀疏动态规划（交付路径）。

核心状态是**两个行者都尚未吸收**的顶点对 ``(p, q)``。每一步两人各自
按整图转移行独立走一步：

* 抵达种子即被吸收；若两人同一步分别被不同类别种子吸收，直接计入终局。
* 一人吸收、另一人仍在走：记入「单人继续」桶，只用于终局统计。
* 两人都未吸收且在**同一步抵达同一非种子顶点**：该步「首次相遇」，
  该配对质量随即按两人在该顶点走完余步（类别不同）折算终局概率后沉没。
* 任一未吸收行者无邻居：该质量停滞，既不吸收也遇不到（不计终局）。

相遇窗口恰好推进 ``T`` 步；窗口结束时仍存的配对 / 单人质量用单行者吸收
内核一次折算到吸收期限 ``H``，得到「期限内未相遇」的终局质量。因此
``Σ_t meeting_by_step[t] + no_meeting`` 恰等于无条件终局质量，逐项可条件化。

存储只与可达**非种子**顶点对成比例，按需分配，绝不预分配全图顶点数的
平方空间。
"""
from __future__ import annotations

from math import fsum

from .model import EncounterResult, EncounterQuery

UNABSORBED = -1


def solve_query(query: EncounterQuery, compiled, kernels=None) -> EncounterResult:
    """求解一个相遇查询。``kernels`` 可在这批查询间复用。"""
    from .kernels import Kernels
    from .model import EncounterSpecError

    try:
        start_a = compiled.vertex_id(query.start_a)
        start_b = compiled.vertex_id(query.start_b)
        if start_a == start_b:
            raise EncounterSpecError(f"query {query.id!r}: the two start vertices must differ")
        # 内核只在起点可达支持上建表；期限零时退化为空内核。
        if kernels is None:
            kernels = Kernels(compiled, (start_a, start_b), query.absorption_deadline)
        return _solve(query, compiled, kernels, start_a, start_b)
    except EncounterSpecError as exc:
        return EncounterResult(
            query_id=query.id, status="error",
            start_a=query.start_a, start_b=query.start_b,
            meeting_deadline=query.meeting_deadline,
            absorption_deadline=query.absorption_deadline,
            graph_version=query.graph_version,
            partition_version=query.partition_version,
            seed_version=query.seed_version,
            message=f"{type(exc).__name__}: {exc}",
        )


def _solve(query, compiled, kernels, start_a, start_b):
    T = query.meeting_deadline
    H = query.absorption_deadline
    transition = compiled.transition
    seed_label = compiled.seed_label

    la0 = seed_label[start_a]
    lb0 = seed_label[start_b]

    # pair: (p, q) -> mass，两人都未吸收。
    pair: dict[tuple[int, int], float] = {}
    # solo_a: (label, q) -> mass，甲已按 label 吸收，乙在 q（未吸收）。
    solo_a: dict[tuple[int, int], float] = {}
    solo_b: dict[tuple[int, int], float] = {}

    meeting_by_step = [0.0] * T
    meeting_vertex_by_step: list[dict] = [dict() for _ in range(T)]
    terminal_early = 0.0  # 相遇窗口内直接完成的双吸收终局质量。

    if la0 is None and lb0 is None:
        pair[(start_a, start_b)] = 1.0
    elif la0 is not None and lb0 is not None:
        if la0 != lb0:
            terminal_early += 1.0
    elif la0 is not None:
        solo_a[(la0, start_b)] = 1.0
    else:
        solo_b[(lb0, start_a)] = 1.0

    def advance_pair(pairs, step_index):
        """配对推进一个时间步；返回新配对。记录本步首次相遇。"""
        nonlocal terminal_early
        updated: dict[tuple[int, int], float] = {}
        dual_terminal = 0.0
        for (pa, pb), mass in pairs.items():
            if mass == 0.0:
                continue
            row_a = transition[pa]
            row_b = transition[pb]
            if not row_a or not row_b:
                # 任一无邻居的未吸收行者：停滞，不可能吸收或相遇。
                continue
            for na, prob_a in row_a:
                la = seed_label[na]
                base = mass * prob_a
                for nb, prob_b in row_b:
                    flow = base * prob_b
                    if flow == 0.0:
                        continue
                    lb = seed_label[nb]
                    if la is not None and lb is not None:
                        if la != lb:
                            dual_terminal += flow
                        continue
                    if la is not None:
                        solo_a[(la, nb)] = solo_a.get((la, nb), 0.0) + flow
                        continue
                    if lb is not None:
                        solo_b[(lb, na)] = solo_b.get((lb, na), 0.0) + flow
                        continue
                    if na == nb:
                        # 同一步抵达同一非种子顶点：本步首次相遇。
                        key = compiled.index.keys[na]
                        slot = meeting_vertex_by_step[step_index]
                        slot[key] = slot.get(key, 0.0) + flow
                        meeting_by_step[step_index] += flow
                        continue
                    updated[(na, nb)] = updated.get((na, nb), 0.0) + flow
        terminal_early += dual_terminal
        return updated

    def advance_solo(states):
        """单人继续桶推进一个时间步。返回新桶，并累积终局质量。"""
        nonlocal terminal_early
        updated: dict[tuple[int, int], float] = {}
        terminal = 0.0
        for (label, position), mass in states.items():
            if mass == 0.0:
                continue
            neighbors = transition[position]
            if not neighbors:
                continue
            for nxt, probability in neighbors:
                flow = mass * probability
                if flow == 0.0:
                    continue
                other = seed_label[nxt]
                if other is None:
                    updated[(label, nxt)] = updated.get((label, nxt), 0.0) + flow
                elif other != label:
                    terminal += flow
        terminal_early += terminal
        return updated

    for step in range(T):
        # 先推进「一位已吸收」的存量（时间为 step -> step+1），
        # 再推进配对；配对在本步产生的单人质量属于 step+1，不得再走一步。
        if solo_a:
            solo_a = advance_solo(solo_a)
        if solo_b:
            solo_b = advance_solo(solo_b)
        if pair:
            pair = advance_pair(pair, step)

    # ---- 窗口结束：折算「期限内未相遇」的无条件终局质量 -------------- #
    remaining = H - T
    no_meeting_unconditional = terminal_early
    for (pa, pb), mass in pair.items():
        no_meeting_unconditional += mass * kernels.different_class_pair(pa, pb, remaining)
    for (label, position), mass in solo_a.items():
        no_meeting_unconditional += mass * kernels.different_class_excluding(
            position, remaining, label)
    for (label, position), mass in solo_b.items():
        no_meeting_unconditional += mass * kernels.different_class_excluding(
            position, remaining, label)

    # ---- 相遇质量的终局折算 ------------------------------------------- #
    meeting_unconditional = [0.0] * T
    for step in range(T):
        mass_by_vertex = meeting_vertex_by_step[step]
        if not mass_by_vertex:
            continue
        steps_left = H - (step + 1)
        total = 0.0
        for key, mass in mass_by_vertex.items():
            if mass == 0.0:
                continue
            vertex = compiled.vertex_id(key)
            total += mass * kernels.different_class_pair(vertex, vertex, steps_left)
        meeting_unconditional[step] = total

    terminal_probability = fsum([no_meeting_unconditional, *meeting_unconditional])
    if not (terminal_probability > 0.0):
        return EncounterResult(
            query_id=query.id,
            status="unestimable",
            start_a=query.start_a,
            start_b=query.start_b,
            meeting_deadline=T,
            absorption_deadline=H,
            terminal_probability=0.0,
            meeting_by_step=(),
            meeting_by_step_unconditional=(),
            meeting_by_step_vertex=(),
            meeting_total=0.0,
            no_meeting_probability=0.0,
            no_meeting_unconditional=0.0,
            terminal_by_step=(),
            graph_version=query.graph_version,
            partition_version=query.partition_version,
            seed_version=query.seed_version,
            message=(
                "terminal condition (both walkers absorbed by seeds of different "
                "classes within the absorption deadline) has zero probability; "
                "conditional meeting probabilities are unestimable"
            ),
        )

    scale = terminal_probability
    meeting_conditional = tuple(value / scale for value in meeting_unconditional)
    meeting_conditional_vertex = tuple(
        {key: mass / scale for key, mass in slot.items()}
        for slot in meeting_vertex_by_step
    )
    no_meeting_conditional = no_meeting_unconditional / scale
    meeting_total_conditional = fsum(meeting_conditional)

    delivered = fsum([*meeting_conditional, no_meeting_conditional])

    return EncounterResult(
        query_id=query.id,
        status="ok",
        start_a=query.start_a,
        start_b=query.start_b,
        meeting_deadline=T,
        absorption_deadline=H,
        terminal_probability=terminal_probability,
        meeting_by_step=meeting_conditional,
        meeting_by_step_unconditional=tuple(meeting_unconditional),
        meeting_by_step_vertex=meeting_conditional_vertex,
        meeting_total=meeting_total_conditional,
        no_meeting_probability=no_meeting_conditional,
        no_meeting_unconditional=no_meeting_unconditional,
        terminal_by_step=tuple(meeting_unconditional),
        mass_sum=delivered,
        mass_residual=1.0 - delivered,
        graph_version=query.graph_version,
        partition_version=query.partition_version,
        seed_version=query.seed_version,
    )
