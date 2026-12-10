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

def sourced_example():
    """同一对顶点由多个来源连接, 并含留出后失去全部种子的分量。"""
    graph = Graph.build(
        ('west', 'ridge', 'pass', 'east', 'island', 'reef', 'butte'), (
            Edge('west', 'ridge', 2.0, 'survey'),
            Edge('west', 'ridge', 1.0, 'satellite'),
            Edge('ridge', 'pass', 1.0, 'survey'),
            Edge('ridge', 'pass', 2.0, 'satellite'),
            Edge('pass', 'east', 3.0, 'survey'),
            Edge('pass', 'east', 1.0, 'satellite'),
            Edge('island', 'reef', 1.0, 'survey'),
            Edge('butte', 'reef', 1.0, 'satellite'),
        ))
    catalog = Catalog(('alpine', 'coastal'))
    seeds = {'west': 'alpine', 'east': 'coastal',
             'ridge': 'alpine', 'reef': 'coastal'}
    # 第一组留出后主分量仍有 ridge 种子, 可评估;
    # 第二组留出 reef 后 island/butte/reef 分量失去唯一种子, 弃权。
    groups = (('west', 'east'), ('reef',))
    return graph, catalog, seeds, groups
