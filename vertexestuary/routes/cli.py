"""``python3 -B -m vertexestuary.routes`` 命令行入口。

用法示例::

    python3 -B -m vertexestuary.routes --bundle ./route_bundle --output results.json
    python3 -B -m vertexestuary.routes <bundle_dir_or_manifest> -o results.json
    python3 -B -m vertexestuary.routes --stdin < request.json
    python3 -B -m vertexestuary.routes --selfcheck

不带任何参数时，按常见位置自动发现批次目录（环境变量
``ROUTE_BUNDLE`` / ``ROUTE_INPUT`` / ``ROUTE_DATA`` 优先），结果 JSON
同时写入 ``--output``（或 ``$ROUTE_OUTPUT``，默认 ``./route_results.json``）
并打印到标准输出。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any, Sequence

from .bundle_io import bundle_from_request, load_bundle
from .engine import solve_bundle
from .model import BundleIncomplete, RouteSpecError
from .selfcheck import run_selfcheck

SCHEMA_RESULTS = "vertexestuary.route-results/v1"

_BUNDLE_DIR_CANDIDATES = (
    "route_bundle", "bundle", "route_input", "input", "inputs",
    "route_data", "data", "task", "tasks", "route_queries", "shards",
    "route-bundle", "route_batch",
)
_MANIFEST_MARKERS = ("manifest.json", "bundle.json", "route_manifest.json", "index.json", "task.json")


def _workspace_bases() -> list[Path]:
    bases: list[Path] = []
    for env_name in ("ROUTE_WORKSPACE", "WORKSPACE"):
        value = os.environ.get(env_name)
        if value:
            bases.append(Path(value).expanduser())
    bases.append(Path.cwd())
    bases.append(Path("/workspace"))
    try:
        bases.append(Path(__file__).resolve().parents[2])  # /workspace
    except IndexError:
        pass
    seen: set[str] = set()
    unique: list[Path] = []
    for base in bases:
        try:
            resolved = base.resolve()
        except OSError:
            continue
        key = str(resolved)
        if key not in seen and resolved.is_dir():
            seen.add(key)
            unique.append(resolved)
    return unique


def _deep_find_bundle(base: Path, max_depth: int = 3) -> Path | None:
    """在 base 下有限深度寻找含清单或 queries 文件的批次目录。"""
    skip = {".git", "__pycache__", ".pytest_cache", "node_modules", ".venv", "venv"}
    base = base.resolve()
    root_depth = len(base.parts)
    for current, dirnames, filenames in os.walk(base):
        cur = Path(current)
        depth = len(cur.parts) - root_depth
        dirnames[:] = [d for d in dirnames if d not in skip and not d.startswith(".")]
        if depth > max_depth:
            dirnames[:] = []
            continue
        for marker in _MANIFEST_MARKERS:
            if marker in filenames:
                return cur
        if "queries.json" in filenames or "queries.jsonl" in filenames:
            return cur
        for name in filenames:
            if not name.startswith(".") and "manifest" in name.lower() and name.endswith(".json"):
                return cur
    return None


def find_bundle_path() -> Path | None:
    """在环境变量、当前目录与 /workspace 下寻找声明齐全的批次。"""
    for env_name in ("ROUTE_BUNDLE", "ROUTE_INPUT", "ROUTE_DATA", "ROUTE_BUNDLE_DIR"):
        value = os.environ.get(env_name)
        if value:
            path = Path(value).expanduser()
            if path.exists():
                return path.resolve()

    for base in _workspace_bases():
        # 基目录本身就是清单/批次。
        if any((base / marker).is_file() for marker in _MANIFEST_MARKERS):
            return base
        if (base / "queries.json").is_file() or (base / "queries.jsonl").is_file():
            return base
        for name in _BUNDLE_DIR_CANDIDATES:
            candidate = base / name
            if candidate.is_dir():
                if any((candidate / marker).is_file() for marker in _MANIFEST_MARKERS):
                    return candidate
                if (candidate / "queries.json").is_file() or (candidate / "queries.jsonl").is_file():
                    return candidate
        # 深度 2 内唯一的 *manifest*.json 所在目录。
        for manifest in base.glob("*/*manifest*.json"):
            return manifest.parent
        found = _deep_find_bundle(base, max_depth=3)
        if found is not None:
            return found
    return None


def _looks_like_inline_request(data: dict[str, Any]) -> bool:
    """区分内联请求对象与清单文件：请求的图版本值直接含 edges/vertices。"""
    if not isinstance(data.get("queries"), list):
        return False
    if isinstance(data.get("graph"), Mapping):
        return any(k in data["graph"] for k in ("edges", "links", "vertices", "nodes"))
    gv = data.get("graph_versions")
    if isinstance(gv, Mapping) and gv:
        sample = next(iter(gv.values()))
        return isinstance(sample, Mapping) and any(
            k in sample for k in ("edges", "links", "vertices", "nodes")
        )
    return False


def build_envelope(bundle: Any, results: Sequence[Any], *, status: str = "complete") -> dict[str, Any]:
    ok = sum(1 for r in results if r.status == "ok")
    unestimable = sum(1 for r in results if r.status == "unestimable")
    errors = sum(1 for r in results if r.status == "error")
    return {
        "schema": SCHEMA_RESULTS,
        "status": status,
        "declaration_source": getattr(bundle, "declaration_source", None),
        "bundle": {
            "root": getattr(bundle, "root", None),
            "graph_versions": sorted(getattr(bundle, "graph_versions", {}).keys()),
            "partition_versions": sorted(getattr(bundle, "partition_versions", {}).keys()),
            "query_count": len(getattr(bundle, "queries", ())),
            "manifest_graph_version": bundle.manifest.get("graph_version") if getattr(bundle, "manifest", None) else None,
            "manifest_partition_version": bundle.manifest.get("partition_version") if getattr(bundle, "manifest", None) else None,
        },
        "summary": {
            "queries": len(results),
            "estimable": ok,
            "unestimable": unestimable,
            "error": errors,
        },
        "results": [r.to_dict() for r in results],
    }


def incomplete_envelope(exc: BundleIncomplete, source: str | None = None) -> dict[str, Any]:
    return {
        "schema": SCHEMA_RESULTS,
        "status": "incomplete",
        "deliverable": False,
        "declaration_source": source,
        "missing_shards": list(exc.missing),
        "declared": exc.declared,
        "message": str(exc),
        "results": [],
    }


def _write_output(envelope: dict[str, Any], output: Path | None, quiet: bool) -> int:
    text = json.dumps(envelope, ensure_ascii=False, indent=2, allow_nan=False, default=str)
    target = output
    if target is None and os.environ.get("ROUTE_OUTPUT"):
        target = Path(os.environ["ROUTE_OUTPUT"]).expanduser()
    write_ok = True
    if target is not None:
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text + "\n", encoding="utf-8")
        except OSError as exc:
            write_ok = False
            print(f"warning: cannot write results to {target}: {exc}; falling back to stdout",
                  file=sys.stderr)
    # 即使指定了 --quiet，文件落盘失败时也把结果送到 stdout，避免交付丢失。
    if not quiet or not write_ok:
        sys.stdout.write(text + "\n")
    return 0


def run_request_object(request: Mapping[str, Any], output: Path | None, quiet: bool) -> int:
    bundle = bundle_from_request(request)
    results = solve_bundle(bundle)
    envelope = build_envelope(bundle, results)
    return _write_output(envelope, output, quiet)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="vertexestuary.routes",
        description="在分片带权图上批量求解区路线首次返回质量（完成/偏离/停滞/超时）。",
    )
    parser.add_argument("input", nargs="?",
                        help="批次目录、清单文件、内联请求 JSON 文件，或 '-' 从标准输入读取")
    parser.add_argument("-b", "--bundle", "--input", "--data-dir", dest="bundle",
                        help="批次目录或清单文件（等价于位置参数 input）")
    parser.add_argument("-o", "--output", "--result", dest="output",
                        help="结果 JSON 输出路径（默认同时打印 stdout；也可用 ROUTE_OUTPUT）")
    parser.add_argument("--stdin", action="store_true",
                        help="从标准输入读取内联请求 JSON")
    parser.add_argument("--selfcheck", action="store_true",
                        help="运行内置稀疏/稠密一致性自检后退出")
    parser.add_argument("--quiet", action="store_true",
                        help="不向 stdout 打印结果 JSON（仍写 --output）")
    args = parser.parse_args(argv)

    if args.selfcheck:
        info = run_selfcheck()
        print(json.dumps({"selfcheck": "ok", **info}, ensure_ascii=False, indent=2))
        return 0

    output = Path(args.output).expanduser() if args.output else None
    source = args.bundle or args.input

    if args.stdin or source == "-":
        try:
            request = json.loads(sys.stdin.read())
        except json.JSONDecodeError as exc:
            print(json.dumps({"schema": SCHEMA_RESULTS, "status": "error",
                               "message": f"invalid stdin JSON: {exc}"}, ensure_ascii=False),
                  file=sys.stderr)
            return 1
        return run_request_object(request, output, args.quiet)

    if source is None:
        source_path = find_bundle_path()
        if source_path is None:
            parser.error(
                "no bundle given and no bundle auto-discovered; pass a bundle directory/"
                "manifest, use --stdin, or set ROUTE_BUNDLE"
            )
        source = str(source_path)

    source_path = Path(source).expanduser()
    if not source_path.exists():
        envelope = {"schema": SCHEMA_RESULTS, "status": "error",
                    "message": f"input path does not exist: {source_path}", "results": []}
        _write_output(envelope, output, args.quiet)
        return 1

    # 单个 JSON 文件可能是内联请求，也可能是清单/查询文件。
    if source_path.is_file() and source_path.suffix.lower() == ".json":
        try:
            data = json.loads(source_path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as exc:
            envelope = {"schema": SCHEMA_RESULTS, "status": "error",
                        "message": f"cannot read input JSON: {exc}", "results": []}
            _write_output(envelope, output, args.quiet)
            return 1
        if isinstance(data, dict) and _looks_like_inline_request(data):
            return run_request_object(data, output, args.quiet)

    try:
        bundle = load_bundle(source_path)
    except BundleIncomplete as exc:
        envelope = incomplete_envelope(exc, source=str(source_path))
        _write_output(envelope, output, args.quiet)
        return 0  # 不齐备是一种可核对的交付状态，而非程序崩溃
    except RouteSpecError as exc:
        envelope = {"schema": SCHEMA_RESULTS, "status": "error",
                    "message": f"{type(exc).__name__}: {exc}", "results": []}
        _write_output(envelope, output, args.quiet)
        return 1

    results = solve_bundle(bundle)
    envelope = build_envelope(bundle, results)
    return _write_output(envelope, output, args.quiet)


if __name__ == "__main__":
    raise SystemExit(main())
