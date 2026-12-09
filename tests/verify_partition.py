"""跨区批推理的独立验证脚本（不依赖第三方库）。

覆盖：
1. 随机带权图上，不同分区切法 / 输入顺序 / 跨区边归属下，按顶点身份
   与整图迭代扩散逐顶点比较，绝对误差必须 <= 1e-8；
2. 整图无种子连通分量仍弃权，种子保留原始 one-hot 标签；
3. 有限步数耗尽保留当前预测且报告未收敛，只有整图残差达标才收敛；
4. 分片对账拒绝视图冲突、重复归属与越界边。
"""
import random
import sys

sys.path.insert(0, '/workspace')

from vertexestuary import Edge, Graph, Catalog, Options, diffuse, Shard, assemble, batch_diffuse
from vertexestuary.report.compare import max_difference


def random_graph(rng, n_vertices, n_edges, n_labels):
    names = tuple(f'v{i:03d}' for i in range(n_vertices))
    edges = []
    seen = set()
    while len(edges) < n_edges:
        a, b = rng.sample(range(n_vertices), 2)
        key = (min(a, b), max(a, b))
        if key in seen:
            # 平行边：允许再挂一条不同权重。
            if rng.random() < 0.3:
                edges.append(Edge(names[a], names[b], rng.uniform(0.1, 5.0)))
            continue
        seen.add(key)
        edges.append(Edge(names[a], names[b], rng.uniform(0.1, 5.0)))
    labels = tuple(f'L{k}' for k in range(n_labels))
    seeds = {}
    for name in rng.sample(list(names), rng.randint(1, max(1, n_vertices // 3))):
        seeds[name] = rng.choice(labels)
    return names, edges, Catalog(labels), seeds


def cut_shards(names, edges, rng):
    """随机分区，并把每条边归入区内或跨区（含双端登记变体）。"""
    n_shards = rng.randint(2, max(2, len(names)))
    assignment = {name: rng.randrange(n_shards) for name in names}
    groups = {}
    for name in names:
        groups.setdefault(assignment[name], []).append(name)
    shards = []
    for sid in sorted(groups):
        members = set(groups[sid])
        internal, boundary = [], []
        for edge in edges:
            if edge.left in members and edge.right in members:
                internal.append(edge)
            elif edge.left in members or edge.right in members:
                boundary.append(edge)
        ordered_vertices = list(groups[sid])
        if rng.random() < 0.5:
            ordered_vertices.reverse()
        shards.append(Shard(f's{sid}', tuple(ordered_vertices),
                            tuple(internal), tuple(boundary)))
    rng.shuffle(shards)
    return shards


def main():
    rng = random.Random(20261209)
    failures = []
    tolerance = 1e-8

    # ---- 1. 随机图上的不变性 ------------------------------------------------
    for trial in range(120):
        n_vertices = rng.randint(4, 18)
        names, edges, catalog, seeds = random_graph(
            rng, n_vertices, rng.randint(3, n_vertices * 2), rng.randint(2, 4))
        graph = Graph.build(names, edges)
        whole = diffuse(graph, catalog, seeds)

        shard_variants = [cut_shards(names, edges, rng) for _ in range(3)]
        for variant_id, shards in enumerate(shard_variants):
            partition = assemble(shards)
            result = batch_diffuse(partition, catalog, seeds)
            # 覆盖的顶点空间与弃权集合必须与整图一致。
            if set(result.probabilities) != set(whole.probabilities):
                failures.append(f'trial {trial} variant {variant_id}: coverage mismatch')
                continue
            if set(result.unresolved) != set(whole.unresolved):
                failures.append(f'trial {trial} variant {variant_id}: unresolved mismatch')
            error = max_difference(whole, result)
            if error > tolerance:
                failures.append(f'trial {trial} variant {variant_id}: error {error}')
            if result.converged != whole.converged or result.steps != whole.steps:
                failures.append(
                    f'trial {trial} variant {variant_id}: convergence/steps mismatch')
            # 种子标签必须原样保留。
            for name, label in seeds.items():
                row = result.probabilities.get(name)
                if row is None:
                    failures.append(f'trial {trial}: seed {name} unresolved')
                    continue
                selected = catalog.encode(label)
                expected = tuple(float(i == selected) for i in range(len(row)))
                if row != expected:
                    failures.append(f'trial {trial}: seed {name} label changed')

    # ---- 2. 显式构造：无种子分片经跨区边获得标签，孤立分量弃权 -----------
    names = ('a', 'b', 'c', 'd', 'x', 'y')
    edges = (Edge('a', 'b', 2.0), Edge('b', 'c'), Edge('c', 'd', 4.0), Edge('x', 'y'))
    graph = Graph.build(names, edges)
    catalog = Catalog(('red', 'blue'))
    seeds = {'a': 'red', 'd': 'blue'}
    whole = diffuse(graph, catalog, seeds)
    shards = (
        Shard('left', ('a', 'b'), internal=(Edge('a', 'b', 2.0),),
              boundary=(Edge('b', 'c'),)),
        Shard('middle', ('c',), boundary=(Edge('b', 'c'), Edge('c', 'd', 4.0))),
        Shard('right', ('d',)),
        Shard('lonely', ('x', 'y'), internal=(Edge('x', 'y'),)),
    )
    result = batch_diffuse(assemble(shards), catalog, seeds)
    if max_difference(whole, result) > tolerance:
        failures.append('explicit graph: probabilities differ from whole graph')
    if set(result.unresolved) != {'x', 'y'}:
        failures.append(f'explicit graph: unresolved should be x,y got {result.unresolved}')
    if 'b' not in result.probabilities or 'c' not in result.probabilities:
        failures.append('explicit graph: seedless shard vertices wrongly abstained')

    # ---- 3. 预算耗尽：保留预测，未达整图残差不得标收敛 --------------------
    bounded = batch_diffuse(assemble(shards), catalog, seeds, Options(max_steps=2))
    if bounded.steps != 2 or bounded.converged:
        failures.append('budget exhausted run misreported')
    whole_bounded = diffuse(graph, catalog, seeds, Options(max_steps=2))
    if max_difference(whole_bounded, bounded) > tolerance:
        failures.append('budget run differs from whole graph budget run')
    # 耗尽时仍发布当前预测（不是弃权）。
    if not set(('b', 'c')).issubset(bounded.probabilities):
        failures.append('budget run dropped in-progress predictions')
    # 零残差情形（全种子组件）可立即收敛。
    all_seeded = batch_diffuse(
        assemble((Shard('one', ('a',)), Shard('two', ('b',)),
                  Shard('three', ('x', 'y'), internal=(Edge('x', 'y'),)))),
        catalog, {'a': 'red', 'b': 'blue', 'x': 'red', 'y': 'blue'})
    if not (all_seeded.converged and all_seeded.steps == 0 and all_seeded.residual == 0.0):
        failures.append('fully seeded graph should converge at step 0')

    # ---- 4. 精确路径与整图稠密参考一致 -------------------------------------
    exact_batch = batch_diffuse(assemble(shards), catalog, seeds, exact=True)
    exact_whole = diffuse(graph, catalog, seeds, exact=True)
    if max_difference(exact_whole, exact_batch) > tolerance:
        failures.append('exact batch path differs from exact whole graph')

    # ---- 5. 分片对账校验 -----------------------------------------------------
    def expect_error(label, builder):
        try:
            builder()
        except ValueError:
            return
        failures.append(f'{label}: expected ValueError')

    expect_error('conflicting boundary views', lambda: assemble((
        Shard('p', ('a', 'b'), internal=(Edge('a', 'b', 2.0),),
              boundary=(Edge('b', 'c', 1.0),)),
        Shard('q', ('c',), boundary=(Edge('b', 'c', 2.0),)),
        Shard('r', ('d',)),
        Shard('s', ('x', 'y'), internal=(Edge('x', 'y'),)),
    )))
    expect_error('duplicate vertex ownership', lambda: assemble((
        Shard('p', ('a', 'b'), internal=(Edge('a', 'b', 2.0),)),
        Shard('q', ('b', 'c'), boundary=(Edge('b', 'a', 2.0),)),
        Shard('r', ('d',)),
        Shard('s', ('x', 'y'), internal=(Edge('x', 'y'),)),
    )))
    expect_error('internal edge leaves shard', lambda: assemble((
        Shard('p', ('a',), internal=(Edge('a', 'b', 2.0),)),
        Shard('q', ('b', 'c')),
        Shard('r', ('d',)),
        Shard('s', ('x', 'y'), internal=(Edge('x', 'y'),)),
    )))
    expect_error('boundary edge internal to shard', lambda: assemble((
        Shard('p', ('a', 'b'), internal=(Edge('a', 'b', 2.0),),
              boundary=(Edge('a', 'b', 2.0),)),
        Shard('q', ('c',)),
        Shard('r', ('d',)),
        Shard('s', ('x', 'y'), internal=(Edge('x', 'y'),)),
    )))
    expect_error('unknown seed vertex', lambda: batch_diffuse(
        assemble(shards), catalog, {'ghost': 'red'}))

    if failures:
        print('FAILURES:')
        for item in failures:
            print(' -', item)
        sys.exit(1)
    print(f'ALL CHECKS PASSED: 120 random trials x 3 partition variants, '
          f'max allowed error {tolerance:g}')


if __name__ == '__main__':
    main()
