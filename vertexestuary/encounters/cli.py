"""``vertexestuary.encounters`` 命令行。

用法::

    python3 -B -m vertexestuary.encounters --bundle <批次目录|清单|请求.json|->
    python3 -B -m vertexestuary.encounters --selfcheck
    cat request.json | python3 -B -m vertexestuary.encounters --stdin
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .batch import solve_bundle
from .bundle_io import load_bundle, bundle_from_request
from .model import BundleIncomplete, EncounterSpecError

SCHEMA = "vertexestuary.encounter-results/v1"

_MANIFEST_MARKERS = ("manifest.json", "encounter_manifest.json", "bundle.json", "task.json", "index.json")


def build_envelope(bundle, results, status="complete"):
    ok = sum(1 for r in results if r.status == "ok")
    unestimable = sum(1 for r in results if r.status == "unestimable")
    errors = sum(1 for r in results if r.status == "error")
    return {
        "schema": SCHEMA,
        "status": status,
        "declaration_source": getattr(bundle, "declaration_source", None),
        "bundle": {
            "root": getattr(bundle, "root", None),
            "graph_versions": sorted(getattr(bundle, "graph_versions", {}).keys()),
            "partition_versions": sorted(getattr(bundle, "partition_versions", {}).keys()),
            "seed_versions": sorted(getattr(bundle, "seed_versions", {}).keys()),
            "query_count": len(getattr(bundle, "queries", ())),
        },
        "summary": {"queries": len(results), "estimable": ok,
                    "unestimable": unestimable, "error": errors},
        "results": [r.to_dict() for r in results],
    }


def incomplete_envelope(exc, source=None):
    return {
        "schema": SCHEMA,
        "status": "incomplete",
        "deliverable": False,
        "declaration_source": source,
        "missing_shards": list(exc.missing),
        "declared": exc.declared,
        "message": str(exc),
        "results": [],
    }


def _write(envelope, output, quiet=False):
    text = json.dumps(envelope, ensure_ascii=False, indent=2, allow_nan=False, default=str)
    written = True
    if output is not None:
        try:
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text(text + "\n", encoding="utf-8")
        except OSError as exc:
            written = False
            print(f"warning: cannot write {output}: {exc}", file=sys.stderr)
    # 没有落盘目标时绝不能静默丢弃结果；--quiet 仅在成功写文件时生效。
    if not quiet or not written or output is None:
        sys.stdout.write(text + "\n")
    return 0


def _looks_like_inline_request(data):
    if not isinstance(data, dict) or not isinstance(data.get("queries"), list):
        return False
    if isinstance(data.get("graph"), dict):
        return any(k in data["graph"] for k in ("edges", "links", "vertices", "nodes"))
    versions = data.get("graph_versions")
    if isinstance(versions, dict) and versions:
        sample = next(iter(versions.values()))
        return isinstance(sample, dict) and any(k in sample for k in ("edges", "links", "vertices", "nodes"))
    return False


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="vertexestuary.encounters")
    parser.add_argument("input", nargs="?", help="批次目录、清单文件、请求 JSON，或 '-' 读 stdin")
    parser.add_argument("-b", "--bundle", "--input", "--data-dir", dest="bundle")
    parser.add_argument("-o", "--output", "--result", dest="output")
    parser.add_argument("--stdin", action="store_true")
    parser.add_argument("--selfcheck", action="store_true")
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args(argv)

    if args.selfcheck:
        from .selfcheck import run_selfcheck
        info = run_selfcheck()
        print(json.dumps({"selfcheck": "ok", **info}, ensure_ascii=False, indent=2))
        return 0

    output = Path(args.output).expanduser() if args.output else None
    source = args.bundle or args.input

    if args.stdin or source == "-":
        try:
            request = json.loads(sys.stdin.read())
        except json.JSONDecodeError as exc:
            print(json.dumps({"schema": SCHEMA, "status": "error",
                               "message": f"invalid stdin JSON: {exc}"}))
            return 1
        bundle = bundle_from_request(request)
        return _write(build_envelope(bundle, solve_bundle(bundle)), output, args.quiet)

    if source is None:
        found = _discover()
        if found is None:
            parser.error("no bundle given and none auto-discovered; pass a bundle directory/"
                         "manifest, use --stdin, or set ENCOUNTER_BUNDLE")
        source = str(found)

    path = Path(source).expanduser()
    if not path.exists():
        print(json.dumps({"schema": SCHEMA, "status": "error",
                           "message": f"input path does not exist: {path}"}))
        return 1

    if path.is_file() and path.suffix.lower() == ".json":
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as exc:
            print(json.dumps({"schema": SCHEMA, "status": "error",
                               "message": f"cannot read input JSON: {exc}"}))
            return 1
        if _looks_like_inline_request(data):
            bundle = bundle_from_request(data)
            return _write(build_envelope(bundle, solve_bundle(bundle)), output, args.quiet)

    try:
        bundle = load_bundle(path)
    except BundleIncomplete as exc:
        return _write(incomplete_envelope(exc, source=str(path)), output, args.quiet)
    except EncounterSpecError as exc:
        print(json.dumps({"schema": SCHEMA, "status": "error",
                           "message": f"{type(exc).__name__}: {exc}", "results": []}))
        return 1

    return _write(build_envelope(bundle, solve_bundle(bundle)), output, args.quiet)


def _discover(depth=3):
    import os
    candidates = []
    bases = []
    for name in ("ENCOUNTER_BUNDLE", "ENCOUNTER_INPUT", "ENCOUNTER_DATA"):
        value = os.environ.get(name)
        if value:
            path = Path(value).expanduser()
            if path.exists():
                return path
    bases.extend([Path.cwd(), Path("/workspace")])
    skip = {".git", "__pycache__", ".pytest_cache", "node_modules", "vertexestuary"}
    for base in bases:
        try:
            resolved = base.resolve()
        except OSError:
            continue
        if not resolved.is_dir():
            continue
        root_depth = len(resolved.parts)
        for current, dirnames, filenames in os.walk(resolved):
            cur = Path(current)
            if len(cur.parts) - root_depth > depth:
                dirnames[:] = []
                continue
            dirnames[:] = [name for name in dirnames if name not in skip and not name.startswith(".")]
            if any(marker in filenames for marker in _MANIFEST_MARKERS):
                candidates.append(cur)
    return candidates[0] if candidates else None
