"""逐个独立组件求稠密参考解。

对含种子的组件使用精确有理消元：弱边连接的非奇异系统不再被
浮点主元误差误判为无解，发布前再转回浮点概率。无种子组件
保持原有的未判定（弃权）行为。
"""
from .dense_system import build_system
from .elimination import solve


def reference(exact_transition, rows, free, width, groups):
    free_ids = set(free)
    for group, support in groups:
        if not support:
            continue
        local = tuple(v for v in group if v in free_ids)
        if not local:
            continue
        table = build_system(exact_transition, rows, local, width, exact=True)
        solved = solve(table, width, exact=True)
        rows.update((v, tuple(float(value) for value in values))
                    for v, values in zip(local, solved))
    return rows
