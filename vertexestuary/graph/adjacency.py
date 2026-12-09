"""构建合并平行边后的稀疏邻接行。"""
from collections import defaultdict
from math import fsum

def adjacency(index, edges):
    rows = [defaultdict(list) for _ in index.names]
    for edge in edges:
        left, right = index.id(edge.left), index.id(edge.right)
        rows[left][right].append(edge.weight)
        rows[right][left].append(edge.weight)
    return tuple(tuple((j, fsum(weights)) for j, weights in sorted(row.items())) for row in rows)

