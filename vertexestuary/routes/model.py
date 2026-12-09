"""路线查询的数据契约。

一次路线查询在带权无向图上进行：

* 图由若干按声明版本分片的边记录组成（平行边合并、权值求和）；
* 分区是图顶点到区（地区）的完整映射，同样按声明版本分片；
* 查询给出起点区、起点区各顶点的非负出发权重、步数期限 T 和
  地区序列 ``seq``（``seq[0] == seq[-1] == 起点区``，中途不含起点区，
  相邻地区不同）。

本模块只定义不可变数据结构与结果序列化，不含算法。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from math import isfinite
from typing import Any, Hashable, Mapping, Sequence

VertexKey = Hashable
ZoneKey = Hashable


class RouteSpecError(ValueError):
    """查询或分片数据不符合路线查询契约。"""


class BundleIncomplete(RouteSpecError):
    """声明的图/分区分片未齐备，不能交付完整结果。"""

    def __init__(self, missing: Sequence[str], declared: Mapping[str, Any] | None = None):
        self.missing = tuple(missing)
        self.declared = dict(declared or {})
        detail = ", ".join(self.missing) or "<unknown>"
        super().__init__(f"declared shards are incomplete: {detail}")


def _finite_nonneg(value: Any, what: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise RouteSpecError(f"{what} must be a finite non-negative number")
    out = float(value)
    if not isfinite(out) or out < 0.0:
        raise RouteSpecError(f"{what} must be finite and non-negative, got {value!r}")
    return out


@dataclass(frozen=True)
class EdgeRecord:
    """一条带权边记录（端点为稳定顶点标识，权为正）。"""

    left: VertexKey
    right: VertexKey
    weight: float = 1.0

    def __post_init__(self) -> None:
        if self.left is None or self.right is None:
            raise RouteSpecError("edge endpoints must not be null")
        if isinstance(self.weight, bool) or not isinstance(self.weight, (int, float)):
            raise RouteSpecError("edge weight must be a positive number")
        w = float(self.weight)
        if not isfinite(w) or w <= 0.0:
            raise RouteSpecError(f"edge weight must be positive and finite, got {self.weight!r}")
        object.__setattr__(self, "weight", w)


@dataclass(frozen=True)
class GraphData:
    """一个声明版本的完整图快照（顶点名表 + 原始边记录）。"""

    version: str
    vertices: tuple[VertexKey, ...]
    edges: tuple[EdgeRecord, ...]
    source_files: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if len(set(self.vertices)) != len(self.vertices):
            raise RouteSpecError(f"graph {self.version!r}: duplicate vertex names")


@dataclass(frozen=True)
class PartitionData:
    """一个声明版本的完整顶点分区。

    ``vertex_zone`` 覆盖图的全部顶点；``zones`` 为区标识的稳定顺序。
    """

    version: str
    vertex_zone: Mapping[VertexKey, ZoneKey]
    zones: tuple[ZoneKey, ...] = ()
    source_files: tuple[str, ...] = ()

    def zone_members(self) -> dict[ZoneKey, tuple[VertexKey, ...]]:
        members: dict[ZoneKey, list[VertexKey]] = {}
        for vertex, zone in self.vertex_zone.items():
            members.setdefault(zone, []).append(vertex)
        return {z: tuple(vs) for z, vs in members.items()}


@dataclass(frozen=True)
class RouteQuery:
    """单个路线查询的规范化表示。"""

    id: str
    start_zone: ZoneKey
    route: tuple[ZoneKey, ...]
    deadline: int
    vertex_weights: Mapping[VertexKey, float]
    graph_version: str | None = None
    partition_version: str | None = None
    raw: Mapping[str, Any] = field(default_factory=dict, compare=False)

    def __post_init__(self) -> None:
        if not isinstance(self.deadline, int) or isinstance(self.deadline, bool):
            raise RouteSpecError(f"query {self.id!r}: deadline must be an integer")
        if self.deadline < 0:
            raise RouteSpecError(f"query {self.id!r}: deadline must be >= 0")
        if len(self.route) < 2:
            raise RouteSpecError(f"query {self.id!r}: route must contain at least two regions")
        if self.route[0] != self.start_zone or self.route[-1] != self.start_zone:
            raise RouteSpecError(
                f"query {self.id!r}: route head and tail must both equal start zone "
                f"{self.start_zone!r}"
            )
        for i in range(len(self.route) - 1):
            if self.route[i] == self.route[i + 1]:
                raise RouteSpecError(f"query {self.id!r}: adjacent route regions must differ")
        for zone in self.route[1:-1]:
            if zone == self.start_zone:
                raise RouteSpecError(f"query {self.id!r}: middle route regions must not be the start zone")
        for vertex, weight in self.vertex_weights.items():
            _finite_nonneg(weight, f"query {self.id!r} weight of vertex {vertex!r}")


@dataclass(frozen=True)
class QueryLoadFailure:
    """单个查询在规范化阶段被拒绝（如路线不满足契约）。

    批次装载不因此中断：求解阶段会把它转成一条 ``status="error"``
    的 :class:`QueryResult`，其余查询照常交付。
    """

    query_id: str
    message: str


@dataclass(frozen=True)
class QueryResult:
    """一个查询的交付结果。

    ``completion_by_step[t - 1]`` 是第 ``t`` 步首次完成指定路线的质量；
    其余三项为偏离 / 停滞 / 超时的总质量。所有质量均为概率质量，
    可加和约为 1（不可估计查询除外）。
    """

    query_id: str
    status: str  # "ok" | "unestimable" | "error"
    completion_by_step: tuple[float, ...] = ()
    deviation: float = 0.0
    stalled: float = 0.0
    timeout: float = 0.0
    total_start_weight: float = 0.0
    completion_total: float = 0.0
    mass_sum: float | None = None
    mass_residual: float | None = None
    deviation_by_step: tuple[float, ...] = ()
    stalled_by_step: tuple[float, ...] = ()
    graph_version: str | None = None
    partition_version: str | None = None
    start_zone: ZoneKey | None = None
    route: tuple[ZoneKey, ...] | None = None
    deadline: int | None = None
    message: str | None = None

    @property
    def estimable(self) -> bool:
        return self.status == "ok"

    def to_dict(self) -> dict[str, Any]:
        result: dict[str, Any] = {
            "id": self.query_id,
            "status": self.status,
            "estimable": self.estimable,
            "graph_version": self.graph_version,
            "partition_version": self.partition_version,
            "start_zone": self.start_zone,
            "route": list(self.route) if self.route is not None else None,
            "deadline": self.deadline,
            "total_start_weight": self.total_start_weight,
            "completion_by_step": list(self.completion_by_step),
            "completion_steps": list(range(1, len(self.completion_by_step) + 1)),
            "completion_total": self.completion_total,
            "deviation": self.deviation,
            "stalled": self.stalled,
            "timeout": self.timeout,
            "mass_sum": self.mass_sum,
            "mass_residual": self.mass_residual,
            "deviation_by_step": list(self.deviation_by_step),
            "stalled_by_step": list(self.stalled_by_step),
        }
        if self.message is not None:
            result["message"] = self.message
        return result


@dataclass(frozen=True)
class Bundle:
    """已装载并通过分片齐备性检查的一批输入。"""

    root: str
    graph_versions: Mapping[str, GraphData]
    partition_versions: Mapping[str, PartitionData]
    queries: tuple["RouteQuery | QueryLoadFailure", ...]
    manifest: Mapping[str, Any]
    declaration_source: str = "manifest"
    missing_shards: tuple[str, ...] = ()
