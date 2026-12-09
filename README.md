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
- `partitions`：保留区内边表的跨区批推理，结果与整图扩散按顶点身份对齐

## 库入口

`Graph.build(names, edges)` 接受稳定顶点名及正权重边。`diffuse(graph, catalog, seeds)` 返回概率、残差与无种子节点。指定 `exact=True` 可用组件内稠密求解复核小图。

跨区批推理使用 `Shard(name, vertices, internal, boundary)` 描述分片：`internal` 是区内边表，`boundary` 是跨区边（可在任一端分片登记，视图必须一致）。`assemble(shards)` 对账跨区边并装配整图，`batch_diffuse(partition, catalog, seeds)` 让固定标签与跨区边共同决定顶点概率；整图到不了种子的分量仍弃权。改变分区、输入顺序或边的归属不改变按顶点身份返回的概率（与整图扩散绝对误差 ≤ 1e-8）。

命令末尾可加单个工作流名称。构建使用 `python3 -m compileall -q vertexestuary`。自动测试留待后续，公开工作流可离线运行。
