"""将每个固定标签按留一轮次还原为预测目标。"""
from ..report.decision import decisions
from .solve import diffuse

def holdout(graph, catalog, seeds, minimum=0.0):
    outcomes = {}
    for vertex, expected in seeds.items():
        remaining = {name: label for name, label in seeds.items() if name != vertex}
        predicted = decisions(diffuse(graph, catalog, remaining), minimum)[vertex]
        outcomes[vertex] = (expected, predicted)
    return outcomes

