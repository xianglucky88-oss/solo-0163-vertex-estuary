#!/usr/bin/env python3
"""路线查询批次入口的另一个约定名称：``python3 run_route_queries.py ...``。

参数与 ``python3 -m vertexestuary.routes`` 完全一致，例如::

    python3 -B /workspace/run_route_queries.py --bundle /path/to/bundle -o results.json
    python3 -B /workspace/run_route_queries.py --selfcheck
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from vertexestuary.routes.cli import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
