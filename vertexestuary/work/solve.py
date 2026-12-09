"""从图和用户种子执行完整扩散。"""
from ..labels.seeds import encode_seeds
from ..labels.evidence import seeded_components
from ..solve.initial import initialize
from ..solve.options import Options
from ..solve.iterate import iterate
from ..solve.reference import reference
from ..solve.residual import residual
from ..report.render import publish

def diffuse(graph, catalog, seeds, options=Options(), *, exact=False):
    encoded = encode_seeds(graph, catalog, seeds)
    groups = seeded_components(graph, encoded)
    width = len(catalog.labels)
    rows, free = initialize(groups, encoded, width)
    if exact:
        rows = reference(graph.transition, rows, free, width, groups)
        steps, error = 0, residual(graph.transition, rows, free, width)
    else:
        rows, steps, error = iterate(graph.transition, rows, free, width, options)
    return publish(graph, catalog, rows, steps, error, options.tolerance)

