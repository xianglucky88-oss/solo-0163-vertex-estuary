"""分片批量同步更新，区内边表与跨区边共同决定顶点概率。

更新按分片逐批推进：每个分片只遍历自己的顶点，混合时区内邻居取自
保留的区内边表、跨区邻居取自装配出的跨区转移行。由于 math.fsum 对
输入顺序不敏感，邻域拆成两部分再求和与整图转移行上的单次混合逐位
一致，因此分片遍历顺序不影响结果。
"""
from math import fsum

from ..solve.residual import distance


def mix_split(local_row, cross_row, rows, width):
    return tuple(
        fsum([weight * rows[other][label] for other, weight in local_row]
             + [weight * rows[other][label] for other, weight in cross_row])
        for label in range(width))


def shard_sweep(partition, rows, free, width):
    latest = dict(rows)
    free_ids = set(free)
    delta = 0.0
    for members in partition.shard_vertices:
        for vertex in members:
            if vertex not in free_ids:
                continue
            latest[vertex] = mix_split(
                partition.local_transition[vertex],
                partition.cross_transition[vertex],
                rows,
                width,
            )
            delta = max(delta, distance(rows[vertex], latest[vertex]))
    return latest, delta
