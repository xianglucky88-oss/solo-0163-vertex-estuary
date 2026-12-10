"""通过稳定顶点名发布求解结果。"""
from types import MappingProxyType
from .result import Result


def publish(graph, catalog, rows, steps, residual, tolerance, converged):
    table = {name: rows[i] for i, name in enumerate(graph.index.names) if i in rows}
    missing = tuple(name for name in graph.index.names if name not in table)
    return Result(catalog.labels, MappingProxyType(table), missing, steps, residual,
                  bool(converged) and residual <= tolerance)
