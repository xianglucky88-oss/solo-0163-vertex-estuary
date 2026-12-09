"""生成种子固定且可识别无证据组件的初始状态。"""
from ..labels.vectors import one_hot, uniform

def initialize(groups, seeds, width):
    fixed, free = {}, []
    for group, support in groups:
        if support:
            free.extend(v for v in group if v not in seeds)
            fixed.update({v: one_hot(width, seeds[v]) for v in support})
    rows = dict(fixed)
    rows.update({v: uniform(width) for v in free})
    return rows, tuple(free)

