"""保存概率行、活动范围及迭代状态。"""
from dataclasses import dataclass
from typing import Mapping

@dataclass(frozen=True)
class Result:
    labels: tuple[str, ...]
    probabilities: Mapping[str, tuple[float, ...]]
    unresolved: tuple[str, ...]
    steps: int
    residual: float
    converged: bool

