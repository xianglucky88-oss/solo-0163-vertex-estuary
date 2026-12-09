"""提供带平行边和无种子组件的本地输入。"""
from .graph.edge import Edge
from .graph.model import Graph
from .labels.catalog import Catalog
from .partition import Shard


def example():
    graph = Graph.build(('west', 'ridge', 'pass', 'east', 'island', 'reef'), (
        Edge('west', 'ridge'), Edge('west', 'ridge'), Edge('ridge', 'pass'),
        Edge('pass', 'east', 3), Edge('island', 'reef'),
    ))
    return graph, Catalog(('alpine', 'coastal')), {'west': 'alpine', 'east': 'coastal'}


def example_labels():
    return Catalog(('alpine', 'coastal')), {'west': 'alpine', 'east': 'coastal'}


def partitioned_example():
    """与 example() 同一多重图的规范四分片切法。

    central 分片自身没有种子，只能经跨区边连到 west、east 的种子；
    isolated 分片在整图层面也到不了种子，必须继续弃权。
    """
    return (
        Shard('western', ('west', 'ridge'),
              internal=(Edge('west', 'ridge'), Edge('west', 'ridge')),
              boundary=(Edge('ridge', 'pass'),)),
        Shard('central', ('pass',),
              boundary=(Edge('ridge', 'pass'), Edge('pass', 'east', 3))),
        Shard('eastern', ('east',)),
        Shard('isolated', ('island', 'reef'),
              internal=(Edge('island', 'reef'),)),
    )


def partitioned_variants():
    """同一多重图的不同分片视图：改分区、改顺序、改跨区边归属。"""
    canonical = partitioned_example()
    repartitioned = (
        Shard('alpha', ('west', 'ridge'),
              internal=(Edge('west', 'ridge'), Edge('west', 'ridge')),
              boundary=(Edge('ridge', 'pass'),)),
        Shard('beta', ('pass', 'east'),
              internal=(Edge('pass', 'east', 3),),
              boundary=(Edge('pass', 'ridge'),)),
        Shard('gamma', ('reef', 'island'),
              internal=(Edge('reef', 'island'),)),
    )
    reordered = (
        Shard('isolated', ('reef', 'island'),
              internal=(Edge('reef', 'island'),)),
        Shard('eastern', ('east',),
              boundary=(Edge('east', 'pass', 3),)),
        Shard('central', ('pass',),
              boundary=(Edge('pass', 'ridge'),)),
        Shard('western', ('ridge', 'west'),
              internal=(Edge('ridge', 'west'), Edge('ridge', 'west')),
              boundary=(Edge('pass', 'ridge'),)),
    )
    shared_views = (
        Shard('western', ('west', 'ridge'),
              internal=(Edge('west', 'ridge'), Edge('west', 'ridge')),
              boundary=(Edge('ridge', 'pass'),)),
        Shard('central', ('pass',),
              boundary=(Edge('ridge', 'pass'), Edge('pass', 'east', 3))),
        Shard('eastern', ('east',),
              boundary=(Edge('pass', 'east', 3),)),
        Shard('isolated', ('island', 'reef'),
              internal=(Edge('island', 'reef'),)),
    )
    return {
        'canonical': canonical,
        'repartitioned': repartitioned,
        'reordered': reordered,
        'shared_views': shared_views,
    }

