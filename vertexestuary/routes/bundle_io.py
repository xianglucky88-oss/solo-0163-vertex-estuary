"""按声明版本装载图分片、分页分片与路线查询批次。

支持的落盘形态（同一契约的宽容解析）：

* 清单 ``manifest.json``（也接受 ``bundle.json`` / ``index.json``）声明
  ``graph_version`` / ``partition_version`` 以及各自的分片路径列表；
  也支持 ``graph_versions`` / ``partition_versions``（或 ``graphs`` /
  ``partitions``）按版本分组声明。分片条目可以是路径字符串，也可以是
  ``{"path": ..., "sha256": ...}`` 对象。
* 图分片为 JSON / JSONL / CSV：边记录字段兼容
  ``(left,right,weight)``、``(u,v,w)``、``(source,target,weight)`` 等；
  也接受邻接映射与 ``{"edges": [...]}`` 包裹。
* 分页分片为 JSON / JSONL / CSV：顶点->区记录兼容
  ``(vertex, zone)``、``(v, region)`` 等；也接受区->成员列表与
  ``{"assignments": {...}}`` 等包裹。
* 查询文件为 JSON（``{"queries": [...]}`` 或裸列表）或 JSONL；查询字段
  兼容 ``id/start_zone/route/deadline/vertex_weights`` 及其常见别名。

清单声明的每个分片都必须存在（声明了 sha256 时还须匹配），否则抛
:class:`BundleIncomplete`——此时不得交付完整结果。
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from .model import (
    Bundle,
    BundleIncomplete,
    EdgeRecord,
    GraphData,
    PartitionData,
    QueryLoadFailure,
    RouteQuery,
    RouteSpecError,
)

MANIFEST_NAMES = ("manifest.json", "bundle.json", "route_manifest.json", "index.json", "task.json")
GRAPH_DIR_NAMES = ("graph", "graphs", "edges", "edge")
PARTITION_DIR_NAMES = ("partition", "partitions", "zones", "regions", "labels")
QUERY_FILE_HINTS = ("quer", "batch", "route")

EDGE_LEFT_KEYS = ("left", "u", "source", "src", "from", "a", "node1", "vertex1", "x")
EDGE_RIGHT_KEYS = ("right", "v", "target", "dst", "to", "b", "node2", "vertex2", "y")
EDGE_WEIGHT_KEYS = ("weight", "w", "weights", "value", "val", "edge_weight", "order_weight", "cost")

ZONE_VERTEX_KEYS = ("vertex", "vertex_id", "v", "id", "node", "name", "uid", "vertex_name")
ZONE_KEYS = ("zone", "zone_id", "region", "partition", "area", "group", "label", "district", "region_id")

QUERY_ID_KEYS = ("id", "query_id", "qid", "name", "key")
QUERY_START_KEYS = (
    "start_zone", "start", "start_region", "origin", "source_zone",
    "start_area", "start_label", "origin_zone", "home_zone",
)
QUERY_ROUTE_KEYS = ("route", "sequence", "regions", "region_sequence", "path", "zone_path", "itinerary", "route_regions")
QUERY_DEADLINE_KEYS = ("deadline", "steps", "step_limit", "max_steps", "horizon", "budget", "limit", "max_step")
QUERY_WEIGHTS_KEYS = (
    "vertex_weights", "start_weights", "departure_weights", "weights",
    "start_vertex_weights", "vertex_weight", "start_weights_vector", "departure",
)
QUERY_GRAPH_VERSION_KEYS = ("graph_version", "graph", "graph_id", "graph_ref")
QUERY_PARTITION_VERSION_KEYS = (
    "partition_version", "partition", "partition_id", "partition_ref", "pversion",
)


# --------------------------------------------------------------------------- #
# 基础读取
# --------------------------------------------------------------------------- #

def _reject_constant(value: str) -> None:
    raise RouteSpecError(f"invalid JSON constant in input: {value}")


def read_json(path: Path) -> Any:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise RouteSpecError(f"cannot read {path}: {exc}") from exc
    try:
        return json.loads(text, parse_constant=_reject_constant)
    except json.JSONDecodeError as exc:
        raise RouteSpecError(f"invalid JSON in {path}: {exc}") from exc


def read_jsonl(path: Path) -> list[Any]:
    records: list[Any] = []
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        raise RouteSpecError(f"cannot read {path}: {exc}") from exc
    for lineno, line in enumerate(lines, 1):
        line = line.strip()
        if not line:
            continue
        try:
            records.append(json.loads(line, parse_constant=_reject_constant))
        except json.JSONDecodeError as exc:
            raise RouteSpecError(f"invalid JSONL in {path}:{lineno}: {exc}") from exc
    return records


def read_csv_records(path: Path) -> list[dict[str, str]]:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise RouteSpecError(f"cannot read {path}: {exc}") from exc
    delimiter = "\t" if path.suffix.lower() in (".tsv", ".tab") else ","
    reader = csv.reader(io.StringIO(text), delimiter=delimiter)
    rows = [row for row in reader if any(cell.strip() for cell in row)]
    if not rows:
        return []
    header = [cell.strip().lstrip("﻿") for cell in rows[0]]
    numeric_header = all(_looks_number(cell) for cell in header)
    if numeric_header and len(header) in (2, 3):
        # 无表头：u,v[,w]
        records = []
        for row in rows:
            rec: dict[str, str] = {"u": row[0].strip(), "v": row[1].strip()}
            if len(row) >= 3:
                rec["w"] = row[2].strip()
            records.append(rec)
        return records
    records = []
    for row in rows[1:]:
        if len(row) != len(header):
            raise RouteSpecError(f"CSV {path}: row has {len(row)} fields, header has {len(header)}")
        records.append({header[i]: cell.strip() for i, cell in enumerate(row)})
    return records


def _looks_number(text: str) -> bool:
    try:
        float(text)
        return True
    except (TypeError, ValueError):
        return False


def read_records(path: Path) -> list[Any]:
    suffix = path.suffix.lower()
    if suffix == ".jsonl" or suffix == ".ndjson":
        return read_jsonl(path)
    if suffix in (".csv", ".tsv", ".tab"):
        return read_csv_records(path)
    data = read_json(path)
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        # 单个 JSON 文档也可能内含记录列表；交给解析器按角色处理。
        return [data]
    raise RouteSpecError(f"unsupported shard file content in {path}")


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


# --------------------------------------------------------------------------- #
# 记录解析
# --------------------------------------------------------------------------- #

def _pick(mapping: Mapping[str, Any], keys: Sequence[str], role: str) -> Any:
    for key in keys:
        if key in mapping and mapping[key] is not None:
            return mapping[key]
    raise RouteSpecError(f"missing {role} field; accepted keys include {list(keys)}")


def _as_key(value: Any) -> Any:
    if isinstance(value, bool):
        raise RouteSpecError("boolean is not a valid vertex/zone identifier")
    if isinstance(value, (str, int)):
        return value
    raise RouteSpecError(f"identifier must be a string or integer, got {type(value).__name__}")


def parse_edge_record(record: Any) -> EdgeRecord:
    if isinstance(record, EdgeRecord):
        return record
    if isinstance(record, (list, tuple)):
        if len(record) in (2, 3):
            left, right = _as_key(record[0]), _as_key(record[1])
            weight = float(record[2]) if len(record) == 3 else 1.0
            return EdgeRecord(left, right, weight)
        raise RouteSpecError(f"edge tuple must have 2 or 3 fields, got {record!r}")
    if not isinstance(record, Mapping):
        raise RouteSpecError(f"cannot parse edge record: {record!r}")
    left = _as_key(_pick(record, EDGE_LEFT_KEYS, "edge endpoint"))
    right = _as_key(_pick(record, EDGE_RIGHT_KEYS, "edge endpoint"))
    weight_raw = None
    for key in EDGE_WEIGHT_KEYS:
        if key in record and record[key] is not None:
            weight_raw = record[key]
            break
    weight = 1.0 if weight_raw is None else float(weight_raw)
    return EdgeRecord(left, right, weight)


def parse_partition_record(record: Any) -> tuple[Any, Any]:
    """返回 (顶点标识, 区标识)。"""
    if isinstance(record, (list, tuple)):
        if len(record) == 2:
            return _as_key(record[0]), _as_key(record[1])
        raise RouteSpecError(f"partition tuple must have 2 fields, got {record!r}")
    if not isinstance(record, Mapping):
        raise RouteSpecError(f"cannot parse partition record: {record!r}")
    vertex = _as_key(_pick(record, ZONE_VERTEX_KEYS, "partition vertex"))
    zone = _as_key(_pick(record, ZONE_KEYS, "partition zone"))
    return vertex, zone


def _edges_from_mapping(data: Mapping[str, Any]) -> list[EdgeRecord]:
    # 包裹式：{"edges": [...]} / {"links": [...]} / {"data": [...]}
    for key in ("edges", "links", "edge_list", "edge_records", "data", "rows"):
        if key in data and isinstance(data[key], list):
            return [parse_edge_record(item) for item in data[key]]
    # 邻接映射：{vertex: {neighbor: weight}} 或 {vertex: [[neighbor, w], ...]}
    edges: list[EdgeRecord] = []
    for left, neighbors in data.items():
        if not isinstance(neighbors, Mapping) and not isinstance(neighbors, list):
            continue
        if isinstance(neighbors, Mapping):
            for right, weight in neighbors.items():
                edges.append(EdgeRecord(_as_key(left), _as_key(right), float(weight)))
        else:
            for item in neighbors:
                if isinstance(item, (list, tuple)) and len(item) in (2, 3):
                    edges.append(parse_edge_record([left, item[0], *item[1:]] if len(item) == 2
                                                    else [left, item[0], item[1]]))
                elif isinstance(item, Mapping):
                    rec = dict(item)
                    rec.setdefault(EDGE_LEFT_KEYS[0], left)
                    edges.append(parse_edge_record(rec))
    if edges:
        return edges
    raise RouteSpecError("could not recognize graph shard structure")


def parse_graph_file(path: Path) -> tuple[list[EdgeRecord], list[Any]]:
    """解析一个图分片文件，返回 (边, 显式顶点名表)。"""
    records = read_records(path)
    edges: list[EdgeRecord] = []
    explicit_vertices: list[Any] = []
    for record in records:
        if isinstance(record, Mapping) and any(k in record for k in ("edges", "links")):
            if isinstance(record.get("edges"), list):
                edges.extend(parse_edge_record(item) for item in record["edges"])
            if isinstance(record.get("links"), list):
                edges.extend(parse_edge_record(item) for item in record["links"])
            verts = record.get("vertices") or record.get("nodes")
            if isinstance(verts, list):
                for v in verts:
                    if isinstance(v, Mapping):
                        explicit_vertices.append(_as_key(v.get("id") or v.get("name") or v.get("vertex")))
                    else:
                        explicit_vertices.append(_as_key(v))
        elif isinstance(record, Mapping) and any(
            k in record for k in EDGE_LEFT_KEYS + EDGE_RIGHT_KEYS
        ):
            edges.append(parse_edge_record(record))
        elif isinstance(record, (list, tuple)):
            edges.append(parse_edge_record(record))
        elif isinstance(record, Mapping):
            edges.extend(_edges_from_mapping(record))
        else:
            raise RouteSpecError(f"unrecognized graph shard record in {path}: {record!r}")
    return edges, explicit_vertices


def parse_partition_file(path: Path) -> tuple[dict[Any, Any], list[Any]]:
    """解析一个分页分片文件，返回 (顶点->区, 区稳定顺序)。"""
    records = read_records(path)
    assignment: dict[Any, Any] = {}
    zone_order: list[Any] = []

    def add(vertex: Any, zone: Any) -> None:
        vertex, zone = _as_key(vertex), _as_key(zone)
        if vertex in assignment and assignment[vertex] != zone:
            raise RouteSpecError(
                f"conflicting partition assignment for vertex {vertex!r}: "
                f"{assignment[vertex]!r} vs {zone!r} in {path}"
            )
        assignment[vertex] = zone
        if zone not in zone_order:
            zone_order.append(zone)

    for record in records:
        if isinstance(record, Mapping) and any(k in record for k in ZONE_VERTEX_KEYS) and any(
            k in record for k in ZONE_KEYS
        ):
            vertex, zone = parse_partition_record(record)
            add(vertex, zone)
        elif isinstance(record, (list, tuple)) and len(record) == 2:
            vertex, zone = parse_partition_record(record)
            add(vertex, zone)
        elif isinstance(record, Mapping):
            # 区 -> 成员列表：{"zones": [{"id": "S", "vertices": [...]}]}
            if "zones" in record and isinstance(record["zones"], list):
                for zone_rec in record["zones"]:
                    if not isinstance(zone_rec, Mapping):
                        raise RouteSpecError(f"bad zone record in {path}")
                    zone = _pick(zone_rec, ZONE_KEYS + ("id", "name"), "zone id")
                    members = zone_rec.get("vertices") or zone_rec.get("members") or zone_rec.get("nodes") or []
                    for vertex in members:
                        add(vertex, zone)
                continue
            # 包裹映射 / 裸 顶点->区 或 区->成员
            payload = record
            for wrap_key in ("assignments", "partition", "labels", "mapping", "partition_map", "regions"):
                if wrap_key in record and isinstance(record[wrap_key], Mapping):
                    payload = record[wrap_key]
                    break
            for key, value in payload.items():
                if isinstance(value, (list, tuple)) and all(
                    isinstance(v, (str, int)) for v in value
                ):
                    # key 是区，value 是成员
                    for vertex in value:
                        add(vertex, key)
                elif isinstance(value, (str, int)):
                    # key 是顶点，value 是区
                    add(key, value)
                elif isinstance(value, Mapping):
                    # 区 -> {成员: ...} 或顶点->区的嵌套，按标量叶处理
                    for subkey, subval in value.items():
                        if isinstance(subval, (str, int)):
                            # 无法确定方向：若外层 key 像区名且 subval... 采用 顶点=subkey?
                            add(subkey, key)
        else:
            raise RouteSpecError(f"unrecognized partition shard record in {path}: {record!r}")
    return assignment, zone_order


# --------------------------------------------------------------------------- #
# 查询规范化
# --------------------------------------------------------------------------- #

def _first_key(mapping: Mapping[str, Any], keys: Sequence[str]) -> tuple[str, Any] | None:
    for key in keys:
        if key in mapping and mapping[key] is not None:
            return key, mapping[key]
    return None


def _normalize_weights(
    raw_weights: Any,
    *,
    start_zone: Any,
    partition: PartitionData | None,
) -> dict[Any, float]:
    if raw_weights is None:
        return {}
    if isinstance(raw_weights, Mapping):
        out: dict[Any, float] = {}
        for key, value in raw_weights.items():
            out[_as_key(key)] = float(value)
        return out
    if isinstance(raw_weights, list):
        if all(isinstance(item, (list, tuple)) and len(item) == 2 for item in raw_weights):
            return {_as_key(item[0]): float(item[1]) for item in raw_weights}
        # 纯数字列表：与起点区成员（或显式 start_vertices）按序对齐。
        members: Sequence[Any] = ()
        if partition is not None:
            members = partition.zone_members().get(start_zone, ())
        if len(raw_weights) == len(members):
            return {v: float(w) for v, w in zip(members, raw_weights)}
        raise RouteSpecError(
            "vertex_weights as a number list must align with the start zone members "
            f"({len(members)} members) or be [vertex, weight] pairs"
        )
    raise RouteSpecError(f"unsupported vertex_weights form: {type(raw_weights).__name__}")


def build_route_query(
    raw: Mapping[str, Any],
    index: int,
    *,
    default_gv: str | None,
    default_pv: str | None,
    inline_partitions: dict[str, PartitionData],
) -> RouteQuery:
    qid = f"q-{index:03d}"
    found = _first_key(raw, QUERY_ID_KEYS)
    if found and isinstance(found[1], (str, int)):
        qid = str(found[1])

    start_hit = _first_key(raw, QUERY_START_KEYS)
    if start_hit is None:
        raise RouteSpecError(f"query {qid}: missing start zone")
    start_zone = _as_key(start_hit[1])

    route_hit = _first_key(raw, QUERY_ROUTE_KEYS)
    if route_hit is None or not isinstance(route_hit[1], (list, tuple)):
        raise RouteSpecError(f"query {qid}: missing region sequence")
    route = tuple(_as_key(z) for z in route_hit[1])

    deadline_hit = _first_key(raw, QUERY_DEADLINE_KEYS)
    if deadline_hit is None:
        raise RouteSpecError(f"query {qid}: missing step deadline")
    deadline_value = deadline_hit[1]
    if isinstance(deadline_value, bool) or not isinstance(deadline_value, int):
        if isinstance(deadline_value, (int, float)) and float(deadline_value).is_integer():
            deadline = int(deadline_value)
        else:
            raise RouteSpecError(f"query {qid}: deadline must be an integer")
    else:
        deadline = deadline_value

    gv_hit = _first_key(raw, QUERY_GRAPH_VERSION_KEYS)
    gv = str(gv_hit[1]) if gv_hit else default_gv
    pv_hit = _first_key(raw, QUERY_PARTITION_VERSION_KEYS)
    pv = str(pv_hit[1]) if pv_hit else default_pv

    # 查询内联完整分区：{"partition": {vertex: zone}} 或 {"zones": {...}}。
    inline_partition = raw.get("partition")
    if inline_partition is not None:
        pv = f"inline-partition-{qid}"
        if isinstance(inline_partition, PartitionData):
            inline_partitions[pv] = inline_partition
        elif isinstance(inline_partition, Mapping):
            assignment: dict[Any, Any] = {}
            zone_order: list[Any] = []
            if "zones" in inline_partition and isinstance(inline_partition["zones"], list):
                for zone_rec in inline_partition["zones"]:
                    zone = _pick(zone_rec, ZONE_KEYS + ("id", "name"), "zone id")
                    for vertex in zone_rec.get("vertices", []):
                        assignment[_as_key(vertex)] = _as_key(zone)
                        if zone not in zone_order:
                            zone_order.append(zone)
            else:
                payload = inline_partition
                for wrap in ("assignments", "mapping", "partition_map"):
                    if wrap in inline_partition and isinstance(inline_partition[wrap], Mapping):
                        payload = inline_partition[wrap]
                        break
                for key, value in payload.items():
                    if isinstance(value, (str, int)):
                        assignment[_as_key(key)] = _as_key(value)
                        if value not in zone_order:
                            zone_order.append(value)
                    elif isinstance(value, (list, tuple)):
                        for vertex in value:
                            assignment[_as_key(vertex)] = _as_key(key)
                            if key not in zone_order:
                                zone_order.append(key)
            inline_partitions[pv] = PartitionData(
                version=pv, vertex_zone=assignment, zones=tuple(zone_order)
            )
        else:
            raise RouteSpecError(f"query {qid}: inline partition must be an object")

    # 权重列表对齐需要分区成员；优先用该查询将引用的分区。
    partition_for_weights = inline_partitions.get(pv) if pv else None
    weights_hit = _first_key(raw, QUERY_WEIGHTS_KEYS)
    weights = _normalize_weights(weights_hit[1] if weights_hit else None,
                                 start_zone=start_zone, partition=partition_for_weights)

    return RouteQuery(
        id=qid,
        start_zone=start_zone,
        route=route,
        deadline=deadline,
        vertex_weights=weights,
        graph_version=gv,
        partition_version=pv,
        raw=dict(raw),
    )


def _safe_build_query(
    record: Mapping[str, Any],
    index: int,
    *,
    default_gv: str | None,
    default_pv: str | None,
    inline_partitions: dict[str, PartitionData],
) -> RouteQuery | QueryLoadFailure:
    fallback_id = f"q-{index:03d}"
    try:
        return build_route_query(
            record, index, default_gv=default_gv, default_pv=default_pv,
            inline_partitions=inline_partitions,
        )
    except RouteSpecError as exc:
        qid = fallback_id
        id_hit = _first_key(record, QUERY_ID_KEYS)
        if id_hit and isinstance(id_hit[1], (str, int)):
            qid = str(id_hit[1])
        return QueryLoadFailure(query_id=qid, message=f"{type(exc).__name__}: {exc}")


def parse_query_records(
    records: Iterable[Any],
    *,
    default_gv: str | None,
    default_pv: str | None,
    inline_partitions: dict[str, PartitionData],
) -> tuple[RouteQuery | QueryLoadFailure, ...]:
    queries: list[RouteQuery | QueryLoadFailure] = []
    for index, record in enumerate(records):
        if isinstance(record, RouteQuery):
            queries.append(record)
            continue
        if isinstance(record, QueryLoadFailure):
            queries.append(record)
            continue
        if not isinstance(record, Mapping):
            queries.append(QueryLoadFailure(
                query_id=f"q-{index:03d}",
                message=f"RouteSpecError: query record #{index} must be an object",
            ))
            continue
        # 批次包裹：{"queries": [...]} 在文件层已展开；这里容错嵌套。
        if "queries" in record and isinstance(record["queries"], list) and len(record) <= 3:
            for sub in record["queries"]:
                if isinstance(sub, Mapping):
                    queries.append(
                        _safe_build_query(sub, len(queries), default_gv=default_gv,
                                          default_pv=default_pv,
                                          inline_partitions=inline_partitions)
                    )
                else:
                    queries.append(QueryLoadFailure(
                        query_id=f"q-{len(queries):03d}",
                        message="RouteSpecError: nested query record must be an object",
                    ))
            continue
        queries.append(
            _safe_build_query(record, index, default_gv=default_gv,
                              default_pv=default_pv,
                              inline_partitions=inline_partitions)
        )
    return tuple(queries)


# --------------------------------------------------------------------------- #
# 清单与目录装载
# --------------------------------------------------------------------------- #

def _as_shard_specs(value: Any, base: Path) -> list[dict[str, Any]]:
    """把清单中的分片声明归一为 ``[{"path": Path, "sha256": Optional[str]}]``。"""
    if value is None:
        return []
    if isinstance(value, (str, Path)):
        return [{"path": Path(value), "sha256": None}]
    if isinstance(value, Mapping):
        path = value.get("path") or value.get("file") or value.get("name")
        if path is None and "shards" not in value:
            raise RouteSpecError(f"shard declaration missing path: {value!r}")
        if path is None:
            return _as_shard_specs(value["shards"], base)
        return [{"path": Path(str(path)), "sha256": value.get("sha256") or value.get("hash")}]
    if isinstance(value, list):
        specs: list[dict[str, Any]] = []
        for item in value:
            specs.extend(_as_shard_specs(item, base))
        return specs
    raise RouteSpecError(f"unsupported shard declaration: {value!r}")


def _resolve_shard_path(spec_path: Path, base_dir: Path) -> Path:
    return spec_path if spec_path.is_absolute() else (base_dir / spec_path)


def _collect_query_records(spec: Any, base_dir: Path) -> list[Any]:
    """从 queries 声明（路径/路径列表/内联记录）收集原始查询记录。"""
    if spec is None:
        return []
    records: list[Any] = []
    if isinstance(spec, Mapping) and "queries" in spec:
        spec = spec["queries"]
    if isinstance(spec, list):
        for item in spec:
            if isinstance(item, (str, Path)):
                records.extend(read_records(_resolve_shard_path(Path(str(item)), base_dir)))
            elif isinstance(item, Mapping) and ("path" in item or "file" in item):
                path = _resolve_shard_path(Path(str(item["path"] or item["file"])), base_dir)
                records.extend(read_records(path))
            else:
                records.append(item)
        return records
    if isinstance(spec, (str, Path)):
        return read_records(_resolve_shard_path(Path(str(spec)), base_dir))
    if isinstance(spec, Mapping):
        return [spec]
    raise RouteSpecError(f"unsupported queries declaration: {type(spec).__name__}")


def _versioned_shard_map(manifest: Mapping[str, Any], kind: str) -> tuple[dict[str, list[dict[str, Any]]], str | None]:
    """返回 {版本: [分片声明]} 与默认版本。kind 为 'graph' 或 'partition'。"""
    plural = f"{kind}_shards"
    versioned_key = f"{kind}_versions"
    alt_versioned = "graphs" if kind == "graph" else "partitions"
    default_key = f"{kind}_version"

    versions: dict[str, list[dict[str, Any]]] = {}
    default_version = manifest.get(default_key)

    block = manifest.get(versioned_key) or manifest.get(alt_versioned)
    if isinstance(block, Mapping):
        for version, declaration in block.items():
            if isinstance(declaration, Mapping) and "shards" in declaration:
                specs = _as_shard_specs(declaration["shards"], Path("."))
                digest = declaration.get("sha256")
                if digest and specs and len(specs) == 1:
                    specs[0]["sha256"] = specs[0]["sha256"] or digest
            else:
                specs = _as_shard_specs(declaration, Path("."))
            versions[str(version)] = specs
    elif manifest.get(plural) is not None:
        specs = _as_shard_specs(manifest[plural], Path("."))
        version = str(default_version) if default_version is not None else f"{kind}-default"
        versions[version] = specs
    elif manifest.get(kind) is not None:
        specs = _as_shard_specs(manifest[kind], Path("."))
        version = str(default_version) if default_version is not None else f"{kind}-default"
        versions[version] = specs

    if default_version is None and versions:
        default_version = next(iter(versions))
    return versions, (str(default_version) if default_version is not None else None)


def _load_graph_version(version: str, specs: Sequence[Mapping[str, Any]], base_dir: Path) -> GraphData:
    edges: list[EdgeRecord] = []
    vertices: list[Any] = []
    files: list[str] = []
    for spec in specs:
        path = _resolve_shard_path(spec["path"], base_dir)
        if not path.is_file():
            raise BundleIncomplete([str(path)])
        if spec.get("sha256"):
            actual = sha256_of(path)
            if actual.lower() != str(spec["sha256"]).lower():
                raise RouteSpecError(f"sha256 mismatch for graph shard {path}")
        file_edges, file_vertices = parse_graph_file(path)
        edges.extend(file_edges)
        for vertex in file_vertices:
            if vertex not in vertices:
                vertices.append(vertex)
        files.append(str(path))
    # 顶点表补充边端点，保证分区完整性检查有统一基准。
    for edge in edges:
        for endpoint in (edge.left, edge.right):
            if endpoint not in vertices:
                vertices.append(endpoint)
    return GraphData(version=version, vertices=tuple(vertices), edges=tuple(edges),
                     source_files=tuple(files))


def _load_partition_version(version: str, specs: Sequence[Mapping[str, Any]], base_dir: Path) -> PartitionData:
    assignment: dict[Any, Any] = {}
    zone_order: list[Any] = []
    files: list[str] = []
    for spec in specs:
        path = _resolve_shard_path(spec["path"], base_dir)
        if not path.is_file():
            raise BundleIncomplete([str(path)])
        if spec.get("sha256"):
            actual = sha256_of(path)
            if actual.lower() != str(spec["sha256"]).lower():
                raise RouteSpecError(f"sha256 mismatch for partition shard {path}")
        part_assignment, part_zones = parse_partition_file(path)
        for vertex, zone in part_assignment.items():
            if vertex in assignment and assignment[vertex] != zone:
                raise RouteSpecError(
                    f"partition version {version!r}: conflicting zone for vertex {vertex!r}"
                )
            assignment[vertex] = zone
        for zone in part_zones:
            if zone not in zone_order:
                zone_order.append(zone)
        files.append(str(path))
    return PartitionData(version=version, vertex_zone=assignment, zones=tuple(zone_order),
                         source_files=tuple(files))


def _discover_files(root: Path) -> tuple[list[Path], list[Path], list[Path]]:
    """无清单时按目录名/文件名启发式发现图、分区、查询文件。"""
    graph_files: list[Path] = []
    partition_files: list[Path] = []
    query_files: list[Path] = []
    skip_dirs = {".git", "__pycache__", ".pytest_cache", "node_modules"}
    for path in sorted(root.rglob("*")):
        if not path.is_file() or path.suffix.lower() not in (".json", ".jsonl", ".ndjson", ".csv", ".tsv", ".tab"):
            continue
        if any(part in skip_dirs for part in path.parts):
            continue
        name = path.name.lower()
        parent = path.parent.name.lower()
        if any(hint in name for hint in QUERY_FILE_HINTS) or "quer" in parent:
            query_files.append(path)
        elif parent in GRAPH_DIR_NAMES or any(k in name for k in ("graph", "edge", "link", "adj")):
            graph_files.append(path)
        elif parent in PARTITION_DIR_NAMES or any(k in name for k in ("partition", "zone", "region", "label", "area")):
            partition_files.append(path)
    return graph_files, partition_files, query_files


def load_bundle(root: str | Path) -> Bundle:
    """装载一个路线查询批次目录；声明分片缺失时抛 :class:`BundleIncomplete`。

    ``root`` 可以是批次目录，也可以直接是清单文件路径（此时取其所在目录
    为批次根）。
    """
    root_path = Path(root).expanduser().resolve()
    explicit_manifest: Path | None = None
    if root_path.is_file():
        explicit_manifest = root_path
        root_path = root_path.parent
    if not root_path.is_dir():
        raise RouteSpecError(f"bundle directory does not exist: {root_path}")

    manifest_path = explicit_manifest or next(
        (root_path / name for name in MANIFEST_NAMES if (root_path / name).is_file()), None
    )
    if manifest_path is None:
        manifests = [
            p for p in sorted(root_path.glob("*manifest*.json"))
            if not p.name.startswith(".")
        ]
        if len(manifests) == 1:
            manifest_path = manifests[0]
        elif manifests:
            raise RouteSpecError(
                f"multiple manifest files in {root_path}: {[p.name for p in manifests]}; "
                "pass the manifest path explicitly"
            )
    inline_partitions: dict[str, PartitionData] = {}

    if manifest_path is not None:
        manifest = read_json(manifest_path)
        if not isinstance(manifest, Mapping):
            raise RouteSpecError(f"manifest must be a JSON object: {manifest_path}")
        graph_declared = any(
            key in manifest for key in ("graph_shards", "graph_versions", "graph", "graphs")
        )
        partition_declared = any(
            key in manifest
            for key in ("partition_shards", "partition_versions", "partition", "partitions")
        )
        if not graph_declared or not partition_declared:
            raise RouteSpecError(
                f"{manifest_path} is not a route-bundle manifest: it must declare "
                "graph and partition shards/versions"
            )
        base_dir = manifest_path.parent
        graph_versions_decl, default_gv = _versioned_shard_map(manifest, "graph")
        partition_versions_decl, default_pv = _versioned_shard_map(manifest, "partition")

        # 齐备性预检：所有声明分片必须存在。
        missing: list[str] = []
        for specs in graph_versions_decl.values():
            for spec in specs:
                if not _resolve_shard_path(spec["path"], base_dir).is_file():
                    missing.append(str(_resolve_shard_path(spec["path"], base_dir)))
        for specs in partition_versions_decl.values():
            for spec in specs:
                if not _resolve_shard_path(spec["path"], base_dir).is_file():
                    missing.append(str(_resolve_shard_path(spec["path"], base_dir)))
        if missing:
            raise BundleIncomplete(missing, {
                "manifest": str(manifest_path),
                "graph_versions": {
                    v: [str(s["path"]) for s in ss]
                    for v, ss in graph_versions_decl.items()
                },
                "partition_versions": {
                    v: [str(s["path"]) for s in ss]
                    for v, ss in partition_versions_decl.items()
                },
            })

        graphs = {v: _load_graph_version(v, specs, base_dir) for v, specs in graph_versions_decl.items()}
        partitions = {v: _load_partition_version(v, specs, base_dir)
                      for v, specs in partition_versions_decl.items()}

        query_spec = manifest.get("queries", manifest.get("query_file", manifest.get("query_shards")))
        raw_query_records = _collect_query_records(query_spec, base_dir)
        queries = parse_query_records(
            raw_query_records,
            default_gv=default_gv,
            default_pv=default_pv,
            inline_partitions=inline_partitions,
        )
        partitions.update(inline_partitions)
        return Bundle(
            root=str(root_path),
            graph_versions=graphs,
            partition_versions=partitions,
            queries=queries,
            manifest=dict(manifest),
            declaration_source=f"manifest:{manifest_path.name}",
        )

    # 无清单：启发式自动发现。
    graph_files, partition_files, query_files = _discover_files(root_path)
    if not graph_files and not partition_files and not query_files:
        raise RouteSpecError(
            f"no manifest ({MANIFEST_NAMES}) and no recognizable graph/partition/query files under {root_path}"
        )
    gv = "auto-graph"
    pv = "auto-partition"
    graph_edges: list[EdgeRecord] = []
    graph_vertices: list[Any] = []
    for path in graph_files:
        edges, vertices = parse_graph_file(path)
        graph_edges.extend(edges)
        for vertex in vertices:
            if vertex not in graph_vertices:
                graph_vertices.append(vertex)
    for edge in graph_edges:
        for endpoint in (edge.left, edge.right):
            if endpoint not in graph_vertices:
                graph_vertices.append(endpoint)
    graphs = {gv: GraphData(gv, tuple(graph_vertices), tuple(graph_edges),
                            tuple(str(p) for p in graph_files))}

    assignment: dict[Any, Any] = {}
    zone_order: list[Any] = []
    for path in partition_files:
        part_assignment, part_zones = parse_partition_file(path)
        assignment.update(part_assignment)
        for zone in part_zones:
            if zone not in zone_order:
                zone_order.append(zone)
    partitions = {pv: PartitionData(pv, assignment, tuple(zone_order),
                                    tuple(str(p) for p in partition_files))}

    raw_query_records: list[Any] = []
    for path in query_files:
        raw_query_records.extend(read_records(path))
    queries = parse_query_records(
        raw_query_records, default_gv=gv, default_pv=pv,
        inline_partitions=inline_partitions,
    )
    partitions.update(inline_partitions)
    return Bundle(
        root=str(root_path),
        graph_versions=graphs,
        partition_versions=partitions,
        queries=queries,
        manifest={},
        declaration_source="auto-discovery",
    )


def bundle_from_request(request: Mapping[str, Any]) -> Bundle:
    """从 stdin/API 的内联请求对象构造 :class:`Bundle`。

    请求形如::

        {"graph": {"vertices": [...], "edges": [[u,v,w], ...]},
         "partition": {"S": ["v0", ...], "A": [...]},
         "queries": [ {...}, ... ]}

    也允许 ``graph_versions`` / ``partition_versions`` 多版本结构。
    """
    inline_partitions: dict[str, PartitionData] = {}
    graphs: dict[str, GraphData] = {}
    partitions: dict[str, PartitionData] = {}

    def build_graph(version: str, spec: Mapping[str, Any]) -> GraphData:
        edges_raw = spec.get("edges") or spec.get("links") or []
        edges = [parse_edge_record(e) for e in edges_raw]
        vertices = list(spec.get("vertices") or spec.get("nodes") or [])
        vertices = [v.get("id") if isinstance(v, Mapping) else _as_key(v) for v in vertices]
        for edge in edges:
            for endpoint in (edge.left, edge.right):
                if endpoint not in vertices:
                    vertices.append(endpoint)
        return GraphData(version=version, vertices=tuple(vertices), edges=tuple(edges))

    def build_partition(version: str, spec: Mapping[str, Any]) -> PartitionData:
        assignment: dict[Any, Any] = {}
        zone_order: list[Any] = []
        if "zones" in spec and isinstance(spec["zones"], list):
            for zone_rec in spec["zones"]:
                zone = _pick(zone_rec, ZONE_KEYS + ("id", "name"), "zone id")
                for vertex in zone_rec.get("vertices", []):
                    assignment[_as_key(vertex)] = _as_key(zone)
                    if zone not in zone_order:
                        zone_order.append(zone)
        else:
            for key, value in spec.items():
                if isinstance(value, (str, int)):
                    assignment[_as_key(key)] = _as_key(value)
                    if value not in zone_order:
                        zone_order.append(value)
                elif isinstance(value, (list, tuple)):
                    for vertex in value:
                        assignment[_as_key(vertex)] = _as_key(key)
                        if key not in zone_order:
                            zone_order.append(key)
        return PartitionData(version=version, vertex_zone=assignment, zones=tuple(zone_order))

    if "graph_versions" in request and isinstance(request["graph_versions"], Mapping):
        for version, spec in request["graph_versions"].items():
            graphs[str(version)] = build_graph(str(version), spec)
    elif "graph" in request and isinstance(request["graph"], Mapping):
        gv = str(request.get("graph_version") or "inline-graph")
        graphs[gv] = build_graph(gv, request["graph"])
    else:
        raise RouteSpecError("request must contain 'graph' or 'graph_versions'")

    if "partition_versions" in request and isinstance(request["partition_versions"], Mapping):
        for version, spec in request["partition_versions"].items():
            partitions[str(version)] = build_partition(str(version), spec)
    elif "partition" in request and isinstance(request["partition"], Mapping):
        pv = str(request.get("partition_version") or "inline-partition")
        partitions[pv] = build_partition(pv, request["partition"])
    else:
        raise RouteSpecError("request must contain 'partition' or 'partition_versions'")

    raw_queries = request.get("queries")
    if not isinstance(raw_queries, list):
        raise RouteSpecError("request must contain a 'queries' list")
    default_gv = str(request.get("graph_version") or next(iter(graphs)))
    default_pv = str(request.get("partition_version") or next(iter(partitions)))
    queries = parse_query_records(
        raw_queries, default_gv=default_gv, default_pv=default_pv,
        inline_partitions=inline_partitions,
    )
    partitions.update(inline_partitions)
    return Bundle(
        root="<inline-request>",
        graph_versions=graphs,
        partition_versions=partitions,
        queries=queries,
        manifest={"graph_version": default_gv, "partition_version": default_pv},
        declaration_source="inline-request",
    )
