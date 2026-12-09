"""运行迭代并保留实际收敛状态。"""
from .sweep import sweep
from .residual import residual

def iterate(transition, rows, free, width, options):
    if not free:
        return rows, 0, 0.0
    for step in range(1, options.max_steps + 1):
        rows, delta = sweep(transition, rows, free, width)
        if delta <= options.tolerance:
            break
    error = residual(transition, rows, free, width)
    return rows, step, error

