"""批次求解入口：按 (图版本, 分区版本, 种子版本) 分组编译并求解。

不同批次中改变分区、换边的归属、重排查询或改变批大小都不改变按顶点
身份交付的概率：编译只以整图边明细和种子为准，分区仅做完整性核对。
"""
from __future__ import annotations

from .bundle_io import load_bundle, bundle_from_request  # re-export
from .compile import CompiledGraph
from .kernels import Kernels
from .model import (
    Bundle,
    EncounterQuery,
    EncounterResult,
    EncounterSpecError,
    QueryLoadFailure,
)
from .solver import solve_query

__all__ = ["solve_query", "solve_queries", "solve_bundle", "load_bundle", "bundle_from_request"]


def _compile_pair(graph_data, partition_data, seed_data, queries):
    """编译一个版本三元组，并核对分区完整性 / 种子合法性。

    顶点全集以「图顶点表 + 边端点 + 分区顶点」为准：只出现在完整分区里、
    不在边表里的孤立顶点也必须参与编号（它们无邻居，可产生停滞质量）。
    """
    extra = tuple(partition_data.vertex_zone.keys()) if partition_data else ()
    compiled = CompiledGraph(graph_data, seed_data, extra_vertices=extra)
    if partition_data:
        assigned = {str(vertex) for vertex in partition_data.vertex_zone}
        missing = [key for key in compiled.index.keys if str(key) not in assigned]
        if missing:
            raise EncounterSpecError(
                "partition is not complete for graph: unassigned vertices "
                f"{missing[:10]}" + (" ..." if len(missing) > 10 else ""))
    return compiled, partition_data, seed_data


def _validate_query(query: EncounterQuery, compiled) -> None:
    """顶点身份与期限契约（在编译上下文内核对）。"""
    try:
        compiled.vertex_id(query.start_a)
    except EncounterSpecError:
        raise EncounterSpecError(f"query {query.id!r}: unknown start_a vertex {query.start_a!r}")
    try:
        compiled.vertex_id(query.start_b)
    except EncounterSpecError:
        raise EncounterSpecError(f"query {query.id!r}: unknown start_b vertex {query.start_b!r}")
    if query.start_a == query.start_b or str(query.start_a) == str(query.start_b):
        raise EncounterSpecError(f"query {query.id!r}: the two start vertices must differ")


def _error_result(query, message):
    return EncounterResult(
        query_id=query.id, status="error",
        start_a=getattr(query, "start_a", None), start_b=getattr(query, "start_b", None),
        meeting_deadline=getattr(query, "meeting_deadline", None),
        absorption_deadline=getattr(query, "absorption_deadline", None),
        graph_version=getattr(query, "graph_version", None),
        partition_version=getattr(query, "partition_version", None),
        seed_version=getattr(query, "seed_version", None),
        message=message,
    )


def solve_queries(queries, graphs, partitions, seeds, *, default_graph_version=None,
                  default_partition_version=None, default_seed_version=None):
    """批量求解；返回结果列表（每个查询一条，含 error / unestimable）。"""
    cache: dict[tuple, CompiledGraph] = {}
    kernel_cache: dict[tuple, Kernels] = {}
    results = []
    for query in queries:
        if isinstance(query, QueryLoadFailure):
            results.append(EncounterResult(query_id=query.query_id, status="error",
                                           message=query.message))
            continue
        gv = query.graph_version or default_graph_version
        pv = query.partition_version or default_partition_version
        sv = query.seed_version or default_seed_version
        try:
            if gv not in graphs:
                raise EncounterSpecError(
                    f"query {query.id!r}: graph version {gv!r} not loaded; have {sorted(graphs)}")
            if pv not in partitions:
                raise EncounterSpecError(
                    f"query {query.id!r}: partition version {pv!r} not loaded; have {sorted(partitions)}")
            if sv not in seeds:
                raise EncounterSpecError(
                    f"query {query.id!r}: seed version {sv!r} not loaded; have {sorted(seeds)}")
            key = (gv, pv, sv)
            compiled = cache.get(key)
            if compiled is None:
                compiled, _, _ = _compile_pair(graphs[gv], partitions[pv], seeds[sv], ())
                cache[key] = compiled
            _validate_query(query, compiled)
            # 同一 (版本三元组, 起点对, 吸收期限) 复用单行者内核；
            # 内核只依赖起点可达支持与期限，与批大小、查询顺序无关。
            start_a_id = compiled.vertex_id(query.start_a)
            start_b_id = compiled.vertex_id(query.start_b)
            kernel_key = (key, min(start_a_id, start_b_id), max(start_a_id, start_b_id),
                          query.absorption_deadline)
            kernels = kernel_cache.get(kernel_key)
            if kernels is None:
                kernels = Kernels(compiled, (start_a_id, start_b_id), query.absorption_deadline)
                kernel_cache[kernel_key] = kernels
            results.append(solve_query(query, compiled, kernels))
        except EncounterSpecError as exc:
            results.append(_error_result(query, f"{type(exc).__name__}: {exc}"))
    return results


def solve_bundle(bundle: Bundle) -> list[EncounterResult]:
    return solve_queries(
        bundle.queries,
        bundle.graph_versions,
        bundle.partition_versions,
        bundle.seed_versions,
        default_graph_version=bundle.manifest.get("graph_version") if bundle.manifest else None,
        default_partition_version=bundle.manifest.get("partition_version") if bundle.manifest else None,
        default_seed_version=bundle.manifest.get("seed_version") if bundle.manifest else None,
    )
