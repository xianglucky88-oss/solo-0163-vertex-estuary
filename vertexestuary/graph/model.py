"""持有不可变图快照。"""
from dataclasses import dataclass
from .index import VertexIndex
from .source_adjacency import source_records, merged_adjacency
from .weights import normalize
from .components import components

@dataclass(frozen=True)
class Graph:
    index: VertexIndex
    adjacency: tuple
    transition: tuple
    components: tuple
    sources: tuple
    source_adjacency: dict

    @classmethod
    def build(cls, names, edges):
        index = VertexIndex(names)
        records, sources = source_records(index, edges)
        rows = merged_adjacency(records, len(index.names))
        return cls(index, rows, normalize(rows), components(rows), sources, records)
