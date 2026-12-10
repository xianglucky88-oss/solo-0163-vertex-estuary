"""独立稠密参考实现（仅供复核，交付路径不使用）。

与稀疏求解器完全不同的实现手法：把「甲状态 × 乙状态 × 是否已相遇」展开
成全量联合状态，直接用字典/稠密向量逐步扫描，每个时间步判定同处并
按首次相遇沉没后继续跟踪到吸收期限。不共享任何内核或增量邻接实现。

状态编码：``(pos_a, lab_a, pos_b, lab_b, met)``，``pos=-1`` 表示已吸收、
``lab>=0`` 为吸收类别；``met`` 为 0/1。
"""
from __future__ import annotations

from math import fsum

UNABSORBED = -1


def dense_reference(query, graph, seeds) -> dict:
    """返回与交付结果同构的字典（小图独立参考）。"""
    # ---- 独立编号、平行边合并与归一化 -------------------------------- #
    vkeys: list = list(graph.vertices)
    for edge in graph.edges:
        for endpoint in (edge.left, edge.right):
            if str(endpoint) not in [str(v) for v in vkeys]:
                vkeys.append(endpoint)
    vid_of = {str(key): i for i, key in enumerate(vkeys)}
    V = len(vkeys)

    pair_weights: dict[tuple[int, int], list[float]] = {}
    for edge in graph.edges:
        a, b = vid_of[str(edge.left)], vid_of[str(edge.right)]
        pair = (a, b) if a <= b else (b, a)
        pair_weights.setdefault(pair, []).append(edge.weight)
    rows: list[dict[int, float]] = [dict() for _ in range(V)]
    degree = [0.0] * V
    for (a, b), weights in pair_weights.items():
        w = fsum(weights)
        rows[a][b] = rows[a].get(b, 0.0) + w
        degree[a] += w
        if a != b:
            rows[b][a] = rows[b].get(a, 0.0) + w
            degree[b] += w
    transitions = [
        [(u, w / degree[v]) for u, w in sorted(rows[v].items())] if degree[v] > 0 else []
        for v in range(V)
    ]

    label_names: list[str] = []
    label_of = [-1] * V
    by_text = {}
    for vertex_key, label in seeds.seeds.items():
        text = str(label)
        if text not in by_text:
            by_text[text] = len(label_names)
            label_names.append(text)
        label_of[vid_of[str(vertex_key)]] = by_text[text]
    L = len(label_names)

    a0 = vid_of[str(query.start_a)]
    b0 = vid_of[str(query.start_b)]
    T, H = query.meeting_deadline, query.absorption_deadline
    if a0 == b0:
        return {"status": "error", "message": "starts coincide"}

    def moves(pos, lab, seed_naive=False):
        """独立单步分布：已吸收不动；无邻居 -> 空（停滞）。"""
        if pos < 0:
            return [(pos, lab, 1.0)]
        if not transitions[pos]:
            return []
        out = []
        for nxt, p in transitions[pos]:
            nl = label_of[nxt]
            out.append((-1, nl, p) if nl >= 0 else (nxt, -1, p))
        return out

    # ---- 全量联合 DP -------------------------------------------------- #
    pa, la = (a0, -1) if label_of[a0] < 0 else (-1, label_of[a0])
    pb, lb = (b0, -1) if label_of[b0] < 0 else (-1, label_of[b0])
    met0 = 0
    current: dict[tuple, float] = {(pa, la, pb, lb, met0): 1.0}

    meeting_by_step = [0.0] * T
    terminal_probability = 0.0
    terminal_by_step = [0.0] * (H + 1)

    for step in range(T):
        nxt: dict[tuple, float] = {}
        meet_mass = 0.0
        dual = 0.0
        for (pos_a, lab_a, pos_b, lab_b, met), mass in current.items():
            ma = moves(pos_a, lab_a)
            mb = moves(pos_b, lab_b)
            if not ma or not mb:
                continue  # 任一无邻居：停滞，不推进
            for na, nla, pra in ma:
                for nb, nlb, prb in mb:
                    flow = mass * pra * prb
                    if flow == 0.0:
                        continue
                    if nla >= 0 and nlb >= 0:
                        if nla != nlb:
                            dual += flow
                        continue
                    if met:
                        key = (na, nla, nb, nlb, 1)
                        nxt[key] = nxt.get(key, 0.0) + flow
                        continue
                    if nla >= 0 or nlb >= 0:
                        key = (na, nla, nb, nlb, 0)
                        nxt[key] = nxt.get(key, 0.0) + flow
                        continue
                    if na == nb:
                        meet_mass += flow
                        key = (na, nla, nb, nlb, 1)
                        nxt[key] = nxt.get(key, 0.0) + flow
                        continue
                    key = (na, nla, nb, nlb, 0)
                    nxt[key] = nxt.get(key, 0.0) + flow
        meeting_by_step[step] = meet_mass
        terminal_probability += dual
        terminal_by_step[step + 1] += dual
        current = nxt

    # 窗口之外继续推进到吸收期限。
    for step in range(T, H):
        nxt = {}
        dual = 0.0
        for (pos_a, lab_a, pos_b, lab_b, met), mass in current.items():
            ma = moves(pos_a, lab_a)
            mb = moves(pos_b, lab_b)
            if not ma or not mb:
                continue
            for na, nla, pra in ma:
                for nb, nlb, prb in mb:
                    flow = mass * pra * prb
                    if flow == 0.0:
                        continue
                    if nla >= 0 and nlb >= 0:
                        if nla != nlb:
                            dual += flow
                        continue
                    key = (na, nla, nb, nlb, met)
                    nxt[key] = nxt.get(key, 0.0) + flow
        terminal_probability += dual
        terminal_by_step[step + 1] += dual
        current = nxt

    # 已相遇质量用 met=1 继续推进到吸收期限，其终局已计入
    # terminal_probability。为拆分「相遇且终局」的逐步质量，独立重算一遍
    # 每步首次相遇时后续终局的条件质量。
    met_by_step = _met_terminal(a0, label_of[a0], b0, label_of[b0], T, H,
                                transitions, label_of)
    met_terminal = fsum(met_by_step)
    no_meeting = terminal_probability - met_terminal

    return {
        "status": "ok",
        "meeting_by_step": met_by_step,
        "meeting_by_step_first": meeting_by_step,
        "terminal_probability": terminal_probability,
        "no_meeting_unconditional": no_meeting,
        "met_terminal": met_terminal,
    }


def _met_terminal(a0, la0, b0, lb0, T, H, transitions, label_of):
    """独立重算每一步「相遇且终局」的无条件质量（全量联合 DP）。"""
    pa, la = (a0, -1) if la0 < 0 else (-1, la0)
    pb, lb = (b0, -1) if lb0 < 0 else (-1, lb0)
    current = {(pa, la, pb, lb, 0): 1.0}

    def moves(pos, lab):
        if pos < 0:
            return [(pos, lab, 1.0)]
        if not transitions[pos]:
            return []
        out = []
        for nxt, p in transitions[pos]:
            nl = label_of[nxt]
            out.append((-1, nl, p) if nl >= 0 else (nxt, -1, p))
        return out

    per_step = [0.0] * T
    for step in range(H):
        nxt = {}
        for (pos_a, lab_a, pos_b, lab_b, met), mass in current.items():
            ma = moves(pos_a, lab_a)
            mb = moves(pos_b, lab_b)
            if not ma or not mb:
                continue
            for na, nla, pra in ma:
                for nb, nlb, prb in mb:
                    flow = mass * pra * prb
                    if flow == 0.0:
                        continue
                    if nla >= 0 and nlb >= 0:
                        if met and nla != nlb:
                            per_step[met - 1] += flow
                        continue
                    new_met = met
                    if not met:
                        if nla >= 0 or nlb >= 0:
                            new_met = 0
                        elif na == nb and step + 1 <= T:
                            new_met = step + 1  # 记录首次相遇步（1 基）
                    key = (na, nla, nb, nlb, new_met)
                    nxt[key] = nxt.get(key, 0.0) + flow
        current = nxt
    return per_step
