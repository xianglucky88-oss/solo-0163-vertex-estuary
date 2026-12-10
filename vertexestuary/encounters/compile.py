"""相遇/吸收转移图的稀疏编译。

把整图边表合并平行边、按整图加权度归一化为随机游走转移，并把种子
标记与类别固定为吸收边界。与既有 ``vertexestuary.graph`` 契约一致：
分母是整图（跨区边同权），权重和用 :func:`math.fsum`。
"""
from __future__ import annotations

from collections import defaultdict
from math import fsum

from .model import EncounterSpecError, GraphData, SeedData, same_identifier


class KeyIndex:
    """稳定标识 -> 紧凑整数；整数与等值字符串视为同一标识。"""

    def __init__(self, keys=()):
        self.keys: list = []
        self._by_text: dict[str, int] = {}
        for key in keys:
            self.add(key)

    def add(self, key):
        text = str(key)
        existing = self._by_text.get(text)
        if existing is not None:
            return existing
        idx = len(self.keys)
        self.keys.append(key)
        self._by_text[text] = idx
        return idx

    def resolve(self, key, what="identifier"):
        idx = self._by_text.get(str(key))
        if idx is None:
            raise EncounterSpecError(f"unknown {what}: {key!r}")
        return idx

    def __len__(self) -> int:
        return len(self.keys)


class CompiledGraph:
    """整图冻结快照：原始边明细保留，另给稀疏转移行与吸收标记。"""

    def __init__(self, graph: GraphData, seeds: SeedData, extra_vertices=()):
        self.graph = graph
        self.seeds = seeds
        self.index = KeyIndex(graph.vertices)
        for edge in graph.edges:
            self.index.add(edge.left)
            self.index.add(edge.right)
        for vertex in extra_vertices:
            self.index.add(vertex)
        n = len(self.index)

        # 平行边按无序端点对合并（整图同一契约）。
        pairs: dict[tuple[int, int], list[float]] = defaultdict(list)
        for edge in graph.edges:
            a = self.index.resolve(edge.left, "edge endpoint")
            b = self.index.resolve(edge.right, "edge endpoint")
            lo, hi = (a, b) if a <= b else (b, a)
            pairs[(lo, hi)].append(edge.weight)
        merged = {pair: fsum(weights) for pair, weights in pairs.items()}

        # 随机游走转移在**整图**归一化：分母是合并平行边后的加权度，
        # 跨区边与区内边同权（这正是跨区路线必须共享同一分母的语义）。
        row_weights: list[list[tuple[int, float]]] = [[] for _ in range(n)]
        for (a, b), weight in merged.items():
            row_weights[a].append((b, weight))
            if a != b:
                row_weights[b].append((a, weight))

        adjacency = tuple(tuple(sorted(row)) for row in row_weights)
        degree = tuple(fsum(w for _, w in row) for row in adjacency)
        self.adjacency = adjacency
        self.degree = degree
        self.transition = tuple(
            tuple((u, w / degree[v]) for u, w in row) if degree[v] > 0.0 else ()
            for v, row in enumerate(adjacency)
        )

        self.seed_index = KeyIndex()
        seed_ids: dict[int, int] = {}
        for vertex_key, label in seeds.seeds.items():
            vid = self.index.resolve(vertex_key, "seed vertex")
            lid = self.seed_index.add(label)
            seed_ids[vid] = lid
        self.seed_label = tuple(seed_ids.get(v) for v in range(n))
        self.label_keys = tuple(self.seed_index.keys)
        self.labels = len(self.seed_index)
        self.is_seed = tuple(label is not None for label in self.seed_label)

    def vertex_id(self, key) -> int:
        return self.index.resolve(key, "vertex")


def compile_graph(graph: GraphData, seeds: SeedData, extra_vertices=()) -> CompiledGraph:
    return CompiledGraph(graph, seeds, extra_vertices)
