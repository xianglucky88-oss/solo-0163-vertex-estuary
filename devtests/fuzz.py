import random, sys
sys.path.insert(0, '/workspace')
from vertexestuary import Graph, Catalog, Options, Edge
from vertexestuary.work.solve import diffuse

weights = (0.25, 0.5, 1.0, 2.0, 3.0, 0.125, 4.0, 7.0, 10.0)
weak = (1e-6, 1e-9, 1e-12, 1e-50, 1e-100, 1e-200, 1e-300)


def campaign(seed, trials, allow_weak):
    random.seed(seed)
    claims = false_claims = 0
    worst = 0.0
    for t in range(trials):
        n = random.randint(2, 16)
        k = random.randint(2, 4)
        labels = tuple(f'L{i}' for i in range(k))
        cat = Catalog(labels)
        names = tuple(f'v{i}' for i in range(n))
        edges = []
        for _ in range(random.randint(0, 2 * n)):
            a, b = random.sample(range(n), 2)
            use_weak = allow_weak and random.random() < 0.35
            w = random.choice(weak) if use_weak else random.choice(weights)
            edges.append(Edge(f'v{a}', f'v{b}', w))
        g = Graph.build(names, edges)
        seeds = {f'v{random.randrange(n)}': random.choice(labels)
                 for _ in range(random.randint(1, min(3, n)))}
        exact = diffuse(g, cat, seeds, exact=True)
        budget = random.choice((1, 5, 20, 100, 1000, 20000))
        tol = random.choice((1e-4, 1e-8, 1e-10, 1e-12))
        got = diffuse(g, cat, seeds, Options(tolerance=tol, max_steps=budget))
        assert set(exact.probabilities) == set(got.probabilities), t
        assert set(exact.unresolved) == set(got.unresolved), t
        for row in got.probabilities.values():
            assert abs(sum(row) - 1.0) < 1e-9, t
        if got.converged:
            claims += 1
            err = max(max(abs(a - b) for a, b in zip(exact.probabilities[name], got.probabilities[name]))
                      for name in exact.probabilities)
            worst = max(worst, err)
            if err > 1e-8:
                false_claims += 1
                print(f'FALSE CLAIM trial={t} err={err:.3e}')
    return claims, false_claims, worst


c1 = campaign(42, 200, False)
c2 = campaign(1234, 400, True)
print('rational campaign:', c1)
print('weak-edge campaign:', c2)
assert c1[1] == 0 and c2[1] == 0
print('600 个随机图：零误报，契约成立')
