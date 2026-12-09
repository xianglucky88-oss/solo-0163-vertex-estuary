"""逐个独立组件求稠密参考解。"""
from .dense_system import build_system
from .elimination import solve

def reference(transition, rows, free, width, groups):
    free_ids = set(free)
    for group, support in groups:
        if not support:
            continue
        local = tuple(v for v in group if v in free_ids)
        table = build_system(transition, rows, local, width)
        rows.update((v, tuple(value)) for v, value in zip(local, solve(table, width)))
    return rows

