"""按概率和置信下限形成预测或弃权。"""
from math import isfinite

def decisions(result, minimum=0.0):
    if not isfinite(minimum) or not 0 <= minimum <= 1:
        raise ValueError('probability threshold is outside [0, 1]')
    output = dict.fromkeys(result.unresolved)
    for name, row in result.probabilities.items():
        best = max(range(len(row)), key=row.__getitem__)
        output[name] = result.labels[best] if row[best] >= minimum else None
    return output

