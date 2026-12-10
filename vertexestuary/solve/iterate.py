"""运行迭代并保留实际收敛状态。

同步 Jacobi 迭代本身保持稀疏：每次 sweep 只沿 transition 的邻接边
运算，内存随边数线性增长，不构造稠密矩阵。

弱边把种子信息拖得很慢时，单步步长与方程残差都可能早早变小，
而概率仍严重失真，因此“残差很小”本身不足以声明收敛。这里在
迭代的同时维护自由子随机矩阵 Q 的幂：p = Q^k·1（一次额外的
稀疏乘法，仅走自由顶点之间的边），于是 rho = ||Q^k||_inf。
由 Neumann 级数得到严格后验上界

    ||真实误差||_inf <= 残差 * k / (1 - rho)

只有该上界不超过有效容差（用户容差与 1e-8 契约的较小者）才
声明收敛。弱边场景下 rho 在浮点中始终为 1，此时证书不可能成立，
连残差都无需逐次计算；预算耗尽时返回当前概率并显式标记未收敛。
"""
from math import fsum
from .sweep import sweep
from .residual import residual

CONTRACT_MARGIN = 1e-12
CONTRACT_LIMIT = 1e-8


def _power_ones(transition, free_ids, previous):
    updated = {}
    for vertex in free_ids:
        # fsum 消除随度数增长的求和误差，使固定收缩余量对稀疏图可靠。
        updated[vertex] = fsum(weight * previous[other]
                               for other, weight in transition[vertex]
                               if other in free_ids)
    return updated


def iterate(transition, rows, free, width, options):
    if not free:
        return rows, 0, 0.0, True
    target = min(options.tolerance, CONTRACT_LIMIT)
    free_ids = set(free)
    power = {vertex: 1.0 for vertex in free}
    delta = 0.0
    step = 0
    converged = False
    for step in range(1, options.max_steps + 1):
        rows, delta = sweep(transition, rows, free, width)
        power = _power_ones(transition, free_ids, power)
        rho_eff = min(max(power.values()) + CONTRACT_MARGIN, 1.0)
        if rho_eff < 1.0:
            # 证书有可能成立时才付出一次完整残差扫描。
            error = residual(transition, rows, free, width)
            if error * step / (1.0 - rho_eff) <= target:
                converged = True
                break
        if delta == 0.0:
            # 浮点下精确到达不动点：交由循环后的统一残差判定。
            break
    if not converged:
        error = residual(transition, rows, free, width)
    return rows, step, error, converged
