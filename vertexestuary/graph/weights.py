"""将稀疏边权转换为随机游走转移权。"""
from fractions import Fraction
from math import fsum


def normalize(rows):
    transition = []
    for row in rows:
        total = fsum(weight for _, weight in row)
        transition.append(tuple((other, weight / total) for other, weight in row))
    return tuple(transition)


def normalize_exact(rows):
    """用 Fraction 按出边权和归一化，供直接入口精确求解使用。"""
    transition = []
    for row in rows:
        total = sum((Fraction(weight) for _, weight in row), Fraction(0))
        transition.append(tuple((other, Fraction(weight) / total) for other, weight in row))
    return tuple(transition)
