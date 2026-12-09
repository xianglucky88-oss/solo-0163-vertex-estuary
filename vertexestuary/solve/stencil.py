"""对自由顶点应用归一化邻域算子。"""
from math import fsum

def mix(transition, rows, vertex, width):
    return tuple(fsum(weight * rows[other][label] for other, weight in transition[vertex])
                 for label in range(width))

