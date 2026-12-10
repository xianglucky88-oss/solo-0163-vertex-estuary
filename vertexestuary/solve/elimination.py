"""用部分主元消元解带多个右端的系统。

exact 模式下全程使用 Fraction：主元只在系统真正奇异时为零，
浮点模式则保留 fsum 并按原契约对零主元抛出 ArithmeticError。
"""
from math import fsum


def solve(table, width, exact=False):
    size = len(table)
    total = sum if exact else fsum
    for col in range(size):
        pivot = max(range(col, size), key=lambda i: abs(table[i][col]))
        table[col], table[pivot] = table[pivot], table[col]
        diagonal = table[col][col]
        if diagonal == 0:
            raise ArithmeticError('singular diffusion system')
        for i in range(col + 1, size):
            ratio = table[i][col] / diagonal
            for j in range(col + 1, size + width):
                table[i][j] -= ratio * table[col][j]
    values = [[0 if exact else 0.0] * width for _ in table]
    for i in range(size - 1, -1, -1):
        for label in range(width):
            deduction = total(table[i][j] * values[j][label] for j in range(i + 1, size))
            values[i][label] = (table[i][size + label] - deduction) / table[i][i]
    return values
