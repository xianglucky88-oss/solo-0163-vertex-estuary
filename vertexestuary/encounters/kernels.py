"""单行者吸收内核（交付路径）。

对每个「从两个起点之一在吸收期限内可达」的非种子顶点 ``v``，计算

    G[v][k][c] = 从 v 出发至多走 k 步、被类别 c 种子吸收的概率

（累计，含恰好在该类种子处吸收的所有路径）。它是「两位行者相遇后各自
独立走向终局」「一位已吸收、另一位继续走」的公共积木。

只对起点可达的非种子支持建表：种子不展开（进入即吸收），因此存储规模
与可达支持 ``R``、期限 ``H``、类别数 ``L`` 成比例，绝不预先按整图顶点
数量的平方分配空间。
"""
from __future__ import annotations

from collections import deque
from math import fsum


class Kernels:
    """按需构建的单行者吸收内核，可在一批查询间复用。"""

    def __init__(self, compiled, start_vertices, horizon: int):
        self.compiled = compiled
        self.horizon = horizon
        self.labels = compiled.labels
        self._reachability(tuple(start_vertices), horizon)
        self._fill(horizon)

    # ------------------------------------------------------------------ #
    def _reachability(self, starts, horizon):
        """从起点沿非种子顶点做前向 BFS，记录最短步数（种子终止）。"""
        transition = self.compiled.transition
        is_seed = self.compiled.is_seed
        distance: dict[int, int] = {}
        queue: deque[int] = deque()
        for start in starts:
            if is_seed[start] or start in distance:
                continue
            distance[start] = 0
            queue.append(start)
        while queue:
            vertex = queue.popleft()
            if distance[vertex] >= horizon:
                continue
            for other, _ in transition[vertex]:
                if is_seed[other] or other in distance:
                    continue
                distance[other] = distance[vertex] + 1
                queue.append(other)
        self.distance = distance
        self.vertex_id = {}
        self.vertices = []
        for vertex in sorted(distance):
            self.vertex_id[vertex] = len(self.vertices)
            self.vertices.append(vertex)

    def _fill(self, horizon):
        L = self.labels
        transition = self.compiled.transition
        seed_label = self.compiled.seed_label

        self._direct_absorption: list[list[float]] = []
        self._live_edges: list[list[tuple[int, float]]] = []
        for vertex in self.vertices:
            absorbed = [0.0] * L
            live: list[tuple[int, float]] = []
            for other, probability in transition[vertex]:
                label = seed_label[other]
                if label is None:
                    neighbour = self.vertex_id.get(other)
                    if neighbour is not None:
                        live.append((neighbour, probability))
                else:
                    absorbed[label] += probability
            self._direct_absorption.append(absorbed)
            self._live_edges.append(live)

        # 深度配额：k 只需覆盖「到达该顶点后剩余的最长步数」。
        self._table: list[list[list[float]]] = []
        max_depth = 0
        for vertex in self.vertices:
            depth = horizon - self.distance[vertex] + 1
            self._table.append([[0.0] * L for _ in range(depth)])
            max_depth = max(max_depth, depth)

        for k in range(1, max_depth):
            for index, rows in enumerate(self._table):
                if k >= len(rows):
                    continue
                target = rows[k]
                direct = self._direct_absorption[index]
                for label in range(L):
                    value = direct[label]
                    target[label] = value
                for nbr, probability in self._live_edges[index]:
                    nbr_rows = self._table[nbr]
                    if k - 1 < len(nbr_rows):
                        previous = nbr_rows[k - 1]
                        for label in range(L):
                            target[label] = fsum((target[label], probability * previous[label]))
                # fsum 逐项进行，重排下仍为确定性的 float64 结果。

    # ------------------------------------------------------------------ #
    def _vector(self, vertex: int, steps: int) -> list[float]:
        index = self.vertex_id.get(vertex)
        if index is None:
            return [0.0] * self.labels
        rows = self._table[index]
        if steps >= len(rows):
            steps = len(rows) - 1
        return rows[steps]

    def absorption(self, vertex: int, steps: int) -> list[float]:
        """从 ``vertex`` 起走 ``steps`` 步被各类别种子吸收的累计概率。"""
        return list(self._vector(vertex, steps))

    def different_class_pair(self, left: int, right: int, steps: int) -> float:
        """两位独立行者分别从 ``left`` / ``right`` 各走 ``steps`` 步后，
        被**不同类别**种子吸收的概率（终局判据）。

        = (Σ_c a_c)(Σ_c b_c) - Σ_c a_c b_c。
        """
        if self.labels < 2:
            return 0.0
        va = self._vector(left, steps)
        vb = self._vector(right, steps)
        total = fsum(va) * fsum(vb)
        same = fsum(x * y for x, y in zip(va, vb))
        return max(0.0, total - same)

    def different_class_excluding(self, vertex: int, steps: int, label: int) -> float:
        """已有一位行者以类别 ``label`` 吸收时，另一位从 ``vertex`` 起走
        ``steps`` 步被**不同类别**种子吸收的概率。"""
        vector = self._vector(vertex, steps)
        if label < 0:
            return fsum(vector)
        return max(0.0, fsum(vector) - vector[label])

    def alive(self, vertex: int, steps: int) -> float:
        """从 ``vertex`` 起走 ``steps`` 步仍未吸收的概率。"""
        return max(0.0, 1.0 - fsum(self._vector(vertex, steps)))
