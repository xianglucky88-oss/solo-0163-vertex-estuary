"""提供带平行边和无种子组件的本地输入。"""
from .graph.edge import Edge
from .graph.model import Graph
from .labels.catalog import Catalog

def example():
    graph = Graph.build(('west', 'ridge', 'pass', 'east', 'island', 'reef'), (
        Edge('west', 'ridge'), Edge('west', 'ridge'), Edge('ridge', 'pass'),
        Edge('pass', 'east', 3), Edge('island', 'reef'),
    ))
    return graph, Catalog(('alpine', 'coastal')), {'west': 'alpine', 'east': 'coastal'}

