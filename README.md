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
- `encounters`：两位行者的相遇与不同类别种子吸收的逐步条件概率

## 库入口

`Graph.build(names, edges)` 接受稳定顶点名及正权重边。`diffuse(graph, catalog, seeds)` 返回概率、残差与无种子节点。指定 `exact=True` 可用组件内稠密求解复核小图。

## 相遇/吸收批量查询（新增 `vertexestuary.encounters`）

两位行者从两个不同起点在第零步起独立行走，每步按整图加权度（跨区边
同权）归一化。首次进入种子即被吸收；交付相遇期限内**首次在同一步抵达
同一非种子顶点**的逐步条件概率与期限内未相遇的条件概率，以及「两行者
在吸收期限内被不同类别种子吸收」这一终局条件的概率。终局无质量时标为
不可估计。

```sh
python3 -B -m vertexestuary.encounters --bundle <批次或请求.json> -o results.json
python3 -B -m vertexestuary.encounters --selfcheck
from vertexestuary.encounters import load_bundle, solve_bundle
```

核心为稀疏配对动态规划与按需单行者吸收内核，不预分配全图顶点数平方；
分区、边归属、查询顺序与批大小均不改变按顶点身份交付的结果（与独立
稠密参考绝对误差 ≤ 1e-9）。

命令末尾可加单个工作流名称。构建使用 `python3 -m compileall -q vertexestuary`。自动测试留待后续，公开工作流可离线运行。
