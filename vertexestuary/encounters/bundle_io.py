"""批次装载：声明的图 / 分区 / 种子分片、清单与内联请求。

支持形态（同一契约的宽容解析）：

* 批次目录下的 ``manifest.json``（或 ``encounter_manifest.json`` /
  ``index.json``），声明 ``graph_version`` / ``partition_version`` /
  ``seed_version`` 及各自分片路径列表；
* 图分片：JSONL / JSON / CSV 边记录，字段兼容 ``left/right/weight``、
  ``u/v/w``、``source/target/weight`` 等；也接受 ``{"edges": [...]}``、
  邻接映射 ``{v: {u: w}}``；
* 分区分片：``vertex -> zone`` 记录、``{"zones": [...]}``、
  ``{zone: [members]}`` 或 CSV ``vertex,zone``；
* 种子分片：``vertex -> label`` 记录、``{"seeds": [...]}``、
  ``{label: [vertices]}`` 或 CSV ``vertex,label``。
* 查询文件：``{"queries": [...]}`` 或裸列表 / JSONL；字段兼容
  ``start_a/start_b``（别名 ``start_left/start_right``、``a/b`` 等）、
  ``meeting_deadline``（别名 ``meeting_steps`` 等）与 ``absorption_deadline``
  （别名 ``absorption_steps`` 等）。

声明分片缺失（或 sha256 不匹配）时抛 :class:`BundleIncomplete`，不交付
任何数值结果。
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
from pathlib import Path
from types import MappingProxyType
from typing import Any, Mapping, Sequence

from .model import (
    Bundle,
    BundleIncomplete,
    EdgeRecord,
    EncounterQuery,
    EncounterSpecError,
    GraphData,
    PartitionData,
    QueryLoadFailure,
    SeedData,
)

MANIFEST_NAMES = ("manifest.json", "encounter_manifest.json", "bundle.json", "task.json", "index.json")

GRAPH_DIR_NAMES = ("graph", "graphs", "edges")
PARTITION_DIR_NAMES = ("partition", "partitions", "zones", "regions")
SEED_DIR_NAMES = ("seed", "seeds", "labels")
QUERY_FILE_HINTS = ("quer", "batch", "encounter", "route")

EDGE_LEFT_KEYS = ("left", "u", "source", "src", "from", "a", "node1", "vertex1")
EDGE_RIGHT_KEYS = ("right", "v", "target", "dst", "to", "b", "node2", "vertex2")
EDGE_WEIGHT_KEYS = ("weight", "w", "value", "cost", "edge_weight")

ZONE_VERTEX_KEYS = ("vertex", "vertex_id", "v", "id", "node", "name", "vertex_name")
ZONE_KEYS = ("zone", "zone_id", "region", "partition", "area", "district", "region_id")

SEED_VERTEX_KEYS = ("vertex", "vertex_id", "v", "id", "node", "name", "seed", "vertex_name")
SEED_LABEL_KEYS = ("label", "class", "category", "kind", "seed_class", "class_label", "tag")

QUERY_ID_KEYS = ("id", "query_id", "qid", "name", "key")
QUERY_START_A_KEYS = ("start_a", "start_left", "left_start", "a", "start1", "start_1", "origin", "start")
QUERY_START_B_KEYS = ("start_b", "start_right", "right_start", "b", "start2", "start_2", "target", "destination")
QUERY_MEETING_KEYS = ("meeting_deadline", "meeting_steps", "meeting_limit", "meet_deadline",
                      "encounter_deadline", "encounter_steps", "meeting_horizon", "meet_steps",
                      "meet_within", "meeting_within")
QUERY_ABSORPTION_KEYS = ("absorption_deadline", "absorption_steps", "absorption_limit",
                         "absorb_deadline", "absorb_steps", "absorb_within",
                         "absorption_horizon", "terminal_deadline", "terminal_steps")
QUERY_GRAPH_VERSION_KEYS = ("graph_version", "graph", "graph_id", "graph_ref")
QUERY_PARTITION_VERSION_KEYS = ("partition_version", "partition", "partition_id", "partition_ref")
QUERY_SEED_VERSION_KEYS = ("seed_version", "seeds", "seed_set", "labels_version", "seed_id")


# --------------------------------------------------------------------------- #
# 基础读取
# --------------------------------------------------------------------------- #

def _reject_constant(value: str):
    raise EncounterSpecError(f"invalid JSON constant in input: {value}")


def read_json(path: Path) -> Any:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise EncounterSpecError(f"cannot read {path}: {exc}") from exc
    try:
        return json.loads(text, parse_constant=_reject_constant)
    except json.JSONDecodeError as exc:
        raise EncounterSpecError(f"invalid JSON in {path}: {exc}") from exc


def read_jsonl(path: Path) -> list[Any]:
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        raise EncounterSpecError(f"cannot read {path}: {exc}") from exc
    records = []
    for lineno, line in enumerate(lines, 1):
        line = line.strip()
        if not line:
            continue
        try:
            records.append(json.loads(line, parse_constant=_reject_constant))
        except json.JSONDecodeError as exc:
            raise EncounterSpecError(f"invalid JSONL in {path}:{lineno}: {exc}") from exc
    return records


def read_csv_records(path: Path) -> list[dict[str, str]]:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise EncounterSpecError(f"cannot read {path}: {exc}") from exc
    delimiter = "\t" if path.suffix.lower() in (".tsv", ".tab") else ","
    reader = csv.reader(io.StringIO(text), delimiter=delimiter)
    rows = [row for row in reader if any(cell.strip() for cell in row)]
    if not rows:
        return []
    header = [cell.strip().lstrip("﻿") for cell in rows[0]]
    if all(_looks_number(cell) for cell in header) and len(header) in (2, 3):
        records = []
        for row in rows:
            rec = {"u": row[0].strip(), "v": row[1].strip()}
            if len(row) >= 3:
                rec["w"] = row[2].strip()
            records.append(rec)
        return records
    records = []
    for row in rows[1:]:
        if len(row) != len(header):
            raise EncounterSpecError(f"CSV {path}: row has {len(row)} fields, header {len(header)}")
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
    if suffix in (".jsonl", ".ndjson"):
        return read_jsonl(path)
    if suffix in (".csv", ".tsv", ".tab"):
        return read_csv_records(path)
    data = read_json(path)
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        return [data]
    raise EncounterSpecError(f"unsupported shard file content in {path}")


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


# --------------------------------------------------------------------------- #
# 记录解析
# --------------------------------------------------------------------------- #

def _pick(mapping: Mapping[str, Any], keys: Sequence[str], role: str):
    for key in keys:
        if key in mapping and mapping[key] is not None:
            return mapping[key]
    raise EncounterSpecError(f"missing {role} field; accepted keys include {list(keys)}")


def _as_key(value: Any, what: str = "identifier") -> Any:
    if isinstance(value, bool) or value is None:
        raise EncounterSpecError(f"{what} must be a string or integer identifier")
    if isinstance(value, (str, int)):
        return value
    raise EncounterSpecError(f"{what} must be a string or integer, got {type(value).__name__}")


def parse_edge_record(record: Any) -> EdgeRecord:
    if isinstance(record, EdgeRecord):
        return record
    if isinstance(record, (list, tuple)):
        if len(record) in (2, 3):
            weight = float(record[2]) if len(record) == 3 else 1.0
            return EdgeRecord(_as_key(record[0]), _as_key(record[1]), weight)
        raise EncounterSpecError(f"edge tuple must have 2 or 3 fields, got {record!r}")
    if not isinstance(record, Mapping):
        raise EncounterSpecError(f"cannot parse edge record: {record!r}")
    left = _as_key(_pick(record, EDGE_LEFT_KEYS, "edge endpoint"))
    right = _as_key(_pick(record, EDGE_RIGHT_KEYS, "edge endpoint"))
    weight = 1.0
    for key in EDGE_WEIGHT_KEYS:
        if key in record and record[key] is not None:
            weight = float(record[key])
            break
    return EdgeRecord(left, right, weight)


def parse_graph_file(path: Path) -> tuple[list[EdgeRecord], list[Any], dict[Any, Any]]:
    """解析图分片：返回 (边, 显式顶点, 分片内附带的顶点->区标注)。"""
    records = read_records(path)
    edges: list[EdgeRecord] = []
    vertices: list[Any] = []
    inline_zone: dict[Any, Any] = {}
    for record in records:
        if isinstance(record, Mapping) and any(k in record for k in ("edges", "links")):
            for item in record.get("edges", []) or []:
                edges.append(parse_edge_record(item))
            for item in record.get("links", []) or []:
                edges.append(parse_edge_record(item))
            # 顶点条目既可为裸标识，也可为 {"id": ..., "zone": ...}，与
            # task-style 图分片保持兼容；分区若单独提供则以分区为准。
            for v in record.get("vertices", []) or record.get("nodes", []) or []:
                if isinstance(v, Mapping):
                    key = _as_key(_pick(v, ("id", "name", "vertex"), "vertex"), "vertex")
                    zone = v.get("zone", v.get("region"))
                    if zone is not None:
                        inline_zone[key] = _as_key(zone, "zone")
                else:
                    key = _as_key(v, "vertex")
                vertices.append(key)

        elif isinstance(record, (list, tuple)):
            edges.append(parse_edge_record(record))
        elif isinstance(record, Mapping) and any(k in record for k in EDGE_LEFT_KEYS + EDGE_RIGHT_KEYS):
            edges.append(parse_edge_record(record))
        elif isinstance(record, Mapping):
            # 邻接映射 {v: {u: w}} 或 {v: [[u, w], ...]}。
            expanded = False
            for left, neighbours in record.items():
                if isinstance(neighbours, Mapping):
                    for right, weight in neighbours.items():
                        edges.append(EdgeRecord(_as_key(left), _as_key(right), float(weight)))
                    expanded = True
                elif isinstance(neighbours, list):
                    for item in neighbours:
                        if isinstance(item, (list, tuple)) and len(item) in (2, 3):
                            edges.append(parse_edge_record([left, *item]))
                            expanded = True
            if not expanded:
                raise EncounterSpecError(f"unrecognized graph shard record in {path}: {record!r}")
        else:
            raise EncounterSpecError(f"unrecognized graph shard record in {path}: {record!r}")
    return edges, vertices, inline_zone


def parse_partition_file(path: Path) -> tuple[dict[Any, Any], list[Any]]:
    records = read_records(path)
    assignment: dict[Any, Any] = {}
    order: list[Any] = []

    def add(vertex, zone):
        vertex, zone = _as_key(vertex, "partition vertex"), _as_key(zone, "zone")
        if vertex in assignment and assignment[vertex] != zone:
            raise EncounterSpecError(
                f"conflicting partition assignment for vertex {vertex!r}: "
                f"{assignment[vertex]!r} vs {zone!r} in {path}")
        assignment[vertex] = zone
        if zone not in order:
            order.append(zone)

    for record in records:
        if isinstance(record, Mapping) and any(k in record for k in ZONE_VERTEX_KEYS) and any(
                k in record for k in ZONE_KEYS):
            add(record[_pick_key(record, ZONE_VERTEX_KEYS)], record[_pick_key(record, ZONE_KEYS)])
        elif isinstance(record, (list, tuple)) and len(record) == 2:
            add(record[0], record[1])
        elif isinstance(record, Mapping):
            if "zones" in record and isinstance(record["zones"], list):
                for zone_rec in record["zones"]:
                    zone = _pick(zone_rec, ZONE_KEYS + ("id", "name"), "zone id")
                    for vertex in zone_rec.get("vertices", []) or zone_rec.get("members", []) or []:
                        add(vertex, zone)
                continue
            payload = record
            for wrap in ("assignments", "mapping", "partition_map", "partition"):
                if wrap in record and isinstance(record[wrap], Mapping):
                    payload = record[wrap]
                    break
            for key, value in payload.items():
                if isinstance(value, (list, tuple)):
                    for vertex in value:
                        add(vertex, key)
                elif isinstance(value, (str, int)) and not isinstance(value, bool):
                    add(key, value)
        else:
            raise EncounterSpecError(f"unrecognized partition shard record in {path}: {record!r}")
    return assignment, order


def _pick_key(mapping: Mapping[str, Any], keys: Sequence[str]) -> str:
    for key in keys:
        if key in mapping and mapping[key] is not None:
            return key
    raise EncounterSpecError(f"missing field; accepted keys include {list(keys)}")


def parse_seed_file(path: Path) -> dict[Any, Any]:
    records = read_records(path)
    seeds: dict[Any, Any] = {}
    for record in records:
        if isinstance(record, Mapping) and "seeds" in record and isinstance(record["seeds"], list):
            for item in record["seeds"]:
                if isinstance(item, Mapping):
                    seeds[_as_key(item[_pick_key(item, SEED_VERTEX_KEYS)], "seed vertex")] = \
                        _as_key(item[_pick_key(item, SEED_LABEL_KEYS)], "seed label")
                elif isinstance(item, (list, tuple)) and len(item) == 2:
                    seeds[_as_key(item[0], "seed vertex")] = _as_key(item[1], "seed label")
            continue
        if isinstance(record, Mapping) and any(k in record for k in SEED_VERTEX_KEYS) and any(
                k in record for k in SEED_LABEL_KEYS):
            seeds[_as_key(record[_pick_key(record, SEED_VERTEX_KEYS)], "seed vertex")] = \
                _as_key(record[_pick_key(record, SEED_LABEL_KEYS)], "seed label")
        elif isinstance(record, (list, tuple)) and len(record) == 2:
            seeds[_as_key(record[0], "seed vertex")] = _as_key(record[1], "seed label")
        elif isinstance(record, Mapping):
            for key, value in record.items():
                if isinstance(value, (list, tuple)):
                    for vertex in value:
                        seeds[_as_key(vertex, "seed vertex")] = _as_key(key, "seed label")
                elif isinstance(value, (str, int)) and not isinstance(value, bool):
                    seeds[_as_key(key, "seed vertex")] = _as_key(value, "seed label")
        else:
            raise EncounterSpecError(f"unrecognized seed shard record in {path}: {record!r}")
    return seeds


# --------------------------------------------------------------------------- #
# 查询规范化
# --------------------------------------------------------------------------- #

def _first(mapping: Mapping[str, Any], keys: Sequence[str]):
    for key in keys:
        if key in mapping and mapping[key] is not None:
            return mapping[key]
    return None


def build_query(raw: Mapping[str, Any], index: int, *, default_gv, default_pv, default_sv) -> EncounterQuery:
    qid = f"q-{index:03d}"
    found = _first(raw, QUERY_ID_KEYS)
    if isinstance(found, (str, int)) and not isinstance(found, bool):
        qid = str(found)

    start_a = _first(raw, QUERY_START_A_KEYS)
    start_b = _first(raw, QUERY_START_B_KEYS)
    if start_a is None or start_b is None:
        raise EncounterSpecError(f"query {qid}: both start vertices are required")
    start_a = _as_key(start_a, "start_a")
    start_b = _as_key(start_b, "start_b")

    meeting_raw = _first(raw, QUERY_MEETING_KEYS)
    absorption_raw = _first(raw, QUERY_ABSORPTION_KEYS)
    if meeting_raw is None:
        raise EncounterSpecError(f"query {qid}: missing meeting deadline")
    if absorption_raw is None:
        raise EncounterSpecError(f"query {qid}: missing absorption deadline")

    def as_int(value, what):
        if isinstance(value, bool):
            raise EncounterSpecError(f"query {qid}: {what} must be an integer")
        if isinstance(value, int):
            return value
        if isinstance(value, float) and value.is_integer():
            return int(value)
        raise EncounterSpecError(f"query {qid}: {what} must be a non-negative integer")

    meeting = as_int(meeting_raw, "meeting_deadline")
    absorption = as_int(absorption_raw, "absorption_deadline")

    gv = str(_first(raw, QUERY_GRAPH_VERSION_KEYS)) if _first(raw, QUERY_GRAPH_VERSION_KEYS) is not None else default_gv
    pv = str(_first(raw, QUERY_PARTITION_VERSION_KEYS)) if _first(raw, QUERY_PARTITION_VERSION_KEYS) is not None else default_pv
    sv = str(_first(raw, QUERY_SEED_VERSION_KEYS)) if _first(raw, QUERY_SEED_VERSION_KEYS) is not None else default_sv

    return EncounterQuery(
        id=qid, start_a=start_a, start_b=start_b,
        meeting_deadline=meeting, absorption_deadline=absorption,
        graph_version=gv, partition_version=pv, seed_version=sv, raw=dict(raw),
    )


def _safe_build(raw, index, *, default_gv, default_pv, default_sv):
    fallback = f"q-{index:03d}"
    try:
        return build_query(raw, index, default_gv=default_gv, default_pv=default_pv, default_sv=default_sv)
    except EncounterSpecError as exc:
        qid = _first(raw, QUERY_ID_KEYS) if isinstance(raw, Mapping) else None
        if isinstance(qid, (str, int)) and not isinstance(qid, bool):
            fallback = str(qid)
        return QueryLoadFailure(query_id=fallback, message=f"{type(exc).__name__}: {exc}")


def parse_query_records(records, *, default_gv, default_pv, default_sv):
    queries = []
    for index, record in enumerate(records):
        if isinstance(record, (EncounterQuery, QueryLoadFailure)):
            queries.append(record)
            continue
        if not isinstance(record, Mapping):
            queries.append(QueryLoadFailure(query_id=f"q-{index:03d}",
                                            message="query record must be an object"))
            continue
        if "queries" in record and isinstance(record["queries"], list) and len(record) <= 3:
            for sub in record["queries"]:
                if isinstance(sub, Mapping):
                    queries.append(_safe_build(sub, len(queries), default_gv=default_gv,
                                               default_pv=default_pv, default_sv=default_sv))
                else:
                    queries.append(QueryLoadFailure(
                        query_id=f"q-{len(queries):03d}",
                        message="nested query record must be an object"))
            continue
        queries.append(_safe_build(record, index, default_gv=default_gv,
                                   default_pv=default_pv, default_sv=default_sv))
    return tuple(queries)


# --------------------------------------------------------------------------- #
# 清单与版本装载
# --------------------------------------------------------------------------- #

def _shard_specs(value, base: Path = Path(".")) -> list[dict[str, Any]]:
    if value is None:
        return []
    if isinstance(value, (str, Path)):
        return [{"path": Path(value), "sha256": None}]
    if isinstance(value, Mapping):
        path = value.get("path") or value.get("file") or value.get("name")
        if path is None and "shards" not in value:
            raise EncounterSpecError(f"shard declaration missing path: {value!r}")
        if path is None:
            return _shard_specs(value["shards"], base)
        return [{"path": Path(str(path)),
                 "sha256": value.get("sha256") or value.get("hash")}]
    if isinstance(value, list):
        out = []
        for item in value:
            out.extend(_shard_specs(item, base))
        return out
    raise EncounterSpecError(f"unsupported shard declaration: {value!r}")


def _resolve(path: Path, base: Path) -> Path:
    return path if path.is_absolute() else base / path


def _version_map(manifest: Mapping[str, Any], kind: str) -> tuple[dict[str, list[dict]], Any]:
    plural = f"{kind}_shards"
    versioned = f"{kind}_versions"
    alt = {"graph": "graphs", "partition": "partitions", "seed": "seeds"}.get(kind)
    default = manifest.get(f"{kind}_version")
    versions: dict[str, list[dict]] = {}
    block = manifest.get(versioned) or (manifest.get(alt) if alt and isinstance(manifest.get(alt), Mapping) else None)
    if isinstance(block, Mapping):
        for version, declaration in block.items():
            if isinstance(declaration, Mapping) and "shards" in declaration:
                specs = _shard_specs(declaration["shards"])
                digest = declaration.get("sha256")
                if digest and len(specs) == 1 and not specs[0]["sha256"]:
                    specs[0]["sha256"] = digest
            else:
                specs = _shard_specs(declaration)
            versions[str(version)] = specs
    elif manifest.get(plural) is not None:
        versions[str(default or "main")] = _shard_specs(manifest[plural])
        if default is None:
            default = "main"
    return versions, default


def _collect_queries(spec, base: Path) -> list[Any]:
    if spec is None:
        return []
    if isinstance(spec, Mapping) and "queries" in spec and not isinstance(spec["queries"], str):
        spec = spec["queries"]
    if isinstance(spec, list):
        records = []
        for item in spec:
            if isinstance(item, (str, Path)):
                records.extend(read_records(_resolve(Path(str(item)), base)))
            elif isinstance(item, Mapping) and ("path" in item or "file" in item):
                records.extend(read_records(_resolve(Path(str(item["path"] or item["file"])), base)))
            else:
                records.append(item)
        return records
    if isinstance(spec, (str, Path)):
        return read_records(_resolve(Path(str(spec)), base))
    if isinstance(spec, Mapping):
        return [spec]
    raise EncounterSpecError(f"unsupported queries declaration: {type(spec).__name__}")


def _load_version(kind: str, version: str, specs, base: Path, loader):
    definition = []
    if kind == "graph":
        edges, vertices = [], []
        inline_assignment: dict[Any, Any] = {}
        for spec in specs:
            path = _resolve(spec["path"], base)
            if not path.is_file():
                raise BundleIncomplete([str(path)])
            if spec["sha256"] and sha256_of(path).lower() != str(spec["sha256"]).lower():
                raise EncounterSpecError(f"sha256 mismatch for graph shard {path}")
            file_edges, file_vertices, inline_zone = loader(path)
            edges.extend(file_edges)
            for vertex in file_vertices:
                if vertex not in vertices:
                    vertices.append(vertex)
            for vertex, zone in inline_zone.items():
                if vertex in inline_assignment and inline_assignment[vertex] != zone:
                    raise EncounterSpecError(
                        f"graph shard {path}: conflicting inline zone for vertex {vertex!r}")
                inline_assignment[vertex] = zone
            definition.append(str(path))
        for edge in edges:
            for endpoint in (edge.left, edge.right):
                if endpoint not in vertices:
                    vertices.append(endpoint)
        # 图分片内的 "zone" 标注仅当没有独立分区声明时作为备用分区，
        # 它不参与图转移语义；用 object.__setattr__ 附加到不可变快照。
        graph_data = GraphData(version=version, vertices=tuple(vertices), edges=tuple(edges),
                               source_files=tuple(definition))
        object.__setattr__(graph_data, "inline_zone", MappingProxyType(dict(inline_assignment)))
        return graph_data
    if kind == "partition":
        assignment: dict[Any, Any] = {}
        order: list[Any] = []
        for spec in specs:
            path = _resolve(spec["path"], base)
            if not path.is_file():
                raise BundleIncomplete([str(path)])
            if spec["sha256"] and sha256_of(path).lower() != str(spec["sha256"]).lower():
                raise EncounterSpecError(f"sha256 mismatch for partition shard {path}")
            part_assignment, part_order = loader(path)
            for vertex, zone in part_assignment.items():
                if vertex in assignment and assignment[vertex] != zone:
                    raise EncounterSpecError(
                        f"partition version {version!r}: conflicting zone for vertex {vertex!r}")
                assignment[vertex] = zone
            for zone in part_order:
                if zone not in order:
                    order.append(zone)
            definition.append(str(path))
        return PartitionData(version=version, vertex_zone=assignment, zones=tuple(order),
                             source_files=tuple(definition))
    seeds: dict[Any, Any] = {}
    for spec in specs:
        path = _resolve(spec["path"], base)
        if not path.is_file():
            raise BundleIncomplete([str(path)])
        if spec["sha256"] and sha256_of(path).lower() != str(spec["sha256"]).lower():
            raise EncounterSpecError(f"sha256 mismatch for seed shard {path}")
        for vertex, label in loader(path).items():
            if vertex in seeds and seeds[vertex] != label:
                raise EncounterSpecError(
                    f"seed version {version!r}: conflicting label for vertex {vertex!r}")
            seeds[vertex] = label
        definition.append(str(path))
    return SeedData(version=version, seeds=seeds, source_files=tuple(definition))


_LOADERS = {"graph": parse_graph_file, "partition": parse_partition_file, "seed": parse_seed_file}


def load_bundle(root) -> Bundle:
    """装载一个批次目录或清单文件；声明分片不齐备时抛 :class:`BundleIncomplete`。"""
    root_path = Path(root).expanduser().resolve()
    explicit = None
    if root_path.is_file():
        explicit = root_path
        root_path = root_path.parent
    if not root_path.is_dir():
        raise EncounterSpecError(f"bundle directory does not exist: {root_path}")

    manifest_path = explicit or next(
        (root_path / name for name in MANIFEST_NAMES if (root_path / name).is_file()), None)
    if manifest_path is None:
        candidates = [p for p in sorted(root_path.glob("*manifest*.json")) if not p.name.startswith(".")]
        if len(candidates) == 1:
            manifest_path = candidates[0]
        elif candidates:
            raise EncounterSpecError(f"multiple manifest files in {root_path}: {[p.name for p in candidates]}")
    if manifest_path is None:
        raise EncounterSpecError(f"no manifest found under {root_path}")

    manifest = read_json(manifest_path)
    if not isinstance(manifest, Mapping):
        raise EncounterSpecError(f"manifest must be a JSON object: {manifest_path}")
    base = manifest_path.parent

    graph_versions, default_gv = _version_map(manifest, "graph")
    partition_versions, default_pv = _version_map(manifest, "partition")
    seed_versions, default_sv = _version_map(manifest, "seed")
    if not graph_versions or not seed_versions:
        raise EncounterSpecError(
            f"{manifest_path} must declare graph and seed shards")

    missing: list[str] = []
    for versions in (graph_versions, partition_versions, seed_versions):
        for specs in versions.values():
            for spec in specs:
                if not _resolve(spec["path"], base).is_file():
                    missing.append(str(_resolve(spec["path"], base)))
    if missing:
        raise BundleIncomplete(missing, {"manifest": str(manifest_path)})

    graphs = {v: _load_version("graph", v, s, base, _LOADERS["graph"]) for v, s in graph_versions.items()}
    if partition_versions:
        partitions = {v: _load_version("partition", v, s, base, _LOADERS["partition"])
                      for v, s in partition_versions.items()}
    else:
        # 没有分区分片时，退回图分片内附带的 zone 标注（若齐全）。
        partitions = {}
        for version, graph_data in graphs.items():
            zones = getattr(graph_data, "inline_zone", {})
            if not zones:
                continue
            partitions[f"inline-zone-{version}"] = PartitionData(
                version=f"inline-zone-{version}", vertex_zone=dict(zones),
                zones=tuple(sorted({str(z) for z in zones.values()})))
    seeds = {v: _load_version("seed", v, s, base, _LOADERS["seed"]) for v, s in seed_versions.items()}

    query_records = _collect_queries(
        manifest.get("queries", manifest.get("query_file", manifest.get("query_shards")), ), base)
    if default_pv is None and len(partitions) == 1:
        # 没有分区分片声明时，内联 zone 分区是唯一版本，作为默认。
        default_pv = next(iter(partitions))
    queries = parse_query_records(query_records, default_gv=default_gv, default_pv=default_pv,
                                  default_sv=default_sv)
    return Bundle(root=str(root_path), graph_versions=graphs, partition_versions=partitions,
                  seed_versions=seeds, queries=queries, manifest=dict(manifest),
                  declaration_source=f"manifest:{manifest_path.name}")


def bundle_from_request(request: Mapping[str, Any]) -> Bundle:
    """从内联请求对象构造 :class:`Bundle`（stdin / API 用）。

    形如::

        {"graph": {"vertices": [...], "edges": [[u, v, w], ...]},
         "partition": {"S": ["v0"], "A": ["v1"]},
         "seeds": {"s0": "X", "s1": "Y"},
         "queries": [{"start_a": "v0", "start_b": "v1", ...}]}
    """
    graphs: dict[str, GraphData] = {}
    partitions: dict[str, PartitionData] = {}
    seeds: dict[str, SeedData] = {}

    def build_graph(version, spec):
        edges = [parse_edge_record(item) for item in (spec.get("edges") or spec.get("links") or [])]
        vertices = [item.get("id") if isinstance(item, Mapping) else _as_key(item)
                    for item in (spec.get("vertices") or spec.get("nodes") or [])]
        for edge in edges:
            for endpoint in (edge.left, edge.right):
                if endpoint not in vertices:
                    vertices.append(endpoint)
        return GraphData(version=version, vertices=tuple(vertices), edges=tuple(edges))

    def build_partition(version, spec):
        assignment: dict[Any, Any] = {}
        order: list[Any] = []
        if "zones" in spec and isinstance(spec["zones"], list):
            for zone_rec in spec["zones"]:
                zone = _pick(zone_rec, ZONE_KEYS + ("id", "name"), "zone id")
                for vertex in zone_rec.get("vertices", []) or []:
                    assignment[_as_key(vertex, "partition vertex")] = _as_key(zone, "zone")
                    if zone not in order:
                        order.append(zone)
        else:
            for key, value in spec.items():
                if isinstance(value, (list, tuple)):
                    for vertex in value:
                        assignment[_as_key(vertex, "partition vertex")] = _as_key(key, "zone")
                    if key not in order:
                        order.append(key)
                elif isinstance(value, (str, int)) and not isinstance(value, bool):
                    assignment[_as_key(key, "partition vertex")] = _as_key(value, "zone")
                    if value not in order:
                        order.append(value)
        return PartitionData(version=version, vertex_zone=assignment, zones=tuple(order))

    def build_seeds(version, spec):
        if isinstance(spec, Mapping) and "seeds" in spec and isinstance(spec["seeds"], list):
            mapping = {}
            for item in spec["seeds"]:
                if isinstance(item, (list, tuple)) and len(item) == 2:
                    mapping[_as_key(item[0], "seed vertex")] = _as_key(item[1], "seed label")
                elif isinstance(item, Mapping):
                    mapping[_as_key(_pick(item, SEED_VERTEX_KEYS, "seed vertex"), "seed vertex")] = \
                        _as_key(_pick(item, SEED_LABEL_KEYS, "seed label"), "seed label")
            return SeedData(version=version, seeds=mapping)
        mapping = {}
        for key, value in spec.items():
            if isinstance(value, (list, tuple)):
                for vertex in value:
                    mapping[_as_key(vertex, "seed vertex")] = _as_key(key, "seed label")
            elif isinstance(value, (str, int)) and not isinstance(value, bool):
                # {vertex: label}
                mapping[_as_key(key, "seed vertex")] = _as_key(value, "seed label")
        return SeedData(version=version, seeds=mapping)

    if isinstance(request.get("graph_versions"), Mapping):
        for version, spec in request["graph_versions"].items():
            graphs[str(version)] = build_graph(str(version), spec)
    elif isinstance(request.get("graph"), Mapping):
        gv = str(request.get("graph_version") or "inline-graph")
        graphs[gv] = build_graph(gv, request["graph"])
    else:
        raise EncounterSpecError("request must contain 'graph' or 'graph_versions'")

    if isinstance(request.get("partition_versions"), Mapping):
        for version, spec in request["partition_versions"].items():
            partitions[str(version)] = build_partition(str(version), spec)
    elif isinstance(request.get("partition"), Mapping):
        pv = str(request.get("partition_version") or "inline-partition")
        partitions[pv] = build_partition(pv, request["partition"])
    else:
        raise EncounterSpecError("request must contain 'partition' or 'partition_versions'")

    if isinstance(request.get("seed_versions"), Mapping):
        for version, spec in request["seed_versions"].items():
            seeds[str(version)] = build_seeds(str(version), spec)
    elif request.get("seeds") is not None:
        sv = str(request.get("seed_version") or "inline-seeds")
        seeds[sv] = build_seeds(sv, request["seeds"])
    else:
        raise EncounterSpecError("request must contain 'seeds' or 'seed_versions'")

    raw_queries = request.get("queries")
    if not isinstance(raw_queries, list):
        raise EncounterSpecError("request must contain a 'queries' list")
    default_gv = str(request.get("graph_version") or next(iter(graphs)))
    default_pv = str(request.get("partition_version") or next(iter(partitions)))
    default_sv = str(request.get("seed_version") or next(iter(seeds)))
    queries = parse_query_records(raw_queries, default_gv=default_gv, default_pv=default_pv,
                                  default_sv=default_sv)
    return Bundle(root="<inline-request>", graph_versions=graphs, partition_versions=partitions,
                  seed_versions=seeds, queries=queries, manifest=dict(request),
                  declaration_source="inline-request")
