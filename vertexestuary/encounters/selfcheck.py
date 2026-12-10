"""内置自检：稀疏求解器 vs 独立稠密参考，及分片批次端到端。

运行::

    python3 -B -m vertexestuary.encounters --selfcheck
"""
from __future__ import annotations

import json
import tempfile
from pathlib import Path
from random import Random

from .batch import solve_bundle
from .bundle_io import load_bundle
from .compile import compile_graph
from .model import EdgeRecord, EncounterQuery, GraphData, SeedData, PartitionData
from .oracle import dense_reference
from .solver import solve_query


def _random_instance(rng, n_vertices, n_labels, T, H):
    names = [f"v{i}" for i in range(n_vertices)]
    edges = []
    for i in range(1, n_vertices):
        j = rng.randrange(i)
        edges.append(EdgeRecord(names[i], names[j], round(rng.uniform(0.3, 4.0), 6)))
    for _ in range(n_vertices * 2):
        a, b = rng.sample(names, 2)
        edges.append(EdgeRecord(a, b, round(rng.uniform(0.2, 5.0), 6)))
    labels = [f"C{k}" for k in range(n_labels)]
    seed_vertices = rng.sample(names, rng.randint(1, max(1, n_vertices // 2)))
    seeds = {v: labels[k % n_labels] for k, v in enumerate(seed_vertices)}
    start_a, start_b = rng.sample(names, 2)
    graph = GraphData("g", tuple(names), tuple(edges))
    seed_data = SeedData("s", seeds)
    query = EncounterQuery("q", start_a, start_b, T, H)
    return graph, seed_data, query


def run_selfcheck() -> dict:
    rng = Random(20261209)
    worst = 0.0
    cases = 0
    for _ in range(60):
        n_vertices = rng.randint(5, 14)
        n_labels = rng.randint(2, 4)
        H = rng.randint(1, 8)
        T = rng.randint(0, H)
        graph, seed_data, query = _random_instance(rng, n_vertices, n_labels, T, H)
        compiled = compile_graph(graph, seed_data)
        result = solve_query(query, compiled)
        reference = dense_reference(query, graph, seed_data)
        if result.status == "unestimable" and reference["terminal_probability"] <= 1e-12:
            continue
        if result.status == "error" or reference["status"] != "ok":
            raise AssertionError(f"unexpected status engine={result.status} ref={reference.get('status')}")
        cases += 1
        checks = [
            ("terminal", result.terminal_probability, reference["terminal_probability"]),
            ("no_meeting", result.no_meeting_unconditional, reference["no_meeting_unconditional"]),
        ]
        for t, (got, want) in enumerate(
                zip(result.meeting_by_step_unconditional, reference["meeting_by_step"])):
            checks.append((f"meet@{t+1}", got, want))
        for name, got, want in checks:
            diff = abs(got - want)
            worst = max(worst, diff)
            if diff > 1e-12 + 1e-12 * max(1.0, abs(want)):
                raise AssertionError(f"{name}: engine={got!r} ref={want!r} diff={diff:.3e}")
        if abs(result.mass_sum - 1.0) > 1e-12:
            raise AssertionError(f"conditional mass sum {result.mass_sum}")

    # 不可估计：无种子 / 全部同类种子。
    graph = GraphData("g", ("a", "b"), (EdgeRecord("a", "b"),))
    empty = SeedData("s", {})
    result = solve_query(EncounterQuery("q", "a", "b", 1, 2), compile_graph(graph, empty))
    if result.status != "unestimable":
        raise AssertionError(f"seedless query status {result.status}")

    # 起点无邻居 / 到不了种子 -> 不产生吸收质量。
    lone = GraphData("g", ("a", "b", "s1", "s2"), (EdgeRecord("a", "s1"),))
    seed_data = SeedData("s", {"s1": "X", "s2": "Y"})
    result = solve_query(EncounterQuery("q", "a", "b", 2, 3), compile_graph(lone, seed_data))
    if result.status != "unestimable" or abs(result.terminal_probability) > 1e-15:
        raise AssertionError(f"unreachable-seed query must be unestimable, got {result.to_dict()}")

    # 分片批次端到端 + 缺分片闸门。
    with tempfile.TemporaryDirectory(prefix="encounter-selfcheck-") as tmp:
        root = Path(tmp)
        (root / "graph").mkdir()
        (root / "partitions").mkdir()
        (root / "seeds").mkdir()
        (root / "graph" / "g-0.jsonl").write_text(
            "\n".join(json.dumps(rec) for rec in (
                {"u": "a", "v": "b", "w": 2.0},
                {"u": "b", "v": "c", "w": 1.0},
                {"u": "a", "v": "s1", "w": 1.0},
                {"u": "c", "v": "s2", "w": 1.0},
            )) + "\n", encoding="utf-8")
        (root / "partitions" / "p-0.jsonl").write_text(
            json.dumps({"vertex": "a", "zone": "P"}) + "\n"
            + json.dumps({"vertex": "b", "zone": "P"}) + "\n"
            + json.dumps({"vertex": "c", "zone": "Q"}) + "\n"
            + json.dumps({"vertex": "s1", "zone": "S"}) + "\n"
            + json.dumps({"vertex": "s2", "zone": "S"}) + "\n",
            encoding="utf-8")
        (root / "seeds" / "s-0.jsonl").write_text(
            json.dumps({"vertex": "s1", "label": "X"}) + "\n"
            + json.dumps({"vertex": "s2", "label": "Y"}) + "\n",
            encoding="utf-8")
        (root / "queries.json").write_text(json.dumps({"queries": [{
            "id": "e2e", "start_a": "a", "start_b": "c",
            "meeting_deadline": 3, "absorption_deadline": 6,
        }]}), encoding="utf-8")
        manifest = {
            "graph_version": "g", "partition_version": "p", "seed_version": "s",
            "graph_shards": ["graph/g-0.jsonl"],
            "partition_shards": ["partitions/p-0.jsonl"],
            "seed_shards": ["seeds/s-0.jsonl"],
            "queries": "queries.json",
        }
        (root / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
        bundle = load_bundle(root)
        results = solve_bundle(bundle)
        if len(results) != 1 or results[0].status != "ok":
            raise AssertionError(f"e2e results {[r.to_dict() for r in results]}")
        (root / "seeds" / "s-0.jsonl").unlink()
        try:
            load_bundle(root)
        except Exception as exc:  # noqa: BLE001
            from .model import BundleIncomplete
            if not isinstance(exc, BundleIncomplete):
                raise AssertionError(f"expected BundleIncomplete, got {type(exc)}")
        else:
            raise AssertionError("missing seed shard did not trigger BundleIncomplete")

    return {"cases": cases, "worst_engine_vs_dense_abs": worst, "checks": [
        "sparse-vs-dense random instances", "unestimable without terminal mass",
        "unreachable-start yields no absorption mass", "sharded bundle end-to-end",
        "missing-shard gate", "conditional mass sums to 1",
    ]}
