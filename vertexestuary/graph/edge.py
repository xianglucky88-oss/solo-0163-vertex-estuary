"""带权边的输入契约。"""
from dataclasses import dataclass
from math import isfinite

@dataclass(frozen=True)
class Edge:
    left: str
    right: str
    weight: float = 1.0
    source: str = 'default'

    def __post_init__(self):
        if not self.left or not self.right or self.left == self.right:
            raise ValueError('an edge needs two distinct named vertices')
        if not isfinite(self.weight) or self.weight <= 0:
            raise ValueError('edge weight must be positive and finite')
        if not isinstance(self.source, str) or not self.source:
            raise ValueError('edge source must be a nonempty string')
