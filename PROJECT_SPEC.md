# Product specification

对带权无向图执行半监督标签扩散，并报告不可判定的组件。

## Operation

- 平行边合并后按顶点出边权和归一化。
- 固定种子保留概率行，无种子组件以未判定发布。
- 迭代输出最终残差与预算状态，参考求解按组件独立处理。

## Responsibility map

- `vertexestuary/graph/edge.py` — 带权边的输入契约。
- `vertexestuary/graph/index.py` — 图顶点的稳定整数编号。
- `vertexestuary/graph/adjacency.py` — 构建合并平行边后的稀疏邻接行。
- `vertexestuary/graph/weights.py` — 将稀疏边权转换为随机游走转移权。
- `vertexestuary/graph/components.py` — 独立标记图中的连通组件。
- `vertexestuary/graph/model.py` — 持有不可变图快照。
- `vertexestuary/graph/degree.py` — 计算图顶点的加权度。
- `vertexestuary/labels/catalog.py` — 固定概率列使用的标签顺序。
- `vertexestuary/labels/seeds.py` — 核对固定种子和标签目录的一致性。
- `vertexestuary/labels/evidence.py` — 按组件定位可用于推断的种子。
- `vertexestuary/labels/vectors.py` — 构造明确标签和均匀先验的概率行。
- `vertexestuary/solve/options.py` — 验证扩散迭代预算和停止配置。
- `vertexestuary/solve/initial.py` — 生成种子固定且可识别无证据组件的初始状态。
- `vertexestuary/solve/stencil.py` — 对自由顶点应用归一化邻域算子。
- `vertexestuary/solve/residual.py` — 计算阶段变化和已发布概率的方程残差。
- `vertexestuary/solve/sweep.py` — 使用同一版本概率计算一次同步更新。
- `vertexestuary/solve/dense_system.py` — 生成用于复核的自由顶点边界值方程。
- `vertexestuary/solve/elimination.py` — 用部分主元消元解带多个右端的系统。
- `vertexestuary/solve/iterate.py` — 运行迭代并保留实际收敛状态。
- `vertexestuary/solve/reference.py` — 逐个独立组件求稠密参考解。
- `vertexestuary/report/result.py` — 保存概率行、活动范围及迭代状态。
- `vertexestuary/report/render.py` — 通过稳定顶点名发布求解结果。
- `vertexestuary/report/decision.py` — 按概率和置信下限形成预测或弃权。
- `vertexestuary/report/compare.py` — 比较同一图标签语义下的两份数值结果。
- `vertexestuary/report/coverage.py` — 汇总各组件的覆盖范围及种子支持。
- `vertexestuary/work/solve.py` — 从图和用户种子执行完整扩散。
- `vertexestuary/work/rounds.py` — 在同一图上独立求解多组标注轮次。
- `vertexestuary/work/holdout.py` — 将每个固定标签按留一轮次还原为预测目标。
- `vertexestuary/partition/shard.py` — 分片的顶点、区内边表与跨区边输入契约。
- `vertexestuary/partition/assembly.py` — 对账跨区边并装配整图，拆分区内/跨区转移行。
- `vertexestuary/partition/sweep.py` — 区内边与跨区边共同作用的分片同步更新。
- `vertexestuary/partition/iterate.py` — 分片批量迭代，按整图残差判定收敛。
- `vertexestuary/partition/batch.py` — 跨区批推理完整入口，固定标签与跨区边共同决定概率。
- `vertexestuary/sample.py` — 提供带平行边和无种子组件的本地输入。
- `vertexestuary/__init__.py` — 公开完整图扩散库的入口。
- `vertexestuary/__main__.py` — 运行具名业务样例。

## Runtime

Python 3.11.2, no external dependencies. The example module executes the library and emits observable workflow results.

## 工作流结果

- `components`：报告每个组件的种子与已有结果计数。无种子组件无概率结果。
- `degrees`：合并平行边后报告加权度。未知顶点的边被拒绝。
- `iterate`：同步迭代返回概率和实际残差。预算耗尽可显式报告未收敛。
- `direct`：按组件直接求解同一边界方程。奇异系统无法发布参考值。
- `compare`：给出两个概率解的最大差异。标签空间或结果覆盖不同即拒绝。
- `budget`：有界轮次显示结果和收敛状态。无效轮次与容差被拒绝。
- `decisions`：低置信与无种子结果可弃权。无效阈值被拒绝。
- `rounds`：按输入顺序输出独立种子轮次。异轮种子串用会改变结果覆盖。
- `holdout`：重算留一标签的预测与弃权。撤回组件唯一种子导致弃权。
- `validation`：未知顶点种子的错误可见。未知顶点不能进入求解。
- `partitions`：保留区内边表的跨区批推理。改变分区、输入顺序或跨区边归属后，按顶点身份与整图扩散的绝对误差不超过 1e-8；无种子连通分量仍弃权，预算耗尽保留预测且未达整图残差不标收敛。

公开工作流使用离线样例。测试套件延期。
