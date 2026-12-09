"""独立参考实现：稠密增广矩阵步进（仅用于自检与复核，交付路径不使用）。

与 :mod:`vertexestuary.routes.engine` 的稀疏相位字典不同，这里把
``(顶点, 相位)`` 展平成 ``N = V * k`` 个稠密状态，显式构造转移矩阵与
每步的完成/偏离/停滞发射向量，再做稠密向量-矩阵乘。两套实现若在随机
实例上一致（绝对误差 < 1e-12），可交叉验证稀疏求解器的正确性。
"""
from __future__ import annotations

from math import fsum
from typing import Any

from .model import GraphData, PartitionData, RouteQuery, RouteSpecError


def dense_reference(
    query: RouteQuery,
    graph: GraphData,
    partition: PartitionData,
) -> dict[str, Any]:
    """返回与 :class:`QueryResult` 同构的字典（独立稠密算法）。"""
    # 独立编号：顶点表 + 边端点。
    vkeys: list[Any] = list(graph.vertices)
    for edge in graph.edges:
        for endpoint in (edge.left, edge.right):
            if endpoint not in vkeys:
                vkeys.append(endpoint)
    vid_of = {key: i for i, key in enumerate(vkeys)}
    V = len(vkeys)

    zkeys: list[Any] = list(partition.zones)
    for zone in partition.vertex_zone.values():
        if zone not in zkeys:
            zkeys.append(zone)
    zid_of = {key: i for i, key in enumerate(zkeys)}
    zone_of = [-1] * V
    for vkey, zkey in partition.vertex_zone.items():
        zone_of[vid_of[vkey]] = zid_of[zkey]

    # 合并平行边 + 归一化（独立写法）。
    acc: dict[tuple[int, int], float] = {}
    for edge in graph.edges:
        a = vid_of[edge.left]
        b = vid_of[edge.right]
        pair = (a, b) if a <= b else (b, a)
        acc[pair] = acc.get(pair, 0.0) + edge.weight
    row_weight: list[dict[int, float]] = [dict() for _ in range(V)]
    degree = [0.0] * V
    for (a, b), weight in acc.items():
        row_weight[a][b] = row_weight[a].get(b, 0.0) + weight
        degree[a] += weight
        if a != b:
            row_weight[b][a] = row_weight[b].get(a, 0.0) + weight
            degree[b] += weight
    transitions: list[list[tuple[int, float]]] = [
        [(u, w / degree[v]) for u, w in row_weight[v].items()] if degree[v] > 0 else []
        for v in range(V)
    ]

    start_zid = zid_of[query.start_zone]
    rz = [zid_of[zone] for zone in query.route]
    k = len(rz) - 1
    T = query.deadline

    # 初始分布（与引擎相同的语义，但独立实现归一）。
    init_weights: dict[int, float] = {}
    weight_total = 0.0
    for vkey, w in query.vertex_weights.items():
        vid = vid_of.get(vkey)
        if vid is None:
            vid = vid_of.get(str(vkey))
        if vid is None:
            parsed = _as_int(vkey)
            if parsed is not None:
                vid = vid_of.get(parsed)
        if vid is None or zone_of[vid] != start_zid:
            continue
        init_weights[vid] = init_weights.get(vid, 0.0) + w
        weight_total += w
    if weight_total <= 0.0 or not init_weights:
        return {"status": "unestimable", "total_start_weight": weight_total}

    N = V * k

    def state_index(v: int, i: int) -> int:
        return i * V + v

    matrix = [[0.0] * N for _ in range(N)]
    complete_emit = [0.0] * N
    dev_emit = [0.0] * N
    stall_emit = [0.0] * N

    for i in range(k):
        cur_zone = rz[i]
        next_zone = rz[i + 1]
        final_advance = i + 1 == k
        for v in range(V):
            s = state_index(v, i)
            if zone_of[v] != cur_zone:
                # 不可达状态（相位 i 的活动质量只可能在 seq[i] 区）。
                continue
            nbrs = transitions[v]
            if not nbrs:
                stall_emit[s] = 1.0
                continue
            for u, p in nbrs:
                zu = zone_of[u]
                if zu == cur_zone:
                    matrix[s][state_index(u, i)] += p
                elif zu == next_zone:
                    if final_advance:
                        complete_emit[s] += p
                    else:
                        matrix[s][state_index(u, i + 1)] += p
                else:
                    dev_emit[s] += p

    x = [0.0] * N
    for v, w in init_weights.items():
        x[state_index(v, 0)] = w / weight_total

    completion = [0.0] * T
    dev_step = [0.0] * T
    stall_step = [0.0] * T
    for t in range(T):
        completion[t] = fsum(x[s] * complete_emit[s] for s in range(N))
        dev_step[t] = fsum(x[s] * dev_emit[s] for s in range(N))
        stall_step[t] = fsum(x[s] * stall_emit[s] for s in range(N))
        x_new = [0.0] * N
        for s in range(N):
            xs = x[s]
            if xs == 0.0:
                continue
            row = matrix[s]
            for j, mp in enumerate(row):
                if mp:
                    x_new[j] += xs * mp
        x = x_new

    timeout_mass = fsum(x)
    completion_total = fsum(completion)
    deviation = fsum(dev_step)
    stalled = fsum(stall_step)
    accounted = fsum([completion_total, deviation, stalled, timeout_mass])
    return {
        "status": "ok",
        "completion_by_step": completion,
        "deviation_by_step": dev_step,
        "stalled_by_step": stall_step,
        "completion_total": completion_total,
        "deviation": deviation,
        "stalled": stalled,
        "timeout": timeout_mass,
        "mass_sum": accounted,
        "mass_residual": 1.0 - accounted,
        "total_start_weight": weight_total,
    }


def _as_int(key: Any) -> Any:
    if isinstance(key, str):
        try:
            return int(key)
        except ValueError:
            return None
    return None
