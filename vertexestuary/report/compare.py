"""比较同一图标签语义下的两份数值结果。"""
from ..solve.residual import distance

def max_difference(left, right):
    if left.labels != right.labels or left.probabilities.keys() != right.probabilities.keys():
        raise ValueError('results differ in label or resolved vertex space')
    if set(left.unresolved) != set(right.unresolved):
        raise ValueError('results differ in unresolved vertex space')
    return max((distance(row, right.probabilities[name]) for name, row in left.probabilities.items()), default=0.0)

