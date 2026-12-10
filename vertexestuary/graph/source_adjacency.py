"""按来源记录平行边，再合并为稀疏邻接权。"""
from collections import defaultdict
from math import fsum

def source_records(index, edges):
    """返回 (按来源的稀疏边权, 来源顺序)。

    按来源: records[source][u] 为 (v, 合并后权) 的元组, 同一对顶点上不同
    来源的边分别保留, 不做跨来源合并。
    """
    buckets = defaultdict(lambda: [defaultdict(list) for _ in index.names])
    order = []
    for edge in edges:
        source = edge.source
        if source not in buckets:
            order.append(source)
            buckets[source] = [defaultdict(list) for _ in index.names]
        left, right = index.id(edge.left), index.id(edge.right)
        buckets[source][left][right].append(edge.weight)
        buckets[source][right][left].append(edge.weight)
    records = {}
    for source in order:
        raw = buckets[source]
        records[source] = tuple(
            tuple((other, fsum(weights)) for other, weights in sorted(row.items()))
            for row in raw)
    return records, tuple(order)

def merged_adjacency(records, size):
    """把各来源的边合并为整体稀疏邻接行。"""
    rows = [defaultdict(float) for _ in range(size)]
    for sparse in records.values():
        for vertex, row in enumerate(sparse):
            for other, weight in row:
                rows[vertex][other] += weight
    return tuple(tuple(sorted(row.items())) for row in rows)
