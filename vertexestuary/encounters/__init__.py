"""两个行者在同一冻结图上相遇、并被不同类别种子吸收的批量查询库。

公开入口::

    from vertexestuary.encounters import solve_bundle, load_bundle, solve_query
"""

from __future__ import annotations

from .batch import bundle_from_request, load_bundle, solve_bundle, solve_queries
from .compile import CompiledGraph, compile_graph
from .kernels import Kernels
from .solver import solve_query
from .model import (
    Bundle,
    BundleIncomplete,
    EdgeRecord,
    EncounterQuery,
    EncounterResult,
    EncounterSpecError,
    GraphData,
    PartitionData,
    QueryLoadFailure,
    SeedData,
)
from .oracle import dense_reference

__all__ = [
    "solve_query", "solve_queries", "solve_bundle", "load_bundle", "bundle_from_request",
    "dense_reference", "compile_graph", "CompiledGraph", "Kernels",
    "Bundle", "BundleIncomplete", "EncounterSpecError", "EdgeRecord", "GraphData",
    "PartitionData", "SeedData", "EncounterQuery", "EncounterResult", "QueryLoadFailure",
]

__version__ = "1.0.0"
