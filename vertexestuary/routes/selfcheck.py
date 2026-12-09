"""内置自检：稀疏引擎 vs 独立稠密参考 + 分片批次端到端装载。

运行::

    python3 -B -m vertexestuary.routes --selfcheck

全部通过时打印 ``SELFCHECK OK`` 并返回 0；否则抛出断言错误。
"""
from __future__ import annotations

import json
import tempfile
from pathlib import Path
from random import Random

from .bundle_io import load_bundle
from .engine import solve_bundle, solve_query
from .model import EdgeRecord, GraphData, PartitionData, RouteQuery
from .oracle import dense_reference


def _random_instance(rng: Random, n_vertices: int, n_zones: int, deadline: int,
                     route_len: int) -> tuple[GraphData, PartitionData, RouteQuery]:
    vertex_names = [f"v{i}" for i in range(n_vertices)]
    zone_names = [f"Z{z}" for z in range(n_zones)]
    assignment = {v: zone_names[rng.randrange(n_zones)] for v in vertex_names}

    edges: list[EdgeRecord] = []
    # 保证连通性的随机树 + 额外随机边（含跨区边）。
    for i in range(1, n_vertices):
        j = rng.randrange(i)
        edges.append(EdgeRecord(vertex_names[i], vertex_names[j],
                                round(rng.uniform(0.5, 4.0), 6)))
    for _ in range(n_vertices * 2):
        a, b = rng.sample(vertex_names, 2)
        edges.append(EdgeRecord(a, b, round(rng.uniform(0.2, 5.0), 6)))

    start_zone = zone_names[0]
    start_members = [v for v, z in assignment.items() if z == start_zone]
    if len(start_members) < 2:
        # 强制让起点区至少有两个顶点。
        for v in vertex_names[:2]:
            assignment[v] = start_zone
        start_members = [v for v, z in assignment.items() if z == start_zone]

    # 构造一条合法路线：首尾起点区，中途不含起点区，相邻不同。
    middle_zones = [z for z in zone_names if z != start_zone]
    if len(middle_zones) == 1:
        route_len = 3  # 两区时唯一合法序列为 S, A, S
    route = [start_zone]
    middle_count = route_len - 2
    for _ in range(middle_count):
        choices = [z for z in middle_zones if z != route[-1]]
        if not choices:  # 理论上已由 route_len 选择保证，这里兜底交替。
            choices = middle_zones
        route.append(rng.choice(choices))
    route.append(start_zone)

    weights = {v: round(rng.uniform(0.0, 3.0), 6) for v in start_members}
    if rng.random() < 0.2:
        for v in weights:
            weights[v] = 0.0  # 偶尔出现零权重？整组仍可能非零；单查询全零另测。

    graph = GraphData(version="self-g", vertices=tuple(vertex_names), edges=tuple(edges))
    partition = PartitionData(version="self-p", vertex_zone=assignment, zones=tuple(zone_names))
    query = RouteQuery(
        id="self-q", start_zone=start_zone, route=tuple(route),
        deadline=deadline, vertex_weights=weights,
        graph_version="self-g", partition_version="self-p",
    )
    return graph, partition, query


def _assert_close(actual: float, expected: float, tol: float = 1e-12, what: str = "") -> None:
    if abs(actual - expected) > tol + 1e-12 * max(1.0, abs(expected)):
        raise AssertionError(f"{what}: engine={actual!r} dense={expected!r} diff={abs(actual - expected):.3e}")


def run_selfcheck() -> dict:
    rng = Random(20261209)
    worst = 0.0
    for case in range(60):
        n_v = rng.randint(4, 26)
        n_z = rng.randint(2, 6)
        deadline = rng.randint(1, 40)
        route_len = rng.randint(3, 7)
        graph, partition, query = _random_instance(rng, n_v, n_z, deadline, route_len)

        result = solve_query(query, graph, partition)
        ref = dense_reference(query, graph, partition)
        if result.status != ref["status"]:
            raise AssertionError(f"case {case}: status {result.status} vs {ref['status']}")
        if result.status != "ok":
            continue
        for t, (a, b) in enumerate(zip(result.completion_by_step, ref["completion_by_step"]), 1):
            _assert_close(a, b, what=f"case {case} step {t} completion")
            worst = max(worst, abs(a - b))
        for key_eng, key_ref in (("deviation", "deviation"), ("stalled", "stalled"),
                                 ("timeout", "timeout"), ("completion_total", "completion_total")):
            a = getattr(result, key_eng)
            b = ref[key_ref]
            _assert_close(a, b, what=f"case {case} {key_eng}")
            worst = max(worst, abs(a - b))
        total = result.mass_sum or 0.0
        if abs(total - 1.0) > 1e-10:
            raise AssertionError(f"case {case}: mass sum {total}")

    # 全零权重 -> 不可估计。
    graph, partition, query = _random_instance(rng, 6, 3, 10, 4)
    zero_query = RouteQuery(
        id="zero", start_zone=query.start_zone, route=query.route, deadline=10,
        vertex_weights={v: 0.0 for v in graph.vertices},
    )
    zres = solve_query(zero_query, graph, partition)
    if zres.status != "unestimable":
        raise AssertionError(f"zero-weight query status={zres.status}")

    # 隔离起点顶点 -> 停滞质量 = 其出发权重份额。
    iso_graph = GraphData(
        version="iso-g",
        vertices=("s0", "s1", "a0"),
        edges=(EdgeRecord("s1", "a0", 1.0),),  # s0 孤立
    )
    iso_part = PartitionData(
        version="iso-p",
        vertex_zone={"s0": "S", "s1": "S", "a0": "A"},
        zones=("S", "A"),
    )
    iso_query = RouteQuery(
        id="iso", start_zone="S", route=("S", "A", "S"), deadline=5,
        vertex_weights={"s0": 1.0, "s1": 1.0},
    )
    ires = solve_query(iso_query, iso_graph, iso_part)
    if ires.status != "ok" or abs(ires.stalled - 0.5) > 1e-12:
        raise AssertionError(f"isolated start mass stalled={ires.stalled} status={ires.status}")
    # s1(0.5) -> a0(A) step1 -> s1(S) step2 completes exactly at step 2.
    if abs(ires.completion_total - 0.5) > 1e-12:
        raise AssertionError(f"expected completion_total 0.5, got {ires.completion_total}")
    if abs(ires.completion_by_step[1] - 0.5) > 1e-12 or abs(ires.completion_by_step[0]) > 1e-12:
        raise AssertionError(f"completion must land at step 2: {ires.completion_by_step}")
    if abs(ires.timeout - 0.0) > 1e-12 or abs(ires.deviation - 0.0) > 1e-12:
        raise AssertionError("mixed isolated/round-trip case must have no timeout/deviation mass")

    # 全部起点顶点孤立 -> 全部质量停滞在第 0 步。
    all_iso_graph = GraphData(version="iso2-g", vertices=("s0",), edges=())
    all_iso_part = PartitionData(version="iso2-p", vertex_zone={"s0": "S"}, zones=("S", "A"))
    all_iso_query = RouteQuery(
        id="all-iso", start_zone="S", route=("S", "A", "S"), deadline=3,
        vertex_weights={"s0": 2.0},
    )
    ares = solve_query(all_iso_query, all_iso_graph, all_iso_part)
    if ares.status != "ok" or abs(ares.stalled - 1.0) > 1e-12 or abs(ares.timeout) > 1e-12:
        raise AssertionError(f"all-isolated case: {ares.to_dict()}")

    # 分片批次端到端：写一个声明版本分片的小批次并经 load_bundle + solve_bundle。
    with tempfile.TemporaryDirectory(prefix="route-selfcheck-") as tmp:
        root = Path(tmp)
        (root / "graph").mkdir()
        (root / "partitions").mkdir()
        (root / "graph" / "g1-0.jsonl").write_text(
            json.dumps({"u": "s", "v": "a", "w": 2}) + "\n"
            + json.dumps({"u": "a", "v": "r", "w": 1}) + "\n"
            + json.dumps({"u": "r", "v": "s", "w": 1}) + "\n",
            encoding="utf-8",
        )
        (root / "graph" / "g1-1.jsonl").write_text(
            json.dumps({"u": "s", "v": "x", "w": 1}) + "\n", encoding="utf-8"
        )
        (root / "partitions" / "p1-0.jsonl").write_text(
            json.dumps({"vertex": "s", "zone": "S"}) + "\n"
            + json.dumps({"vertex": "x", "zone": "S"}) + "\n",
            encoding="utf-8",
        )
        (root / "partitions" / "p1-1.jsonl").write_text(
            json.dumps({"vertex": "a", "zone": "A"}) + "\n"
            + json.dumps({"vertex": "r", "zone": "R"}) + "\n",
            encoding="utf-8",
        )
        (root / "queries.json").write_text(json.dumps({
            "queries": [{
                "id": "e2e",
                "start_zone": "S",
                "route": ["S", "A", "R", "S"],
                "deadline": 12,
                "vertex_weights": {"s": 1.0, "x": 0.0},
            }]
        }), encoding="utf-8")
        manifest = {
            "graph_version": "g1",
            "partition_version": "p1",
            "graph_shards": ["graph/g1-0.jsonl", "graph/g1-1.jsonl"],
            "partition_shards": ["partitions/p1-0.jsonl", "partitions/p1-1.jsonl"],
            "queries": "queries.json",
        }
        (root / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
        bundle = load_bundle(root)
        results = solve_bundle(bundle)
        if len(results) != 1 or results[0].status != "ok":
            raise AssertionError(f"e2e batch results: {[r.to_dict() for r in results]}")
        if abs(results[0].mass_sum - 1.0) > 1e-10:
            raise AssertionError(f"e2e mass sum {results[0].mass_sum}")

        # 缺失分片必须触发 BundleIncomplete。
        (root / "graph" / "g1-1.jsonl").unlink()
        try:
            load_bundle(root)
        except Exception as exc:  # noqa: BLE001
            from .model import BundleIncomplete
            if not isinstance(exc, BundleIncomplete):
                raise AssertionError(f"expected BundleIncomplete, got {type(exc)}: {exc}")
        else:
            raise AssertionError("missing shard did not trigger BundleIncomplete")

    return {"cases": 60, "worst_engine_vs_dense_abs": worst, "checks": [
        "sparse-vs-dense random instances", "zero-weight unestimable",
        "isolated-start stall", "sharded bundle end-to-end", "missing-shard gate",
    ]}
