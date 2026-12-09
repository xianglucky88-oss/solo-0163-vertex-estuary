"""使用同一版本概率计算一次同步更新。"""
from .stencil import mix
from .residual import distance

def sweep(transition, rows, free, width):
    latest = dict(rows)
    delta = 0.0
    for vertex in free:
        latest[vertex] = mix(transition, rows, vertex, width)
        delta = max(delta, distance(rows[vertex], latest[vertex]))
    return latest, delta

