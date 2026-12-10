"""持有不可变图快照。"""
from dataclasses import dataclass
from .index import VertexIndex
from .adjacency import adjacency
from .weights import normalize, normalize_exact
from .components import components


@dataclass(frozen=True)
class Graph:
    index: VertexIndex
    adjacency: tuple
    transition: tuple
    components: tuple
    exact_transition: tuple = ()

    @classmethod
    def build(cls, names, edges):
        index = VertexIndex(names)
        rows = adjacency(index, edges)
        return cls(index, rows, normalize(rows), components(rows),
                   normalize_exact(rows))
