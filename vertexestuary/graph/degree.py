"""计算图顶点的加权度。"""
from math import fsum

def weighted_degrees(graph):
    return {name: fsum(weight for _, weight in row)
            for name, row in zip(graph.index.names, graph.adjacency)}

