#!/usr/bin/env python3
"""路线查询批次的通用交付入口（仓库根目录启动器）。

用法::

    python3 -B /workspace/solve.py [批次目录|清单文件|请求.json|-] [-o 结果.json]
    python3 -B /workspace/solve.py --selfcheck
    cat request.json | python3 -B /workspace/solve.py -

不带参数时自动发现 /workspace 与当前目录下的声明分片批次；结果 JSON
打印到 stdout，并写入 ``-o`` / ``$ROUTE_OUTPUT`` / ``./route_results.json``
（未显式指定输出时仍会在当前目录写一份 ``route_results.json``）。

本脚本仅使用 Python 标准库；被处理的数据文件按不可信输入对待，
建议以 ``python3 -I`` 运行。
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

# 确保无论从哪个工作目录启动，都能导入同目录下的 vertexestuary 包。
ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from vertexestuary.routes.cli import main  # noqa: E402


def _default_output() -> Path | None:
    if os.environ.get("ROUTE_OUTPUT"):
        return None  # cli 内部处理环境变量
    # 根启动器的可预测默认落盘位置。
    return Path.cwd() / "route_results.json"


if __name__ == "__main__":
    argv = sys.argv[1:]
    # 未显式给 -o/--output 且未设置 ROUTE_OUTPUT 时，默认落盘到 cwd。
    if not any(arg in ("-o", "--output") or arg.startswith("--output=") for arg in argv):
        if not os.environ.get("ROUTE_OUTPUT") and not any(a == "--selfcheck" for a in argv):
            argv = argv + ["--output", str(_default_output())]
    raise SystemExit(main(argv))
