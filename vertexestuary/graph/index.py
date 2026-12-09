"""图顶点的稳定整数编号。"""
from types import MappingProxyType

class VertexIndex:
    def __init__(self, names):
        self.names = tuple(names)
        if any(not isinstance(name, str) or not name for name in self.names):
            raise ValueError('vertex names must be nonempty strings')
        self.positions = MappingProxyType({name: i for i, name in enumerate(self.names)})
        if len(self.positions) != len(self.names):
            raise ValueError('duplicate vertex name')

    def id(self, name):
        try:
            return self.positions[name]
        except KeyError:
            raise ValueError(f'unknown vertex: {name}') from None

