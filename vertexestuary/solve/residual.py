"""计算阶段变化和已发布概率的方程残差。"""
from .stencil import mix

def distance(left, right):
    return max((abs(a - b) for a, b in zip(left, right)), default=0.0)

def residual(transition, rows, free, width):
    return max((distance(rows[v], mix(transition, rows, v, width)) for v in free), default=0.0)

