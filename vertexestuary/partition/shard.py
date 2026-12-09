"""分区批推理的分片输入契约。

每个分片持有自己的顶点、区内边以及指向其他分片的跨区边。
跨区边可以在任一分片登记（边的归属可改变），装配时按无序顶点对
对账并合并平行边，因此分区方式、输入顺序与边的归属都不改变图语义。
"""
from dataclasses import dataclass

from ..graph.edge import Edge


@dataclass(frozen=True)
class Shard:
    name: str
    vertices: tuple[str, ...]
    internal: tuple[Edge, ...] = ()
    boundary: tuple[Edge, ...] = ()

    def __post_init__(self):
        if not isinstance(self.name, str) or not self.name:
            raise ValueError('a shard needs a nonempty name')
        object.__setattr__(self, 'vertices', tuple(self.vertices))
        object.__setattr__(self, 'internal', tuple(self.internal))
        object.__setattr__(self, 'boundary', tuple(self.boundary))
        if not self.vertices:
            raise ValueError(f'shard {self.name!r} needs at least one vertex')
        if any(not isinstance(name, str) or not name for name in self.vertices):
            raise ValueError('vertex names must be nonempty strings')
        if len(set(self.vertices)) != len(self.vertices):
            raise ValueError(f'duplicate vertex inside shard {self.name!r}')
        membership = set(self.vertices)
        for edge in self.internal:
            if edge.left not in membership or edge.right not in membership:
                raise ValueError(f'internal edge {edge} leaves shard {self.name!r}')
        for edge in self.boundary:
            inside = edge.left in membership
            outside = edge.right in membership
            if inside == outside:
                raise ValueError(f'boundary edge {edge} must touch shard {self.name!r} exactly once')
