"""按来源正权重倍率重算稀疏随机游走转移权及其导数。

全程保持按顶点的稀疏邻接行, 不构造整图稠密矩阵。
"""
from math import fsum

def scaled_adjacency(graph, multipliers):
    """合并各来源倍率后的稀疏邻接行。"""
    size = len(graph.index.names)
    totals = [dict() for _ in range(size)]
    for source, rows in graph.source_adjacency.items():
        scale = multipliers[source]
        for vertex, row in enumerate(rows):
            target = totals[vertex]
            for other, weight in row:
                target[other] = target.get(other, 0.0) + scale * weight
    return tuple(tuple(sorted(row.items())) for row in totals)

def transition_from(adjacency):
    """稀疏邻接行按顶点出边权和归一化为转移行。"""
    transition = []
    for row in adjacency:
        total = fsum(weight for _, weight in row)
        if total == 0.0:
            transition.append(())
        else:
            transition.append(tuple((other, weight / total) for other, weight in row))
    return tuple(transition)

def scaled_transition(graph, multipliers):
    return transition_from(scaled_adjacency(graph, multipliers))

def transition_derivative(graph, multipliers, source):
    """∂P/∂m_source 的稀疏行, 仅在倍率点处求值。

    对 P(u, v) = W(u, v) / d(u):
      ∂P(u, v)/∂m_s = (W_s(u, v) - P(u, v) d_s(u)) / d(u)
    其中 W_s、d_s 为来源 s 的原始边权与加权度。
    """
    adjacency = scaled_adjacency(graph, multipliers)
    degrees = [fsum(weight for _, weight in row) for row in adjacency]
    transition = transition_from(adjacency)
    lookup = graph.source_adjacency[source]
    derivative = []
    for vertex, row in enumerate(adjacency):
        degree = degrees[vertex]
        if degree == 0.0:
            derivative.append(())
            continue
        source_weights = dict(lookup[vertex])
        source_degree = fsum(source_weights.values())
        entries = []
        for other, weight in row:
            probability = weight / degree
            entries.append((other, (source_weights.get(other, 0.0)
                                    - probability * source_degree) / degree))
        derivative.append(tuple(entries))
    return tuple(derivative)
