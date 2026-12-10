"""组件内边界值方程的组装与求解, 含来源倍率导数右端。"""
from .local_system import factorize, back_substitute, solve_additional_rhs

def _build_coefficient(transition, free, position):
    size = len(free)
    table = [[0.0] * size for _ in range(size)]
    for i, vertex in enumerate(free):
        table[i][i] = 1.0
        for other, weight in transition[vertex]:
            if other in position:
                table[i][position[other]] -= weight
    return table

def component_solution(transition, component, free_set, fixed_rows, width,
                       derivative_transitions):
    """返回自由顶点概率行, 以及各来源的 ∂概率/∂倍率。

    固定行在倍率变化时保持不变 (种子概率不依赖边权), 因此固定行导数为零。
    系数表只做一次部分主元消元; 每个来源的导数右端复用同一 PA=LU 分解,
    经换轴、单位下三角前向消元与 U 回代求解, 全部标签右端一次处理。
    """
    free = [v for v in component if v in free_set]
    if not free:
        return {}, {source: {} for source in derivative_transitions}
    position = {v: i for i, v in enumerate(free)}
    size = len(free)

    table = _build_coefficient(transition, free, position)
    for row in table:
        row.extend([0.0] * width)
    for i, vertex in enumerate(free):
        for other, weight in transition[vertex]:
            if other not in position:
                fixed = fixed_rows[other]
                for label in range(width):
                    table[i][size + label] += weight * fixed[label]
    swaps = factorize(table, width)
    base_values = back_substitute(table, width)
    probabilities = {vertex: tuple(base_values[local])
                     for local, vertex in enumerate(free)}

    derivatives = {}
    for source, dtransition in derivative_transitions.items():
        rhs = [[0.0] * width for _ in range(size)]
        for i, vertex in enumerate(free):
            for other, dweight in dtransition[vertex]:
                if other in position:
                    j = position[other]
                    for label in range(width):
                        rhs[i][label] += dweight * probabilities[other][label]
                else:
                    fixed = fixed_rows[other]
                    for label in range(width):
                        rhs[i][label] += dweight * fixed[label]
        values = solve_additional_rhs(table, swaps, rhs)
        derivatives[source] = {
            vertex: tuple(values[local]) for local, vertex in enumerate(free)}
    return probabilities, derivatives
