"""带权图上的区路线查询求解器（稀疏动态规划）。

状态空间为 ``(当前顶点, 路线相位 i)``：相位 ``i`` 表示当前所在区恰好是
路线序列的第 ``i`` 个地区 ``seq[i]``，且此前的换区序列与路线前缀一致。

每推进一步（步数 +1）：

* 走向同区顶点：区未变，相位不变（同区停留照常计时，但不重复记换区）；
* 跨区且目的地正是下一个预期地区 ``seq[i+1]``：相位前进；若
  ``i+1 == len(seq)-1``（即回到起点区且路线完整），该质量计入本步首次
  完成；
* 跨区进入任何其他区（含提前返回起点区）：计入偏离并沉没；
* 当前顶点没有任何邻居（加权度为 0）且预算尚有剩余：计入停滞并沉没；
* 推满 ``deadline`` 步后仍在活动状态的质量：计入超时。

实现只遍历稀疏邻接表，不构造全图稠密矩阵；浮点全程使用 float64，
关键求和使用 :func:`math.fsum`，相对独立稠密参考的误差远小于 1e-9。
"""
from __future__ import annotations

from collections import defaultdict
from math import fsum
from typing import Any, Mapping, Sequence

from .model import (
    Bundle,
    GraphData,
    PartitionData,
    QueryLoadFailure,
    QueryResult,
    RouteQuery,
    RouteSpecError,
)

__all__ = [
    "CompiledGraph",
    "CompiledPartition",
    "solve_query",
    "solve_bundle",
    "solve_queries",
]


class KeyIndex:
    """稳定标识 -> 紧凑整数编号，兼容 JSON 中整数/字符串形式的同一标识。"""

    def __init__(self, keys: Sequence[Any]):
        self.keys: list[Any] = []
        self._exact: dict[Any, int] = {}
        self._coerce: dict[str, int] = {}
        for key in keys:
            self.add(key)

    def add(self, key: Any) -> int:
        if key in self._exact:
            return self._exact[key]
        # JSON 对象键恒为字符串：整数标识 0 与字符串 "0" 视为同一稳定标识。
        coerced = self._coerce.get(str(key))
        if coerced is not None:
            return coerced
        idx = len(self.keys)
        self.keys.append(key)
        self._exact[key] = idx
        self._coerce[str(key)] = idx
        return idx

    def resolve(self, key: Any, what: str = "identifier") -> int:
        if key in self._exact:
            return self._exact[key]
        idx = self._coerce.get(str(key))
        if idx is not None:
            return idx
        if isinstance(key, str):
            try:
                return self.resolve(int(key), what)
            except (ValueError, TypeError):
                pass
        raise RouteSpecError(f"unknown {what}: {key!r}")

    def __len__(self) -> int:
        return len(self.keys)


class CompiledGraph:
    """合并平行边并归一化为随机游走转移行的不可变图。

    ``extra_vertices`` 给出只出现在完整分区中、不出现在边/顶点表里的
    顶点（例如图分片只含原始边时的孤立顶点）；它们参与编号且转移行为空。
    """

    def __init__(self, graph: GraphData, extra_vertices: Sequence[Any] = ()):
        self.graph = graph
        self.index = KeyIndex(graph.vertices)
        for edge in graph.edges:
            self.index.add(edge.left)
            self.index.add(edge.right)
        for vertex in extra_vertices:
            self.index.add(vertex)
        n = len(self.index)

        # 合并平行边：无向边按规范化端点对收集原始权值，再以 fsum 求和。
        pairs: dict[tuple[int, int], list[float]] = defaultdict(list)
        for edge in graph.edges:
            a = self.index.resolve(edge.left, "vertex")
            b = self.index.resolve(edge.right, "vertex")
            lo, hi = (a, b) if a <= b else (b, a)
            pairs[(lo, hi)].append(edge.weight)

        merged: dict[tuple[int, int], float] = {
            pair: fsum(weights) for pair, weights in pairs.items()
        }

        row_weights: list[list[tuple[int, float]]] = [[] for _ in range(n)]
        degree = [0.0] * n
        for (a, b), weight in merged.items():
            row_weights[a].append((b, weight))
            degree[a] += weight
            if a != b:  # 自环只计一次 incidence
                row_weights[b].append((a, weight))
                degree[b] += weight

        self.adjacency: tuple[tuple[tuple[int, float], ...], ...] = tuple(
            tuple(sorted(row)) for row in row_weights
        )
        self.degree: tuple[float, ...] = tuple(degree)
        self.transition: tuple[tuple[tuple[int, float], ...], ...] = tuple(
            tuple((u, w / degree[v]) for u, w in row) if degree[v] > 0.0 else ()
            for v, row in enumerate(self.adjacency)
        )

    def vertex_id(self, key: Any) -> int:
        return self.index.resolve(key, "vertex")


class CompiledPartition:
    """分区映射编译为紧凑顶点 -> 区编号，并给区标识稳定顺序。"""

    def __init__(self, partition: PartitionData, graph: CompiledGraph):
        self.partition = partition
        zone_keys: list[Any] = list(partition.zones)
        for zone in partition.vertex_zone.values():
            if zone not in zone_keys:
                zone_keys.append(zone)
        self.zone_index = KeyIndex(zone_keys)
        self.zone_of_vertex: list[int] = [-1] * len(graph.index)
        for vertex_key, zone_key in partition.vertex_zone.items():
            vid = graph.vertex_id(vertex_key)
            zid = self.zone_index.resolve(zone_key, "zone")
            self.zone_of_vertex[vid] = zid
        missing = [
            graph.index.keys[v]
            for v, z in enumerate(self.zone_of_vertex)
            if z < 0
        ]
        if missing:
            raise RouteSpecError(
                f"partition {partition.version!r} is not complete for graph "
                f"{graph.graph.version!r}; unassigned vertices: {missing[:10]}"
                + (" ..." if len(missing) > 10 else "")
            )

    def zone_id(self, key: Any) -> int:
        return self.zone_index.resolve(key, "zone")

    def zone_key(self, zid: int) -> Any:
        return self.zone_index.keys[zid]


def _initial_distribution(
    query: RouteQuery,
    graph: CompiledGraph,
    partition: CompiledPartition,
    start_zid: int,
) -> tuple[dict[int, float], float]:
    """按给定非负权重构造起点区顶点的出发分布。

    权重键通过标识兼容解析；只取属于起点区的顶点权重。返回
    ``(紧凑顶点 -> 归一化质量, 总权重)``；总权重为 0 时返回空分布。
    """
    weighted: dict[int, float] = defaultdict(float)
    total_parts: list[float] = []
    for vertex_key, weight in query.vertex_weights.items():
        vid = graph.vertex_id(vertex_key)
        if partition.zone_of_vertex[vid] != start_zid:
            # 契约规定权重描述起点区各顶点；其他区的权重不参与出发分布。
            continue
        weighted[vid] += float(weight)
        total_parts.append(float(weight))
    total = fsum(total_parts)
    if total <= 0.0:
        return {}, 0.0
    return {vid: w / total for vid, w in weighted.items() if w > 0.0}, total


def solve_query(
    query: RouteQuery,
    graph: GraphData | CompiledGraph,
    partition: PartitionData | CompiledPartition,
) -> QueryResult:
    """求解单个路线查询。``graph``/``partition`` 可传原始数据或已编译对象。"""
    try:
        if isinstance(graph, CompiledGraph):
            cg = graph
        else:
            partition_keys = tuple(partition.vertex_zone.keys()) if isinstance(partition, PartitionData) else ()
            cg = CompiledGraph(graph, extra_vertices=partition_keys)
        cp = (
            partition
            if isinstance(partition, CompiledPartition)
            else CompiledPartition(partition, cg)
        )

        start_zid = cp.zone_id(query.start_zone)
        route_zids = tuple(cp.zone_id(zone) for zone in query.route)
        k = len(route_zids) - 1  # 路线换区次数；活动相位为 0..k-1

        initial, total_weight = _initial_distribution(query, cg, cp, start_zid)
        if total_weight <= 0.0 or not initial:
            return QueryResult(
                query_id=query.id,
                status="unestimable",
                total_start_weight=total_weight,
                graph_version=query.graph_version or cg.graph.version,
                partition_version=query.partition_version or cp.partition.version,
                start_zone=query.start_zone,
                route=query.route,
                deadline=query.deadline,
                message="total start vertex weight is zero; departure distribution is unestimable",
            )

        deadline = query.deadline
        completion = [0.0] * deadline
        deviation_by_step = [0.0] * deadline
        stalled_by_step = [0.0] * deadline

        # states[i]: 相位 i 上各顶点的活动质量（时间 t=已走步数）。
        states: list[dict[int, float]] = [{} for _ in range(k)]
        states[0] = dict(initial)

        zone_of = cp.zone_of_vertex
        transition = cg.transition

        for t in range(deadline):
            nxt: list[dict[int, float]] = [{} for _ in range(k)]
            comp_step = 0.0
            dev_step = 0.0
            stall_step = 0.0

            for i in range(k):
                current_zone = route_zids[i]
                next_zone = route_zids[i + 1]
                bucket = states[i]
                if not bucket:
                    continue
                same_bucket = nxt[i]
                advance_bucket = nxt[i + 1] if i + 1 < k else None
                is_final_advance = i + 1 == k

                for vertex, mass in bucket.items():
                    if mass == 0.0:
                        continue
                    neighbors = transition[vertex]
                    if not neighbors:
                        # 尚有步数预算却无邻居可走 -> 停滞。
                        stall_step += mass
                        continue
                    for neighbor, prob in neighbors:
                        flow = mass * prob
                        destination_zone = zone_of[neighbor]
                        if destination_zone == current_zone:
                            # 同区移动：相位不变，步数照常计时。
                            same_bucket[neighbor] = (
                                same_bucket.get(neighbor, 0.0) + flow
                            )
                        elif destination_zone == next_zone:
                            if is_final_advance:
                                # 首次返回起点区且路线完整 -> 本步完成。
                                comp_step += flow
                            else:
                                advance_bucket[neighbor] = (
                                    advance_bucket.get(neighbor, 0.0) + flow
                                )
                        else:
                            # 提前返回起点区或进入顺序不符的区 -> 偏离。
                            dev_step += flow

            completion[t] = comp_step
            deviation_by_step[t] = dev_step
            stalled_by_step[t] = stall_step
            states = nxt

        timeout_parts = [mass for bucket in states for mass in bucket.values()]
        timeout_mass = fsum(timeout_parts) if timeout_parts else 0.0
        completion_total = fsum(completion)
        deviation_total = fsum(deviation_by_step)
        stalled_total = fsum(stalled_by_step)
        accounted = fsum(
            [completion_total, deviation_total, stalled_total, timeout_mass]
        )

        return QueryResult(
            query_id=query.id,
            status="ok",
            completion_by_step=tuple(completion),
            deviation=deviation_total,
            stalled=stalled_total,
            timeout=timeout_mass,
            total_start_weight=total_weight,
            completion_total=completion_total,
            mass_sum=accounted,
            mass_residual=1.0 - accounted,
            deviation_by_step=tuple(deviation_by_step),
            stalled_by_step=tuple(stalled_by_step),
            graph_version=query.graph_version or cg.graph.version,
            partition_version=query.partition_version or cp.partition.version,
            start_zone=query.start_zone,
            route=query.route,
            deadline=deadline,
        )
    except RouteSpecError as exc:
        return QueryResult(
            query_id=query.id,
            status="error",
            graph_version=query.graph_version,
            partition_version=query.partition_version,
            start_zone=query.start_zone,
            route=query.route,
            deadline=query.deadline,
            message=f"{type(exc).__name__}: {exc}",
        )


def solve_queries(
    queries: Sequence[RouteQuery | QueryLoadFailure],
    graphs: Mapping[str, GraphData],
    partitions: Mapping[str, PartitionData],
    *,
    default_graph_version: str | None = None,
    default_partition_version: str | None = None,
) -> list[QueryResult]:
    """按 (图版本, 分区版本) 分组编译并求解整批查询。"""
    pair_cache: dict[tuple[str, str], tuple[CompiledGraph, CompiledPartition]] = {}
    results: list[QueryResult] = []

    for query in queries:
        if isinstance(query, QueryLoadFailure):
            results.append(QueryResult(
                query_id=query.query_id, status="error", message=query.message,
            ))
            continue
        gv = query.graph_version or default_graph_version
        pv = query.partition_version or default_partition_version
        try:
            if gv not in graphs:
                raise RouteSpecError(
                    f"graph version {gv!r} is not among loaded shard versions: "
                    f"{sorted(graphs)}"
                )
            if pv not in partitions:
                raise RouteSpecError(
                    f"partition version {pv!r} is not among loaded shard versions: "
                    f"{sorted(partitions)}"
                )
            key = (gv, pv)
            compiled = pair_cache.get(key)
            if compiled is None:
                # 完整分区定义顶点全集（含边分片里不出现的孤立顶点）。
                cg = CompiledGraph(
                    graphs[gv], extra_vertices=tuple(partitions[pv].vertex_zone.keys())
                )
                cp = CompiledPartition(partitions[pv], cg)
                compiled = (cg, cp)
                pair_cache[key] = compiled
            cg, cp = compiled
            results.append(solve_query(query, cg, cp))
        except RouteSpecError as exc:
            results.append(
                QueryResult(
                    query_id=query.id,
                    status="error",
                    graph_version=gv,
                    partition_version=pv,
                    start_zone=query.start_zone,
                    route=query.route,
                    deadline=query.deadline,
                    message=f"{type(exc).__name__}: {exc}",
                )
            )
    return results


def solve_bundle(bundle: Bundle) -> list[QueryResult]:
    """求解已装载的 :class:`Bundle`。"""
    default_gv = bundle.manifest.get("graph_version")
    default_pv = bundle.manifest.get("partition_version")
    return solve_queries(
        bundle.queries,
        bundle.graph_versions,
        bundle.partition_versions,
        default_graph_version=default_gv,
        default_partition_version=default_pv,
    )
