# 分区带权图 · 区路线批量查询（vertexestuary.routes）

本目录在既有 `vertexestuary` 图库之上新增 `vertexestuary.routes` 子包，
实现任务要求的「以区为单位的路线查询」：在带权无向图上，按完整顶点分区
把随机游走投影到地区序列，交付每个查询在各步**首次完成指定路线**的质量，
以及**偏离 / 停滞 / 超时**的总质量；并按声明版本装载图分片与分区
分片，分片不齐备时不交付完整结果。

仅使用 Python 3.11 标准库；生产算法为稀疏 `(顶点, 路线相位)` 动态规划，
不构造全图稠密矩阵。float64 下与独立穷举/稠密参考的绝对误差约
`1e-15`（要求 `1e-9`）。

## 1. 语义（与任务逐字对应）

设图 `G=(V,E,w)` 为带权无向图；平行边按权求和合并（与
`vertexestuary.graph.adjacency` 同一契约）。顶点 `v` 的加权度
`d(v)=Σ_{u∼v} w(v,u)`，每一步从 `v` 到相邻顶点 `u` 的概率为
`P(v→u)=w(v,u)/d(v)`（分母是**整图**边权，跨区边同样计入）。

每个查询 `Q` 给出：

- 完整顶点分区 `π: V → Z`（每个顶点恰属一个区；分区按声明版本分片）；
- 起点区 `S`；
- 起点区各顶点的非负出发权重 `a_v ≥ 0`；总权重 `A=Σ_{v∈π^{-1}(S)} a_v`；
  `A=0` 时该查询标记 `status="unestimable"`（不可估计），不产出质量；
- 步数期限 `T`（非负整数）；
- 地区序列 `seq=(r_0,…,r_k)`：`r_0=r_k=S`，`r_i≠S (1≤i<k)`，
  `r_i≠r_{i+1}`。

出发分布为 `Pr_0(v)=a_v/A`（仅起点区顶点）。把「当前已匹配的路线位置」
作为相位 `i∈{0,…,k-1}`，不变量是当前顶点所在区恰为 `r_i`：

- 一步走到**同区**顶点：区不变，相位不变；该步照常计时，不记换区；
- 跨区到达 `r_{i+1}`：相位前进；若 `i+1=k`（即回到 `S` 且路线完整），
  该质量计入**第 `t` 步首次完成** `completion_by_step[t-1]`，路径随即
  沉没，不再传播；
- 跨区进入任何其他区（包括在路线完成前提前返回 `S`、或进入顺序不符的
  区）：计入 `deviation` 并沉没；
- 在第 `t<T` 步试图迈步时当前顶点没有任何邻居（加权度为 0）：计入
  `stalled`（尚有预算但无法继续）；
- 走完 `T` 步后仍处于活动相位的质量：计入 `timeout`（预算耗尽）。

对可估计查询恒有

```
Σ_t completion_by_step[t] + deviation + stalled + timeout = 1
```

（输出同时给出 `mass_sum` 与 `mass_residual = 1 - mass_sum` 供核对。）

## 2. 运行方式

```sh
# 方式 A：仓库根的通用启动器（参数最灵活；无参数时自动发现批次）
python3 -B /workspace/solve.py --bundle /path/to/bundle --output results.json
python3 -I /workspace/solve.py /path/to/bundle -o results.json   # 处理不可信数据建议 -I
cat request.json | python3 -I /workspace/solve.py -               # 内联请求走 stdin
python3 -B /workspace/solve.py --selfcheck                        # 内置一致性自检

# 方式 B：包模块
python3 -B -m vertexestuary.routes --bundle /path/to/bundle -o results.json
python3 -B -m vertexestuary routes --bundle /path/to/bundle       # 顶层包转发

# 方式 C：别名启动器
python3 -B /workspace/run_route_queries.py --input /path/to/bundle --result results.json
```

参数兼容：位置参数或 `-b/--bundle/--input/--data-dir` 指定批次目录 /
清单文件 / 内联请求 JSON / `-`（stdin）；`-o/--output/--result` 指定结果
文件；未给输出时结果 JSON 打印到 stdout，根启动器还会在当前目录写
`route_results.json`（可用环境变量 `ROUTE_OUTPUT` 指定）。无参数时按
`ROUTE_BUNDLE/ROUTE_INPUT/ROUTE_DATA` → 当前目录 → `/workspace`
（含有限深度递归）顺序自动发现批次。

## 3. 批次分片契约（推荐布局）

```
bundle/
  manifest.json                 # 声明版本与分片清单（必需）
  graph/
    graph-<gv>-000.jsonl        # 图分片：每行一条边记录
    graph-<gv>-001.jsonl
  partitions/
    partition-<pv>-000.jsonl    # 分区分片：每行一个 顶点->区 记录
    partition-<pv>-001.jsonl
  queries.json                  # {"queries": [ ... ]} 或裸数组 / .jsonl
```

`manifest.json` 规范形态：

```json
{
  "graph_version": "gv-2026-12-09",
  "partition_version": "pv-7",
  "graph_shards": ["graph/graph-gv-000.jsonl", "graph/graph-gv-001.jsonl"],
  "partition_shards": ["partitions/partition-pv-000.jsonl",
                       "partitions/partition-pv-001.jsonl"],
  "queries": "queries.json"
}
```

也支持按版本分组的声明（批次内可有多个图/分区版本，查询用
`graph_version`/`partition_version` 选择，求解按版本对分组编译）：

```json
{
  "graph_versions": {"gv1": {"shards": ["graph/g1-0.jsonl"]}},
  "partition_versions": {"pv1": {"shards": [{"path": "partitions/p1-0.jsonl",
                                              "sha256": "...."}]}},
  "queries": ["queries-1.json", "queries-2.jsonl"]
}
```

分片条目可为路径字符串或 `{"path": ..., "sha256": ...}`；声明的每个
分片必须存在（给了 sha256 必须匹配）。**任一声明分片缺失或校验失败时，
命令输出 `{"schema": "vertexestuary.route-results/v1",
"status": "incomplete", "deliverable": false, "missing_shards": [...]}`
且不交付数值结果**（进程仍以 0 退出，因为这是可核对的交付状态而非崩溃；
清单本身无法解析等结构性错误返回 `status="error"` 与非零退出）。

解析器对常见同义格式宽容：

- 边记录字段：`(left,right,weight)` / `(u,v,w)` / `(source,target,weight)`
  / `(src,dst,weight)` / `(from,to,weight)` / `(a,b,w)`；也接受
  `[u,v,w]` 元组、`{"edges": [...]}` 包裹、邻接映射
  `{v: {u: w}}` 与 `{v: [[u,w], ...]}`；`.csv/.tsv` 表头
  `source,target,edge_weight` 或无表头 `u,v,w`。
- 分区记录字段：`(vertex,zone)` / `(v,region)` / `(id,label)` 等；
  也接受顶点→区映射 `{"v0": "S"}`、区→成员映射 `{"S": ["v0","v1"]}`、
  `{"zones": [{"id": "S", "vertices": [...]}]}`、`{"assignments": {...}}`
  以及 CSV `id,region`。
- 顶点/区标识可为 JSON 字符串或整数；JSON 对象键形式的 `"0"` 与整数
  `0` 视为同一标识。只出现在完整分区中、不出现在边表里的顶点（孤立点）
  自动纳入顶点集，其转移行为为空并可产生 `stalled` 质量。
- 没有清单时，按文件名/目录名启发式发现 `graph*`、`partition/zone/region*`、
  `quer*/batch/route*` 文件，组装为 `auto-graph` / `auto-partition`。

## 4. 查询与结果 schema

查询对象（字段名兼容常见别名）：

```json
{
  "id": "q-001",
  "start_zone": "S",
  "route": ["S", "A", "B", "S"],
  "deadline": 24,
  "vertex_weights": {"s0": 1.0, "s1": 2.5},
  "graph_version": "gv-2026-12-09",
  "partition_version": "pv-7"
}
```

`vertex_weights` 也接受 `[[vertex, weight], ...]`；纯数字列表则与所引用
分区中起点区成员按序对齐。查询可内联 `"partition": {"S": [...], "A": [...]}`
（或顶点→区映射），此时使用查询自带的完整分区。

结果信封：

```json
{
  "schema": "vertexestuary.route-results/v1",
  "status": "complete",
  "declaration_source": "manifest:manifest.json",
  "bundle": {"root": "...", "graph_versions": ["gv-..."],
             "partition_versions": ["pv-7"], "query_count": 12,
             "manifest_graph_version": "gv-...",
             "manifest_partition_version": "pv-7"},
  "summary": {"queries": 12, "estimable": 11, "unestimable": 1, "error": 0},
  "results": [
    {
      "id": "q-001",
      "status": "ok",
      "estimable": true,
      "graph_version": "gv-...", "partition_version": "pv-7",
      "start_zone": "S", "route": ["S", "A", "B", "S"], "deadline": 24,
      "total_start_weight": 3.5,
      "completion_by_step": [0.0, 0.0, 0.12, "..."],
      "completion_steps": [1, 2, 3, "..."],
      "completion_total": 0.41,
      "deviation": 0.40, "stalled": 0.0, "timeout": 0.19,
      "mass_sum": 1.0, "mass_residual": 0.0,
      "deviation_by_step": ["..."], "stalled_by_step": ["..."]
    }
  ]
}
```

`completion_by_step[t-1]` 即第 `t` 步首次完成质量；`completion_steps`
与之一一对应，保证身份与步骤可核对。零权重查询为
`status="unestimable"`（质量字段为零/空并带 `message`）；单个查询不符合
契约（未知区、路线非法等）时该条为 `status="error"` 且不影响同批其他
查询。

内联请求（stdin / API）直接接受
`{"graph": {"vertices": [...], "edges": [[u,v,w], ...]},
  "partition": {"S": [...], "A": [...]}, "queries": [...]}`，
或 `graph_versions` / `partition_versions` 多版本结构。

## 5. 库 API 与自检

```python
from vertexestuary.routes import load_bundle, solve_bundle, bundle_from_request
bundle = load_bundle("/path/to/bundle")      # 缺分片抛 BundleIncomplete
results = solve_bundle(bundle)               # list[QueryResult]
for r in results:
    print(r.query_id, r.status, r.completion_by_step,
          r.deviation, r.stalled, r.timeout, r.mass_residual)
```

`QueryResult.to_dict()` 即上文 JSON 条目；`solve_query(query, graph_data,
partition_data)` 可直接求解内存对象；`dense_reference(...)` 是独立的
稠密增广矩阵参考实现（仅供复核）。

内置自检（60 个随机实例上稀疏引擎 vs 稠密参考、零权重、孤立起点停滞、
分片端到端、缺分片闸门）：

```sh
python3 -B -m vertexestuary.routes --selfcheck
```

开发期独立验证（不在交付包内）还包括：小图全路径穷举 oracle、四种分片
布局 221 个查询的 CLI 端到端比对（最大绝对差 < 1e-12）、闭式几何等待
与偏离手工用例、T=3000 长 horizon 精度（最大差 ~8e-16）与万顶点规模
性能探测。

## 6. 模块地图

- `vertexestuary/routes/model.py` — 数据契约、查询/结果、`BundleIncomplete`；
- `vertexestuary/routes/bundle_io.py` — 清单与多格式分片装载、版本解析、
  齐备性/校验和闸门、内联请求；
- `vertexestuary/routes/engine.py` — 稀疏相位 DP 核心与批量分组编译；
- `vertexestuary/routes/oracle.py` — 独立稠密增广矩阵参考；
- `vertexestuary/routes/selfcheck.py` — 内置一致性自检；
- `vertexestuary/routes/cli.py` / `__main__.py` — 命令行与自动发现；
- `/workspace/solve.py`、`/workspace/run_route_queries.py` — 仓库根入口。
