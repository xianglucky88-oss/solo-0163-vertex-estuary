"""组件尺度的局部稠密线性求解器。

仅对单个连通组件内的自由顶点构造稠密矩阵, 不形成整图矩阵。
表布局为 [系数列 | 若干右端列]。

部分主元消元产生 PA = LU:
- 换轴只重排方程行, 未知向量列序始终保持自由顶点原始顺序;
- 系数表下三角位置保存单位下三角 L, 上三角 (含对角) 保存 U;
- 同一系数表的额外右端列通过 apply_pivots 重排后做单位下三角前向消元,
  再与主右端共用 U 回代。
"""

def factorize(table, rhs_width):
    """带部分主元的原地 LU 消元, 同时消元末尾 rhs_width 个右端列。

    返回换轴记录 swaps: 第 col 步把当前第 pivot 行换到第 col 行。
    """
    size = len(table)
    swaps = []
    for col in range(size):
        pivot = max(range(col, size), key=lambda i: abs(table[i][col]))
        if pivot != col:
            table[col], table[pivot] = table[pivot], table[col]
        swaps.append(pivot)
        diagonal = table[col][col]
        if diagonal == 0.0:
            raise ArithmeticError('singular diffusion system')
        for i in range(col + 1, size):
            ratio = table[i][col] / diagonal
            table[i][col] = ratio
            for j in range(col + 1, size + rhs_width):
                table[i][j] -= ratio * table[col][j]
    return swaps

def apply_pivots(swaps, rows):
    """按 swaps 对右端行做换轴, 返回重排后的新列表 (不修改入参)。"""
    permuted = [list(row) for row in rows]
    for col, pivot in enumerate(swaps):
        if pivot != col:
            permuted[col], permuted[pivot] = permuted[pivot], permuted[col]
    return permuted

def forward_with_l(table, permuted):
    """对已换轴的右端列做 Ly = b 的单位下三角前向消元。

    table 的下三角位置即归一化乘子 L (对角为 1)。
    """
    size = len(table)
    for col in range(size):
        source = permuted[col]
        for i in range(col + 1, size):
            ratio = table[i][col]
            target = permuted[i]
            for k in range(len(target)):
                target[k] -= ratio * source[k]
    return permuted

def back_substitute(table, rhs_width, rhs_start=None):
    """对已消元主表做 Ux = y 回代, 按未知向量原始行序返回解行。"""
    size = len(table)
    if rhs_start is None:
        rhs_start = size
    values = [[0.0] * rhs_width for _ in table]
    for i in range(size - 1, -1, -1):
        for label in range(rhs_width):
            deduction = 0.0
            for j in range(i + 1, size):
                deduction += table[i][j] * values[j][label]
            values[i][label] = (table[i][rhs_start + label] - deduction) / table[i][i]
    return values

def back_substitute_rhs(table, rhs):
    """对 forward_with_l 产出的独立右端列做 Ux = y 回代。"""
    size = len(table)
    width = len(rhs[0])
    values = [[0.0] * width for _ in range(size)]
    for i in range(size - 1, -1, -1):
        for label in range(width):
            deduction = 0.0
            for j in range(i + 1, size):
                deduction += table[i][j] * values[j][label]
            values[i][label] = (rhs[i][label] - deduction) / table[i][i]
    return values

def solve_additional_rhs(table, swaps, rows):
    """用已分解表解同一系数矩阵的新右端 (行按未知向量原始顺序给出)。"""
    permuted = apply_pivots(swaps, rows)
    forward_with_l(table, permuted)
    return back_substitute_rhs(table, permuted)
