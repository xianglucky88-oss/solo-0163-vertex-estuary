"""按组留出复核的独立参考实现。

与 work.grouped_holdout 的评估路径完全独立:
- 用倍率重建 Edge 后重新走 Graph.build 的合并、归一化、组件划分;
- 以高收敛预算的同步迭代 (Jacobi 不动点) 独立求解留出后的扩散,
  不使用 work.grouped_holdout 的任何边界方程或导数代码;
- 导数用中心差分逼近, 不共享任何导数实现。
迭代解在连通且带种子的分量上唯一, 收敛到机器精度后即为方程真解。
"""
from math import fsum
from ..graph.edge import Edge
from ..graph.model import Graph
from ..graph.scaled import scaled_transition
from ..labels.vectors import one_hot, uniform
from ..solve.stencil import mix
from ..report.grouped import NOT_ESTIMABLE

def _rebuild(graph, multipliers):
    names = graph.index.names
    edges = []
    for source, rows in graph.source_adjacency.items():
        scale = multipliers[source]
        seen = set()
        for left, row in enumerate(rows):
            for right, weight in row:
                if (right, left) in seen:
                    continue
                seen.add((left, right))
                edges.append(Edge(names[left], names[right], scale * weight, source))
    return Graph.build(names, edges)

def _iterative_probabilities(graph, remaining, component, width, max_steps=200000):
    """对单个带种子分量跑同步迭代至机器精度, 返回 {顶点: 概率行}。"""
    transition = graph.transition
    rows = {v: one_hot(width, remaining[v])
            for v in component if v in remaining}
    free = tuple(v for v in component if v not in remaining)
    rows.update({v: uniform(width) for v in free})
    for _ in range(max_steps):
        latest = dict(rows)
        delta = 0.0
        for vertex in free:
            latest[vertex] = mix(transition, rows, vertex, width)
            delta = max(delta,
                        max(abs(a - b) for a, b in zip(latest[vertex], rows[vertex])))
        rows = latest
        if delta < 1e-14:
            break
    return rows

def _holdout_probabilities(graph, catalog, encoded, members, width):
    """返回 {顶点: 迭代概率行}; 失去全部种子的分量顶点返回 None。"""
    held = set(members)
    remaining = {v: label for v, label in encoded.items() if v not in held}
    component_of = {vertex: component
                    for component in graph.components for vertex in component}
    output = {}
    for vertex in members:
        component = component_of[vertex]
        if not any(v in remaining for v in component):
            output[vertex] = None
            continue
        rows = _iterative_probabilities(graph, remaining, component, width)
        output[vertex] = rows[vertex]
    return output

def reference_grouped_holdout(graph, catalog, seeds, groups, target_labels,
                              multipliers=None, delta=1e-6):
    base_values = dict.fromkeys(graph.sources, 1.0)
    if multipliers:
        for source, value in multipliers.items():
            if source not in base_values:
                raise ValueError(f'unknown edge source: {source}')
            base_values[source] = float(value)
    encoded = {graph.index.id(name): catalog.encode(label)
               for name, label in seeds.items()}
    prepared = [tuple(graph.index.id(name) for name in group) for group in groups]
    target_columns = tuple(catalog.encode(label) for label in target_labels)
    width = len(catalog.labels)

    def collect(active_graph):
        sse = {label: [] for label in target_labels}
        for members in prepared:
            probabilities = _holdout_probabilities(
                active_graph, catalog, encoded, members, width)
            for vertex in members:
                row = probabilities[vertex]
                if row is None:
                    continue
                true_label = encoded[vertex]
                for label, column in zip(target_labels, target_columns):
                    target = 1.0 if true_label == column else 0.0
                    sse[label].append((row[column] - target) ** 2)
        return sse

    base_graph = _rebuild(graph, base_values)
    base_sse = collect(base_graph)
    total = len(base_sse[target_labels[0]])
    if total == 0:
        return {
            'evaluable': 0,
            'mean_squared_error': NOT_ESTIMABLE,
            'derivatives': NOT_ESTIMABLE,
        }
    base_mse = {label: fsum(terms) / total for label, terms in base_sse.items()}
    derivatives = {}
    for source in graph.sources:
        bumped = dict(base_values)
        bumped[source] = base_values[source] + delta
        up_sse = collect(_rebuild(graph, bumped))
        bumped[source] = base_values[source] - delta
        down_sse = collect(_rebuild(graph, bumped))
        derivatives[source] = {
            label: (fsum(up_sse[label]) / total - fsum(down_sse[label]) / total)
                   / (2.0 * delta)
            for label in target_labels}
    return {
        'evaluable': total,
        'mean_squared_error': base_mse,
        'derivatives': derivatives,
    }
