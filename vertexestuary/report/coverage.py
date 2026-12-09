"""汇总各组件的覆盖范围及种子支持。"""
def component_coverage(graph, result, seeds):
    reports = []
    for group in graph.components:
        names = tuple(graph.index.names[v] for v in group)
        reports.append((names, sum(name in seeds for name in names),
                        sum(name in result.probabilities for name in names)))
    return tuple(reports)

