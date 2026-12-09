"""支持保留区内边表的跨区批推理。"""
from .shard import Shard
from .assembly import PartitionedGraph, assemble
from .batch import batch_diffuse

__all__ = ['Shard', 'PartitionedGraph', 'assemble', 'batch_diffuse']
