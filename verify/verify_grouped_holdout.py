"""grouped_holdout 的离线复核脚本。

检查:
1. 重新划批后各组可评估顶点数一致, 误差与来源导数按位/1e-8 不变;
2. 解析路径与完全独立的参考实现 (重建图 + exact 求解 + 中心差分)
   的 MSE 与导数绝对误差不超过 1e-8;
3. 整批无可评估顶点时报告 not_estimable;
4. 稀疏实现不构造整图稠密矩阵 (局部矩阵尺寸不超过最大组件);
5. 非单位倍率点的导数同样与参考一致。
"""
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vertexestuary.graph.edge import Edge
from vertexestuary.graph.model import Graph
from vertexestuary.labels.catalog import Catalog
from vertexestuary.sample import sourced_example
from vertexestuary.work.grouped_holdout import grouped_holdout
from vertexestuary.work.grouped_reference import reference_grouped_holdout

TOL = 1e-8
SOURCES = ('survey', 'satellite', 'drone')


def build_random_graph(rng):
    count = rng.randint(14, 22)
    names = tuple(f'v{i:02d}' for i in range(count))
    edges = []
    # 保证连通的骨架
    for i in range(1, count):
        j = rng.randrange(i)
        edges.append(Edge(names[i], names[j], rng.uniform(0.5, 4.0),
                          rng.choice(SOURCES)))
    # 额外的随机边, 含同一对顶点的多来源平行边
    for _ in range(count):
        i, j = rng.sample(range(count), 2)
        edges.append(Edge(names[i], names[j], rng.uniform(0.5, 4.0),
                          rng.choice(SOURCES)))
        if rng.random() < 0.5:
            edges.append(Edge(names[i], names[j], rng.uniform(0.5, 4.0),
                              rng.choice(SOURCES)))
    graph = Graph.build(names, edges)
    labels = ('alpine', 'coastal', 'urban')
    catalog = Catalog(labels)
    seed_count = rng.randint(max(3, count // 3), max(4, count // 2))
    seed_names = rng.sample(names, seed_count)
    seeds = {name: rng.choice(labels) for name in seed_names}
    shuffled = list(seed_names)
    rng.shuffle(shuffled)
    cut = len(shuffled) // 2
    groups = (tuple(shuffled[:cut]), tuple(shuffled[cut:]))
    targets = (rng.choice(labels),)
    return graph, catalog, seeds, groups, targets


def flatten_derivatives(result):
    if isinstance(result.batch_derivatives, str):
        return None
    return {source: dict(columns) for source, columns in result.batch_derivatives.items()}


def check_rebatching(graph, catalog, seeds, groups, targets, multipliers):
    full = grouped_holdout(graph, catalog, seeds, groups, targets,
                           multipliers=multipliers)
    one = grouped_holdout(graph, catalog, seeds, groups, targets,
                          multipliers=multipliers, batch_size=1)
    two = grouped_holdout(graph, catalog, seeds, groups, targets,
                          multipliers=multipliers, batch_size=2)
    for tag, other in (('batch_size=1', one), ('batch_size=2', two)):
        for ga, gb in zip(full.groups, other.groups):
            assert ga.evaluable == gb.evaluable, 'rebatching changed evaluable count'
            assert ga.abstained == gb.abstained, 'rebatching changed abstentions'
            for label in targets:
                a, b = ga.mean_squared_error[label], gb.mean_squared_error[label]
                if isinstance(a, str):
                    assert a == b == 'not_estimable'
                else:
                    # 分子由固定的组内 fsum 产生且追加顺序一致, 应按位相等。
                    assert a == b, f'rebatching MSE drift {tag}: {a} vs {b}'
        assert full.batch_evaluable == other.batch_evaluable
        if isinstance(full.batch_mean_squared_error, str):
            assert full.batch_mean_squared_error == other.batch_mean_squared_error
            assert full.batch_derivatives == other.batch_derivatives
        else:
            for label in targets:
                assert (full.batch_mean_squared_error[label]
                        == other.batch_mean_squared_error[label]), \
                    f'rebatching batch MSE drift {tag}'
            fa, fb = flatten_derivatives(full), flatten_derivatives(other)
            for source in fa:
                for label in targets:
                    assert fa[source][label] == fb[source][label], \
                        f'rebatching derivative drift {tag}'
    return full


def check_reference(graph, catalog, seeds, groups, targets, multipliers, delta):
    result = grouped_holdout(graph, catalog, seeds, groups, targets,
                             multipliers=multipliers)
    ref = reference_grouped_holdout(graph, catalog, seeds, groups, targets,
                                    multipliers=multipliers, delta=delta)
    assert result.batch_evaluable == ref['evaluable']
    if ref['evaluable'] == 0:
        assert result.batch_mean_squared_error == 'not_estimable'
        assert result.batch_derivatives == 'not_estimable'
        return 0.0, 0.0
    mse_gap = 0.0
    for label in targets:
        mse_gap = max(mse_gap,
                      abs(result.batch_mean_squared_error[label]
                          - ref['mean_squared_error'][label]))
    assert mse_gap <= TOL, f'MSE mismatch: {mse_gap}'
    deriv_gap = 0.0
    for source in graph.sources:
        for label in targets:
            got = result.batch_derivatives[source][label]
            want = ref['derivatives'][source][label]
            deriv_gap = max(deriv_gap, abs(got - want))
    assert deriv_gap <= TOL, f'derivative mismatch: {deriv_gap}'
    return mse_gap, deriv_gap


def check_no_dense_graph_matrix():
    # 局部稠密矩阵尺寸只允许达到组件自由顶点数, 绝不达到整图顶点数。
    import vertexestuary.solve.boundary as boundary
    import vertexestuary.solve.local_system as local

    original_factorize = local.factorize
    max_seen = {'value': 0}

    def spy_factorize(table, rhs_width):
        max_seen['value'] = max(max_seen['value'], len(table))
        return original_factorize(table, rhs_width)

    local.factorize = spy_factorize
    boundary.factorize = spy_factorize
    try:
        rng = random.Random(991)
        graph, catalog, seeds, groups, targets = build_random_graph(rng)
        grouped_holdout(graph, catalog, seeds, groups, targets)
        largest_component = max(len(c) for c in graph.components)
        assert max_seen['value'] <= largest_component
        assert max_seen['value'] < len(graph.index.names) or largest_component < len(graph.index.names)
    finally:
        local.factorize = original_factorize
        boundary.factorize = original_factorize


def check_shared_lu_against_fresh():
    # 同一系数表共享 PA=LU 分解解额外右端, 须与独立消元逐位一致,
    # 覆盖大量强制换轴的病态系统。
    import copy
    from vertexestuary.solve.local_system import (
        factorize, back_substitute, solve_additional_rhs)

    rng = random.Random(123)
    worst = 0.0
    for _ in range(500):
        n = rng.randint(2, 15)
        w = rng.randint(1, 4)
        base = [[0.0] * (n + w) for _ in range(n)]
        for i in range(n):
            base[i][i] = rng.choice((0.001, 0.01, 1.0, 5.0))
            for j in range(n):
                if i != j:
                    base[i][j] = rng.uniform(-2, 2)
            for k in range(w):
                base[i][n + k] = rng.uniform(-3, 3)
        extra = [[rng.uniform(-3, 3) for _ in range(w)] for _ in range(n)]
        shared_table = copy.deepcopy(base)
        swaps = factorize(shared_table, w)
        shared = solve_additional_rhs(shared_table, swaps, copy.deepcopy(extra))
        fresh = [row[:n] + extra[i][:] for i, row in enumerate(base)]
        factorize(fresh, w)
        fresh_values = back_substitute(fresh, w)
        gap = max(max(abs(shared[i][k] - fresh_values[i][k])
                      for k in range(w)) for i in range(n))
        worst = max(worst, gap)
    assert worst == 0.0, f'shared LU diverged from fresh factorization: {worst}'


def check_unestimable():
    graph = Graph.build(('a', 'b', 'c'), (Edge('a', 'b'),))
    catalog = Catalog(('x', 'y'))
    seeds = {'a': 'x', 'c': 'y'}
    result = grouped_holdout(graph, catalog, seeds, (('a',), ('c',)), ('x',))
    assert result.batch_evaluable == 0
    assert result.batch_mean_squared_error == 'not_estimable'
    assert result.batch_derivatives == 'not_estimable'
    for group in result.groups:
        assert group.evaluable == 0
        assert group.mean_squared_error['x'] == 'not_estimable'
    ref = reference_grouped_holdout(graph, catalog, seeds,
                                    (('a',), ('c',)), ('x',))
    assert ref['evaluable'] == 0 and ref['mean_squared_error'] == 'not_estimable'


def check_same_pair_sources_separate():
    # 同一对顶点由三个来源连接, 各来源导数须分别报告且彼此不同。
    graph = Graph.build(('a', 'b', 'c', 'd'), (
        Edge('a', 'b', 1.0, 's1'), Edge('a', 'b', 2.0, 's2'),
        Edge('a', 'b', 4.0, 's3'), Edge('b', 'c', 1.0, 's1'),
        Edge('c', 'd', 1.0, 's2'),
    ))
    catalog = Catalog(('x', 'y'))
    seeds = {'a': 'x', 'c': 'x', 'd': 'y'}
    result = grouped_holdout(graph, catalog, seeds, (('c',),), ('x', 'y'))
    assert result.batch_evaluable == 1
    gradients = {source: result.batch_derivatives[source]['y']
                 for source in ('s1', 's2', 's3')}
    assert set(gradients) == {'s1', 's2', 's3'}
    # s3 只改变 a-b 边权, s1/s2 还触及其他边, 梯度应互不相同。
    values = list(gradients.values())
    assert any(abs(values[i] - values[j]) > 1e-6
               for i in range(3) for j in range(i + 1, 3)), gradients
    ref = reference_grouped_holdout(graph, catalog, seeds, (('c',),), ('x', 'y'))
    for source in gradients:
        for label in ('x', 'y'):
            assert abs(result.batch_derivatives[source][label]
                       - ref['derivatives'][source][label]) <= TOL


def check_input_validation():
    graph, catalog, seeds, _ = sourced_example()

    def expect_error(**kwargs):
        try:
            grouped_holdout(graph, catalog, seeds, kwargs.pop('groups'),
                            kwargs.pop('targets'), **kwargs)
        except ValueError:
            return
        raise AssertionError('ValueError expected')

    expect_error(groups=(('missing',),), targets=catalog.labels)
    expect_error(groups=(('west',), ('west',)), targets=catalog.labels)
    expect_error(groups=(), targets=catalog.labels)
    expect_error(groups=(('west',),), targets=catalog.labels,
                 multipliers={'unknown': 2.0})
    expect_error(groups=(('west',),), targets=catalog.labels,
                 multipliers={'survey': 0.0})
    expect_error(groups=(('west',),), targets=catalog.labels,
                 multipliers={'survey': float('nan')})


def check_multi_target_consistency():
    # 每个目标类别独立, 池化 MSE 等于逐组 SSE 之和除以总评估数。
    rng = random.Random(4242)
    graph, catalog, seeds, groups, _ = build_random_graph(rng)
    targets = catalog.labels
    result = grouped_holdout(graph, catalog, seeds, groups, targets)
    ref = reference_grouped_holdout(graph, catalog, seeds, groups, targets)
    assert result.batch_evaluable == ref['evaluable']
    for label in targets:
        assert abs(result.batch_mean_squared_error[label]
                   - ref['mean_squared_error'][label]) <= TOL
        for source in graph.sources:
            assert abs(result.batch_derivatives[source][label]
                       - ref['derivatives'][source][label]) <= TOL


def check_parallel_default_source():
    # 未标注来源的边归入 default, 平行边先合并再归一化, 与既有图语义一致。
    graph = Graph.build(('a', 'b', 'c'), (Edge('a', 'b'), Edge('a', 'b'),
                                          Edge('b', 'c')))
    assert graph.sources == ('default',)
    catalog = Catalog(('x', 'y'))
    seeds = {'a': 'x', 'b': 'y', 'c': 'y'}
    result = grouped_holdout(graph, catalog, seeds, (('b',),), ('x',))
    assert result.sources == ('default',)
    ref = reference_grouped_holdout(graph, catalog, seeds, (('b',),), ('x',))
    assert abs(result.batch_mean_squared_error['x']
               - ref['mean_squared_error']['x']) <= TOL
    assert abs(result.batch_derivatives['default']['x']
               - ref['derivatives']['default']['x']) <= TOL


def main():
    rng = random.Random(20261209)
    worst_mse, worst_deriv = 0.0, 0.0
    trials = 60
    for trial in range(trials):
        graph, catalog, seeds, groups, targets = build_random_graph(rng)
        multipliers = None
        if trial % 3 == 1:
            multipliers = {source: rng.uniform(0.3, 3.0) for source in graph.sources}
        check_rebatching(graph, catalog, seeds, groups, targets, multipliers)
        delta = 1e-6
        mse_gap, deriv_gap = check_reference(
            graph, catalog, seeds, groups, targets, multipliers, delta)
        worst_mse = max(worst_mse, mse_gap)
        worst_deriv = max(worst_deriv, deriv_gap)
    check_no_dense_graph_matrix()
    check_shared_lu_against_fresh()
    check_unestimable()
    check_same_pair_sources_separate()
    check_input_validation()
    check_multi_target_consistency()
    check_parallel_default_source()
    print(f'trials: {trials}')
    print(f'worst MSE gap vs independent reference: {worst_mse:.3e}')
    print(f'worst derivative gap vs finite differences: {worst_deriv:.3e}')
    print('rebatching invariance: exact (per-group fsum accumulation)')
    print('all assertions passed')


if __name__ == '__main__':
    sys.exit(main())
