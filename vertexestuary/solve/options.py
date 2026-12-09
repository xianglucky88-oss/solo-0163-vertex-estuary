"""验证扩散迭代预算和停止配置。"""
from dataclasses import dataclass
from math import isfinite

@dataclass(frozen=True)
class Options:
    tolerance: float = 1e-10
    max_steps: int = 2000

    def __post_init__(self):
        if not isfinite(self.tolerance) or self.tolerance <= 0:
            raise ValueError('tolerance must be positive and finite')
        if isinstance(self.max_steps, bool) or not isinstance(self.max_steps, int) or self.max_steps < 1:
            raise ValueError('max_steps must be a positive integer')

