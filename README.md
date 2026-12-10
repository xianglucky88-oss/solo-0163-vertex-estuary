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
- `groupholdout`：按组留出标签, 报告每组可评估顶点数、类别平均概率平方误差与全批来源倍率导数
- `validation`：未知顶点种子的错误可见

## 库入口

`Graph.build(names, edges)` 接受稳定顶点名及正权重边。`diffuse(graph, catalog, seeds)` 返回概率、残差与无种子节点。指定 `exact=True` 可用组件内稠密求解复核小图。

命令末尾可加单个工作流名称。构建使用 `python3 -m compileall -q vertexestuary`。自动测试留待后续，公开工作流可离线运行。

## 按来源权重的按组留出复核

`grouped_holdout(graph, catalog, seeds, groups, target_labels, multipliers=..., batch_size=...)`
将调用方指定的种子组整体留出，对每个目标类别以「原标签是否属于该类别」的 0/1 指示为真值：

- 每组交付可评估顶点数与平均概率平方误差；留出后分量失去全部种子的顶点沿用弃权。
- 全批交付按可评估顶点等权的平均平方误差，以及它对每个**来源**正权重倍率的导数；
  同一对顶点的多个来源分别报告。整批无可评估顶点时报告 `not_estimable`。
- `batch_size` 只改变逻辑划批顺序，逐组用 `fsum` 汇总，重划批结果按位一致。
- 全程仅在组件内的自由顶点上构造局部稠密矩阵，不形成整图稠密矩阵。

独立参考实现 `work/grouped_reference.py` 以倍率重建图并用高收敛迭代求解，
导数用中心差分给出；`verify/verify_grouped_holdout.py` 校验两者绝对误差不超过 1e-8。
