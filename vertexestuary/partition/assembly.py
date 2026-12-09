"""将各分片的区内边表与跨区边装配成整图快照。

装配过程只重组分片已经持有的边，不改变任何权重：
- 区内边按所属分片收集；跨区边按无序顶点对去重，多处分片登记同一
  跨区边时要求各份视图一致，平行边按整图规则用 fsum 合并；
- 用合并后的整图邻接行做随机游走归一化，保证区内与跨区边共用同一
  套转移权，分片内归一化不会改变语义；
- 每个顶点的归一化邻域再拆回区内邻居与跨区邻居，供分片批量迭代。

因此对同一张图改变分区、输入顺序或跨区边的归属，装配出的整图与
按顶点身份取回的转移权完全一致。
"""
from dataclasses import dataclass
from math import fsum

from ..graph.edge import Edge
from ..graph.model import Graph


def _edge_key(edge):
    return tuple(sorted((edge.left, edge.right)))


@dataclass(frozen=True)
class PartitionedGraph:
    graph: Graph
    shard_names: tuple[str, ...]
    shard_vertices: tuple[tuple[int, ...], ...]
    local_transition: tuple
    cross_transition: tuple


def assemble(shards):
    shards = tuple(shards)
    if not shards:
        raise ValueError('at least one shard is required')
    names = [shard.name for shard in shards]
    if len(set(names)) != len(names):
        raise ValueError('duplicate shard name')

    ordered_names = []
    owner = {}
    for shard in shards:
        for vertex in shard.vertices:
            if vertex in owner:
                raise ValueError(f'vertex {vertex!r} appears in multiple shards')
            owner[vertex] = shard.name
            ordered_names.append(vertex)

    internal_edges = []
    # 无序顶点对 -> 各登记分片看到的权重列表，用于对账与平行边合并。
    boundary_views = {}
    for shard in shards:
        internal_edges.extend(shard.internal)
        for edge in shard.boundary:
            boundary_views.setdefault(_edge_key(edge), []).append((shard.name, edge.weight))

    boundary_edges = []
    for (left, right), views in sorted(boundary_views.items()):
        if owner[left] == owner[right]:
            raise ValueError(f'edge ({left}, {right}) is internal but declared as boundary')
        # 各分片登记的是同一条跨区边的视图：权重多重集必须一致，
        # 然后只取一份合并平行边，避免双端登记把边重复计入。
        declared = {}
        for shard_name, weight in views:
            declared.setdefault(shard_name, []).append(weight)
        reference_weights = next(iter(declared.values()))
        for shard_name, weights in declared.items():
            if sorted(weights) != sorted(reference_weights):
                raise ValueError(
                    f'shards disagree on boundary edge ({left}, {right})')
        boundary_edges.append(Edge(left, right, fsum(reference_weights)))

    graph = Graph.build(ordered_names, internal_edges + boundary_edges)
    positions = graph.index.positions

    shard_vertices = tuple(tuple(positions[name] for name in shard.vertices) for shard in shards)
    local_rows = [() for _ in ordered_names]
    cross_rows = [() for _ in ordered_names]
    for vertex, row in enumerate(graph.transition):
        local, cross = [], []
        vertex_owner = owner[graph.index.names[vertex]]
        for other, weight in row:
            target = local if owner[graph.index.names[other]] == vertex_owner else cross
            target.append((other, weight))
        local_rows[vertex] = tuple(local)
        cross_rows[vertex] = tuple(cross)

    return PartitionedGraph(
        graph,
        tuple(names),
        shard_vertices,
        tuple(local_rows),
        tuple(cross_rows),
    )
