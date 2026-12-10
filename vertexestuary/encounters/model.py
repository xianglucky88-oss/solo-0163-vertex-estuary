"""两个行者在同一冻结图上相遇、并被不同类别种子吸收的查询契约。

本模块只定义不可变数据与结果序列化，不含算法。语义概要：

* 每个查询给出两个不同起点、相遇期限 ``meeting_deadline`` 与非负吸收
  期限 ``absorption_deadline``；相遇期限不得晚于吸收期限。
* 两个行者从第 0 步开始独立行走；每步从 ``v`` 到相邻 ``u`` 的概率为
  ``w(v,u) / d(v)``，其中分母是该顶点在**整图**上的加权度（跨区边与
  区内边同权）。
* 首次进入种子顶点即被吸收（停止行走）；已吸收的行者不再参与相遇。
* 「同一步同处」指两个**尚未吸收**的行者在同一步抵达同一个**非种子**
  顶点；它在相遇期限内首次发生时记为该步的相遇。
* 终局条件：两个行者在吸收期限内被**不同类别**的种子吸收。
* 交付的逐步相遇概率与未相遇概率都以终局条件为条件；终局条件自身的
  （无条件）概率单独返回。终局概率为零时查询标记 ``unestimable``。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from math import isfinite
from typing import Any, Hashable, Mapping, Sequence

VertexKey = Hashable
ZoneKey = Hashable
LabelKey = Hashable


class EncounterSpecError(ValueError):
    """查询、图或种子数据不符合相遇查询契约。"""


class BundleIncomplete(EncounterSpecError):
    """声明的图 / 分区 / 种子分片未齐备，不能交付完整结果。"""

    def __init__(self, missing: Sequence[str], declared: Mapping[str, Any] | None = None):
        self.missing = tuple(missing)
        self.declared = dict(declared or {})
        super().__init__("declared shards are incomplete: " + (", ".join(self.missing) or "<unknown>"))


def _as_key(value: Any, what: str) -> Any:
    if value is None or isinstance(value, bool):
        raise EncounterSpecError(f"{what} must be a string or integer identifier")
    if isinstance(value, (str, int)):
        return value
    raise EncounterSpecError(f"{what} must be a string or integer, got {type(value).__name__}")


def _finite_nonneg(value: Any, what: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise EncounterSpecError(f"{what} must be a finite non-negative number")
    out = float(value)
    if not isfinite(out) or out < 0.0:
        raise EncounterSpecError(f"{what} must be finite and non-negative, got {value!r}")
    return out


def same_identifier(left: Any, right: Any) -> bool:
    """JSON 对象键恒为字符串：整数 ``0`` 与 ``"0"`` 视为同一标识。"""
    return left == right or str(left) == str(right)


@dataclass(frozen=True)
class EdgeRecord:
    """一条带权边（平行边由装配/编译阶段按整图规则合并）。"""

    left: VertexKey
    right: VertexKey
    weight: float = 1.0

    def __post_init__(self) -> None:
        if self.left is None or self.right is None:
            raise EncounterSpecError("edge endpoints must not be null")
        if isinstance(self.weight, bool) or not isinstance(self.weight, (int, float)):
            raise EncounterSpecError("edge weight must be a positive number")
        w = float(self.weight)
        if not isfinite(w) or w <= 0.0:
            raise EncounterSpecError(f"edge weight must be positive and finite, got {self.weight!r}")
        object.__setattr__(self, "weight", w)


@dataclass(frozen=True)
class GraphData:
    """一个声明版本的完整图快照（稳定顶点表 + 原始边明细）。"""

    version: str
    vertices: tuple[VertexKey, ...]
    edges: tuple[EdgeRecord, ...]
    source_files: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if len(set(self.vertices)) != len(self.vertices):
            raise EncounterSpecError(f"graph {self.version!r}: duplicate vertex names")


@dataclass(frozen=True)
class PartitionData:
    """一个声明版本的完整顶点分区；``vertex_zone`` 覆盖图全部顶点。"""

    version: str
    vertex_zone: Mapping[VertexKey, ZoneKey]
    zones: tuple[ZoneKey, ...] = ()
    source_files: tuple[str, ...] = ()

    def zone_members(self) -> dict[ZoneKey, tuple[VertexKey, ...]]:
        members: dict[ZoneKey, list[VertexKey]] = {}
        for vertex, zone in self.vertex_zone.items():
            members.setdefault(zone, []).append(vertex)
        return {zone: tuple(vs) for zone, vs in members.items()}


@dataclass(frozen=True)
class SeedData:
    """一个声明版本的种子集合：顶点 -> 类别（同一种子的类别唯一）。"""

    version: str
    seeds: Mapping[VertexKey, LabelKey]
    source_files: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        for vertex, label in self.seeds.items():
            if vertex is None or label is None or isinstance(vertex, bool) or isinstance(label, bool):
                raise EncounterSpecError("seed vertex and label must be non-null identifiers")


@dataclass(frozen=True)
class EncounterQuery:
    """单个相遇查询的规范化表示。"""

    id: str
    start_a: VertexKey
    start_b: VertexKey
    meeting_deadline: int
    absorption_deadline: int
    graph_version: str | None = None
    partition_version: str | None = None
    seed_version: str | None = None
    raw: Mapping[str, Any] = field(default_factory=dict, compare=False)

    def __post_init__(self) -> None:
        if str(self.start_a) == str(self.start_b) or self.start_a == self.start_b:
            raise EncounterSpecError(f"query {self.id!r}: the two start vertices must differ")
        for name, value in (("meeting_deadline", self.meeting_deadline),
                            ("absorption_deadline", self.absorption_deadline)):
            if isinstance(value, bool) or not isinstance(value, int):
                raise EncounterSpecError(f"query {self.id!r}: {name} must be an integer")
            if value < 0:
                raise EncounterSpecError(f"query {self.id!r}: {name} must be >= 0")
        if self.meeting_deadline > self.absorption_deadline:
            raise EncounterSpecError(
                f"query {self.id!r}: meeting deadline {self.meeting_deadline} is later than "
                f"absorption deadline {self.absorption_deadline}"
            )


@dataclass(frozen=True)
class QueryLoadFailure:
    """规范化阶段被拒绝的查询；批次继续，其他查询照常交付。"""

    query_id: str
    message: str


@dataclass(frozen=True)
class EncounterResult:
    """一个查询的交付结果（所有概率为 float64 概率质量）。

    字段含义见模块文档。``meeting_by_step[t - 1]`` 与
    ``no_meeting_probability`` 以终局条件为条件；对应的无条件质量放在
    ``meeting_by_step_unconditional`` / ``no_meeting_unconditional``。
    ``terminal_probability`` 为终局条件的无条件概率。
    """

    query_id: str
    status: str  # "ok" | "unestimable" | "error"
    start_a: VertexKey | None = None
    start_b: VertexKey | None = None
    meeting_deadline: int | None = None
    absorption_deadline: int | None = None
    terminal_probability: float = 0.0
    meeting_by_step: tuple[float, ...] = ()
    meeting_by_step_unconditional: tuple[float, ...] = ()
    meeting_by_step_vertex: tuple[Mapping[VertexKey, float], ...] = ()
    meeting_total: float = 0.0
    no_meeting_probability: float = 0.0
    no_meeting_unconditional: float = 0.0
    terminal_by_step: tuple[float, ...] = ()
    mass_sum: float | None = None
    mass_residual: float | None = None
    stalled: float = 0.0
    graph_version: str | None = None
    partition_version: str | None = None
    seed_version: str | None = None
    message: str | None = None

    @property
    def estimable(self) -> bool:
        return self.status == "ok"

    @property
    def terminal_condition_probability(self) -> float:
        return self.terminal_probability

    @property
    def conditional_meeting_by_step(self) -> tuple[float, ...]:
        return self.meeting_by_step

    @property
    def conditional_no_meeting_probability(self) -> float:
        return self.no_meeting_probability

    def _json_vertex_map(self, mapping: Mapping[VertexKey, float]) -> dict[str, float]:
        return {str(key): float(value) for key, value in mapping.items()}

    def to_dict(self) -> dict[str, Any]:
        result: dict[str, Any] = {
            "id": self.query_id,
            "status": self.status,
            "estimable": self.estimable,
            "start_a": self.start_a,
            "start_b": self.start_b,
            "starts": [self.start_a, self.start_b],
            "meeting_deadline": self.meeting_deadline,
            "absorption_deadline": self.absorption_deadline,
            "terminal_probability": self.terminal_probability,
            "terminal_condition_probability": self.terminal_probability,
            "meeting_by_step": list(self.meeting_by_step),
            "conditional_meeting_by_step": list(self.meeting_by_step),
            "meeting_steps": list(range(1, len(self.meeting_by_step) + 1)),
            "meeting_by_step_unconditional": list(self.meeting_by_step_unconditional),
            "meeting_by_step_vertex": [self._json_vertex_map(m) for m in self.meeting_by_step_vertex],
            "meeting_total": self.meeting_total,
            "no_meeting_probability": self.no_meeting_probability,
            "conditional_no_meeting_probability": self.no_meeting_probability,
            "no_meeting_unconditional": self.no_meeting_unconditional,
            "terminal_by_step": list(self.terminal_by_step),
            "mass_sum": self.mass_sum,
            "mass_residual": self.mass_residual,
            "stalled": self.stalled,
            "graph_version": self.graph_version,
            "partition_version": self.partition_version,
            "seed_version": self.seed_version,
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
    seed_versions: Mapping[str, SeedData]
    queries: tuple[EncounterQuery | QueryLoadFailure, ...]
    manifest: Mapping[str, Any]
    declaration_source: str = "manifest"
    missing_shards: tuple[str, ...] = ()
