"""生成用于复核的自由顶点边界值方程。

exact 模式下消费精确有理转移权（Fraction），避免在弱边场景下
浮点归一化先丢失边权、再把非奇异系统误判为奇异。
"""
from fractions import Fraction


def build_system(transition, rows, free, width, exact=False):
    positions = {vertex: i for i, vertex in enumerate(free)}
    size = len(free)
    table = []
    for i, vertex in enumerate(free):
        row = [Fraction(0) if exact else 0.0] * (size + width)
        row[i] = Fraction(1) if exact else 1.0
        for other, weight in transition[vertex]:
            if other in positions:
                row[positions[other]] -= weight
            else:
                for label, probability in enumerate(rows[other]):
                    boundary = Fraction(probability) if exact else probability
                    row[size + label] += weight * boundary
        table.append(row)
    return table
