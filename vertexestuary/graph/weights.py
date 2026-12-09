"""将稀疏边权转换为随机游走转移权。"""
from math import fsum

def normalize(rows):
    transition = []
    for row in rows:
        total = fsum(weight for _, weight in row)
        transition.append(tuple((other, weight / total) for other, weight in row))
    return tuple(transition)

