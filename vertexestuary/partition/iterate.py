"""运行分片批量迭代，并以整图残差判定收敛。

迭代过程按分片批量推进，但停止与收敛判定只承认整图转移方程上的
实际残差：有限步数耗尽时保留当前预测，残差未达容差就报告未收敛。
"""
from ..solve.residual import residual as whole_residual
from .sweep import shard_sweep


def batch_iterate(partition, rows, free, width, options):
    if not free:
        return rows, 0, 0.0
    for step in range(1, options.max_steps + 1):
        rows, delta = shard_sweep(partition, rows, free, width)
        if delta <= options.tolerance:
            break
    error = whole_residual(partition.graph.transition, rows, free, width)
    return rows, step, error
