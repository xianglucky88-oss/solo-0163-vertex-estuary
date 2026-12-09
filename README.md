# solo-0163-vertex-estuary

对带权无向图执行半监督标签扩散，并报告不可判定的组件。

使用 Python 3.11.2 与标准库。 在仓库根目录可直接导入 `vertexestuary`。

```sh
python3 -B -m vertexestuary
```

## 可运行工作流

- `components`：报告每个组件的种子与已有结果计数
- `degrees`：合并平行边后报告加权度
- `iterate`：同步迭代返回概率和实际残差
- `direct`：按组件直接求解同一边界方程
- `compare`：给出两个概率解的最大差异
- `budget`：有界轮次显示结果和收敛状态
- `decisions`：低置信与无种子结果可弃权
- `rounds`：按输入顺序输出独立种子轮次
- `holdout`：重算留一标签的预测与弃权
- `validation`：未知顶点种子的错误可见

## 库入口

`Graph.build(names, edges)` 接受稳定顶点名及正权重边。`diffuse(graph, catalog, seeds)` 返回概率、残差与无种子节点。指定 `exact=True` 可用组件内稠密求解复核小图。

命令末尾可加单个工作流名称。构建使用 `python3 -m compileall -q vertexestuary`。自动测试留待后续，公开工作流可离线运行。

## 区路线批量查询（新增 `vertexestuary.routes`）

在带权无向图与声明版本分片的完整顶点分区上，批量求解「按指定地区序列
离区—逐区—首次返回起点区」的各步首次完成质量，以及偏离、停滞、超时
总质量；零总权重查询标记为不可估计，声明分片不齐时交付
`status="incomplete"` 信封。语义、分片契约与输出 schema 见
[`ROUTE_QUERIES.md`](ROUTE_QUERIES.md)。

```sh
python3 -B /workspace/solve.py --bundle /path/to/bundle --output results.json
python3 -B -m vertexestuary.routes --bundle /path/to/bundle
python3 -B -m vertexestuary.routes --selfcheck
```

核心为稀疏 `(顶点, 路线相位)` 动态规划（不构造全图稠密矩阵），内置
稠密/穷举独立参考自检；随机实例上与独立参考的绝对误差约 `1e-15`。
原标签扩散工作流（上文 10 个 `vertexestuary` 子命令）行为不变。
