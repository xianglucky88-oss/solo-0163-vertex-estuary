"""跨区批推理的完整扩散入口。

种子固定与可推断范围都按装配出的整图连通性决定：某个分片自身没有
种子、但经跨区边连到其他分片的种子时，其顶点不会弃权；整图层面都
到不了任何种子的连通分量仍按未判定发布。种子始终保留原始标签行。
"""
from ..labels.seeds import encode_seeds
from ..labels.evidence import seeded_components
from ..solve.initial import initialize
from ..solve.options import Options
from ..solve.reference import reference
from ..solve.residual import residual
from ..report.render import publish
from .assembly import assemble
from .iterate import batch_iterate


def batch_diffuse(partition, catalog, seeds, options=Options(), *, exact=False):
    if isinstance(partition, (list, tuple)):
        partition = assemble(partition)
    graph = partition.graph
    encoded = encode_seeds(graph, catalog, seeds)
    groups = seeded_components(graph, encoded)
    width = len(catalog.labels)
    rows, free = initialize(groups, encoded, width)
    if exact:
        rows = reference(graph.transition, rows, free, width, groups)
        steps, error = 0, residual(graph.transition, rows, free, width)
    else:
        rows, steps, error = batch_iterate(partition, rows, free, width, options)
    return publish(graph, catalog, rows, steps, error, options.tolerance)
