"""分区带权图上的区路线批量查询库。

公开入口::

    from vertexestuary.routes import load_bundle, solve_bundle, solve_query
    bundle = load_bundle("/path/to/bundle")
    results = solve_bundle(bundle)

命令行::

    python3 -B -m vertexestuary.routes --bundle /path/to/bundle --output results.json

语义与数值保证见 ``ROUTE_QUERIES.md``；核心算法为稀疏 ``(顶点, 路线相位)``
动态规划（:mod:`vertexestuary.routes.engine`），并配有独立稠密参考
（:mod:`vertexestuary.routes.oracle`）供自检。
"""
from __future__ import annotations

from .bundle_io import bundle_from_request, load_bundle
from .engine import CompiledGraph, CompiledPartition, solve_bundle, solve_queries, solve_query
from .model import (
    Bundle,
    BundleIncomplete,
    EdgeRecord,
    GraphData,
    PartitionData,
    QueryLoadFailure,
    QueryResult,
    RouteQuery,
    RouteSpecError,
)
from .oracle import dense_reference

__all__ = [
    "load_bundle",
    "bundle_from_request",
    "solve_bundle",
    "solve_queries",
    "solve_query",
    "dense_reference",
    "CompiledGraph",
    "CompiledPartition",
    "Bundle",
    "BundleIncomplete",
    "RouteSpecError",
    "EdgeRecord",
    "GraphData",
    "PartitionData",
    "RouteQuery",
    "QueryResult",
    "QueryLoadFailure",
]

__version__ = "1.0.0"
