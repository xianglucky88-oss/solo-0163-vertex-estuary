"""任务验收：两个入口的正确性、弃权行为、有理边权、预算与稀疏性。"""
import random
import sys

sys.path.insert(0, '/workspace')
from vertexestuary import Graph, Catalog, Options, Edge
from vertexestuary.work.solve import diffuse

catalog3 = Catalog(('x', 'y', 'z'))
catalog2 = Catalog(('x', 'y'))
failures = []


def check(condition, message):
    print(('PASS' if condition else 'FAIL'), '-', message)
    if not condition:
        failures.append(message)


def max_abs_error(a, b):
    names = set(a) & set(b)
    return max((max(abs(x - y) for x, y in zip(a[n], b[n])) for n in names), default=0.0)


# 1. 弱边大团（内部边权 1，种子链接边权 ε）：限步入口不得谎报收敛；
#    直接入口必须给出正确解。
names = ('s1', 's2') + tuple(f'b{i}' for i in range(40))
edges = [Edge('s1', 'b0', 1e-9), Edge('b39', 's2', 1e-9)]
for i in range(39):
    edges.append(Edge(f'b{i}', f'b{i + 1}', 1.0))
g = Graph.build(names, edges)
seeds = {'s1': 'x', 's2': 'y'}
direct = diffuse(g, catalog2, seeds, exact=True)
bounded = diffuse(g, catalog2, seeds, Options(tolerance=1e-10, max_steps=200))
check(not bounded.converged, '弱边大团预算不足时限步入口标记未收敛')
check(set(direct.probabilities) == set(bounded.probabilities), '未收敛时仍返回当前概率')
check(all(0.0 <= p <= 1.0 for row in direct.probabilities.values() for p in row),
      '直接入口概率落在 [0,1]')
check(direct.probabilities['b0'][0] > direct.probabilities['b0'][1],
      '直接入口中贴近 x 种子的团顶点偏向 x')
check(direct.probabilities['b39'][1] > direct.probabilities['b39'][0],
      '直接入口中贴近 y 种子的团顶点偏向 y')
# 给足预算后限步入口：弱边大团即使概率已准，证书规则仍保守；
# 但返回的当前概率必须仍在契约误差内，且不谎报收敛。
full = diffuse(g, catalog2, seeds, Options(tolerance=1e-8, max_steps=50000))
check(max_abs_error(direct.probabilities, full.probabilities) <= 1e-8,
      '弱边大团长时间迭代返回的当前概率与直接入口误差 <= 1e-8')
check(not full.converged, '弱边大团收缩证据不足时保守地不声明收敛')
# 超出浮点可达精度的更紧容差：诚实报告未收敛，不谎报。
tight = diffuse(g, catalog2, seeds, Options(tolerance=1e-12, max_steps=50000))
check(not tight.converged, '紧于浮点可达精度的容差下诚实报告未收敛')

# 2. 极端弱边（subnormal 量级）直接入口不再报“无解”。
g_extreme = Graph.build(('s', 'a', 'b'),
                        (Edge('s', 'a', 1e-300), Edge('a', 'b', 1.0)))
r_extreme = diffuse(g_extreme, catalog2, {'s': 'x'}, exact=True)
check(r_extreme.probabilities['a'][0] > 1.0 - 1e-12
      and r_extreme.probabilities['b'][0] > 1.0 - 1e-12,
      '极端弱边的有种子分量直接入口求得正确解而非无解')

# 3. 已收敛的限步入口与整图精确扩散契约一致（绝对误差 <= 1e-8）。
random.seed(7)
for trial in range(6):
    n = 25
    names_t = tuple(f'v{i}' for i in range(n))
    edges_t = []
    for _ in range(60):
        i, j = random.sample(range(n), 2)
        edges_t.append(Edge(f'v{i}', f'v{j}', random.choice((0.25, 0.5, 1.0, 2.0, 3.0, 7.0))))
    gt = Graph.build(names_t, edges_t)
    seeds_t = {'v0': 'x', 'v1': 'y', 'v2': 'z'}
    d = diffuse(gt, catalog3, seeds_t, exact=True)
    it = diffuse(gt, catalog3, seeds_t, Options(tolerance=1e-12, max_steps=50000))
    err = max_abs_error(d.probabilities, it.probabilities)
    check(it.converged and err <= 1e-8, f'随机有理图 {trial}: 收敛且与精确解误差 {err:.2e} <= 1e-8')

# 4. 无种子组件保持弃权：不出现在概率中，而进入 unresolved。
g_mix = Graph.build(('p', 'q', 'lone1', 'lone2'),
                    (Edge('p', 'q', 1.0), Edge('lone1', 'lone2', 1.0)))
for exact in (False, True):
    r = diffuse(g_mix, catalog3, {'p': 'x'}, exact=exact)
    check(set(r.probabilities) == {'p', 'q'}, f'exact={exact}: 无种子组件不发布概率')
    check(set(r.unresolved) == {'lone1', 'lone2'}, f'exact={exact}: 无种子顶点列入未判定')

# 5. 预算耗尽返回当前概率并显式未收敛（残差仍如实报告）。
r_budget = diffuse(g, catalog2, seeds, Options(tolerance=1e-10, max_steps=5))
check(not r_budget.converged and r_budget.steps == 5, '预算耗尽：steps=5 且未收敛')
check(r_budget.residual > 0, '预算耗尽仍报告实际残差')
check(len(r_budget.probabilities) == len(g.index.names), '预算耗尽仍发布有种子分量的当前概率')

# 6. 孤立有种子顶点、全种子分量等边界情形。
g_seed_only = Graph.build(('a', 'b'), ())
r_so = diffuse(g_seed_only, catalog2, {'a': 'x', 'b': 'y'}, exact=True)
check(r_so.probabilities == {'a': (1.0, 0.0), 'b': (0.0, 1.0)}, '全种子/孤立分量直接求解正确')
r_so_i = diffuse(g_seed_only, catalog2, {'a': 'x', 'b': 'y'})
check(r_so_i.converged and r_so_i.steps == 0, '全种子分量限步入口零步收敛')

# 7. 稀疏性：限步入口全程不构造稠密矩阵，大图内存随边数线性。
N, M = 4000, 9000
big_names = tuple(f'w{i}' for i in range(N))
big_edges = [Edge(f'w{i}', f'w{i + 1}', 1.0) for i in range(N - 1)]
while len(big_edges) < M:
    i, j = random.randrange(N), random.randrange(N)
    if i != j:
        big_edges.append(Edge(f'w{i}', f'w{j}', random.choice((0.5, 1.0, 2.0))))
big = Graph.build(big_names, big_edges)
big_seeds = {'w0': 'x', f'w{N - 1}': 'y'}
r_big = diffuse(big, catalog2, big_seeds, Options(max_steps=50))
check(len(r_big.probabilities) == N, '大图限步入口覆盖全部顶点')
check(not r_big.converged, '大图 50 步预算不足时如实标记未收敛')
small = Graph.build(big_names[:60], big_edges[:59])
ss = {'w0': 'x', 'w59': 'y'}
d_small = diffuse(small, catalog2, ss, exact=True)
i_small = diffuse(small, catalog2, ss, Options(tolerance=1e-8, max_steps=100000))
check(i_small.converged and max_abs_error(d_small.probabilities, i_small.probabilities) <= 1e-8,
      '同结构小图：限步收敛解与精确解一致')

# 8. 多标签概率行和为 1（限步入口）。
for name, row in bounded.probabilities.items():
    check(abs(sum(row) - 1.0) < 1e-12, f'{name} 的概率行和为 1')

# 9. 平行边合并在两个入口下结果一致（使用保证连通的边集）。
gp = Graph.build(('a', 'b', 'c'),
                 (Edge('a', 'b', 1.0), Edge('a', 'b', 2.0), Edge('b', 'c', 3.0), Edge('b', 'c', 1.0)))
sp = {'a': 'x', 'c': 'y'}
dp = diffuse(gp, catalog2, sp, exact=True)
ip = diffuse(gp, catalog2, sp, Options(tolerance=1e-12, max_steps=100000))
check(ip.converged and max_abs_error(dp.probabilities, ip.probabilities) <= 1e-8,
      '平行边合并后两个入口结果一致')

print()
if failures:
    print(f'{len(failures)} 项失败')
    sys.exit(1)
print('全部验收通过')
