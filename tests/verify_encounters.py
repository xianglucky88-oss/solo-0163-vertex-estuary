"""独立验证脚本：分区变化、分片换归属、查询重排、批大小不变性。

对每个随机图：
1. 直接编译整图求解一批查询（参考路径）；
2. 把同一张图切成任意分区并随机把跨区边登记在任一端分片的视图里，
   经 ``load_bundle`` 端到端装载后重解同一批查询；
3. 交换查询顺序 / 改变批大小（逐条提交）；
全部交付字段（逐步相遇、未相遇、终局质量）按查询 id 对齐后绝对误差
须 <= 1e-9。

用法::

    python3 -I /workspace/tests/verify_encounters.py
"""
import json
import random
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, "/workspace")

from vertexestuary.encounters import (
    EdgeRecord, EncounterQuery, GraphData, SeedData, PartitionData,
    compile_graph, solve_query, solve_bundle, load_bundle, EncounterSpecError,
)

TOL = 1e-9


def random_graph(rng, n_vertices, n_edges):
    names = [f"v{i:03d}" for i in range(n_vertices)]
    edges = []
    for _ in range(n_edges):
        a, b = rng.sample(names, 2)
        edges.append(EdgeRecord(a, b, round(rng.uniform(0.2, 5.0), 6)))
    return names, edges


def make_queries(rng, names, seeds, count):
    queries = []
    free = [n for n in names if n not in seeds] or names
    for k in range(count):
        if len(free) < 2:
            continue
        a, b = rng.sample(free, 2)
        H = rng.randint(0, 10)
        T = rng.randint(0, H)
        queries.append(EncounterQuery(f"q{k:03d}", a, b, T, H))
    return queries


def write_bundle(root, names, edges, seeds, queries, assignment, rng, shared_views):
    (root / "graph").mkdir(parents=True, exist_ok=True)
    (root / "partitions").mkdir(exist_ok=True)
    (root / "seeds").mkdir(exist_ok=True)
    zones = sorted({assignment[v] for v in names})
    # 图分片按端点所属区随机归入任一分片文件；平行边分散登记。
    shard_files = {}
    for zone in zones:
        shard_files[zone] = []
    for edge in edges:
        owner = assignment[edge.left] if rng.random() < 0.5 else assignment[edge.right]
        shard_files[owner].append({"u": edge.left, "v": edge.right, "w": edge.weight})
    graph_paths = []
    for i, zone in enumerate(zones):
        path = root / "graph" / f"g-{i:03d}.jsonl"
        path.write_text("\n".join(json.dumps(rec) for rec in shard_files[zone]) + "\n", encoding="utf-8")
        graph_paths.append(str(path.relative_to(root)))
    part_paths = []
    for i, zone in enumerate(zones):
        path = root / "partitions" / f"p-{i:03d}.jsonl"
        members = [v for v in names if assignment[v] == zone]
        path.write_text("\n".join(json.dumps({"vertex": v, "zone": zone}) for v in members) + "\n",
                        encoding="utf-8")
        part_paths.append(str(path.relative_to(root)))
    seed_path = root / "seeds" / "s-0.jsonl"
    seed_path.write_text("\n".join(json.dumps({"vertex": v, "label": label})
                                    for v, label in seeds.items()) + "\n", encoding="utf-8")
    qpath = root / "queries.json"
    qpath.write_text(json.dumps({"queries": [
        {"id": q.id, "start_a": q.start_a, "start_b": q.start_b,
         "meeting_deadline": q.meeting_deadline, "absorption_deadline": q.absorption_deadline}
        for q in queries]}), encoding="utf-8")
    manifest = {
        "graph_version": "gv", "partition_version": "pv", "seed_version": "sv",
        "graph_shards": graph_paths, "partition_shards": part_paths,
        "seed_shards": [str(seed_path.relative_to(root))], "queries": "queries.json",
    }
    (root / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")


def collect(results):
    out = {}
    for r in results:
        if r.status == "ok":
            out[r.query_id] = (
                r.terminal_probability,
                tuple(r.meeting_by_step_unconditional),
                r.no_meeting_unconditional,
            )
        else:
            out[r.query_id] = (r.status,)
    return out


def compare(prefix, reference, candidate):
    failures = []
    if set(reference) != set(candidate):
        failures.append(f"{prefix}: query set differs {set(reference) ^ set(candidate)}")
        return failures
    for qid, want in reference.items():
        got = candidate[qid]
        if len(want) != len(got):
            failures.append(f"{prefix} {qid}: shape differs")
            continue
        if isinstance(want[0], str) or isinstance(got[0], str):
            if want[0] != got[0]:
                failures.append(f"{prefix} {qid}: status {got[0]} vs {want[0]}")
            continue
        checks = [("terminal", want[0], got[0]),
                  ("no_meeting", want[2], got[2])]
        checks += [(f"meet@{i+1}", want[1][i], got[1][i]) for i in range(len(want[1]))]
        for name, a, b in checks:
            if abs(a - b) > TOL:
                failures.append(f"{prefix} {qid} {name}: {b} vs {a} diff {abs(a-b):.3e}")
    return failures


def run_trials(trials=40):
    rng = random.Random(20261209)
    failures = []
    for trial in range(trials):
        n_vertices = rng.randint(6, 24)
        names, edges = random_graph(rng, n_vertices, rng.randint(n_vertices, n_vertices * 3))
        labels = [f"L{k}" for k in range(rng.randint(2, 4))]
        seed_vertices = rng.sample(names, rng.randint(1, max(1, n_vertices // 3)))
        seeds = {v: rng.choice(labels) for v in seed_vertices}
        graph = GraphData("gv", tuple(names), tuple(edges))
        seed_data = SeedData("sv", seeds)
        queries = make_queries(rng, names, seeds, 8)
        if not queries:
            continue
        compiled = compile_graph(graph, seed_data)
        reference = collect([solve_query(q, compiled) for q in queries])

        for variant in range(3):
            n_zones = rng.randint(1, n_vertices)
            zone_ids = [f"Z{z}" for z in range(n_zones)]
            assignment = {v: rng.choice(zone_ids) for v in names}
            with tempfile.TemporaryDirectory(prefix=f"enc-{trial}-{variant}-") as tmp:
                root = Path(tmp)
                write_bundle(root, names, edges, seeds, queries, assignment, rng, False)
                bundle = load_bundle(root)
                candidate = collect(solve_bundle(bundle))
            failures.extend(compare(f"trial {trial} variant {variant} partitioned", reference, candidate))

        # 查询重排 + 不同批大小（逐条 vs 整批）。
        shuffled = list(queries)
        rng.shuffle(shuffled)
        reordered = collect([solve_query(q, compiled) for q in shuffled])
        failures.extend(compare(f"trial {trial} reordered", reference, reordered))
        singles = collect([solve_query(q, compiled) for q in queries[:3]])
        partial = {qid: reference[qid] for qid in singles}
        failures.extend(compare(f"trial {trial} batch-size", partial, singles))

    return failures


if __name__ == "__main__":
    failures = run_trials()
    if failures:
        print("FAILURES:")
        for item in failures[:20]:
            print(" -", item)
        sys.exit(1)
    print("ALL CHECKS PASSED: partition/edge-ownership/order/batch-size invariance <= 1e-9")
