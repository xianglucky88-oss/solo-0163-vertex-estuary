"""按组留出复核的可发布结果。"""
from dataclasses import dataclass
from types import MappingProxyType
from typing import Mapping

NOT_ESTIMABLE = 'not_estimable'

@dataclass(frozen=True)
class GroupHoldout:
    group: tuple[str, ...]
    abstained: tuple[str, ...]
    evaluable: int
    mean_squared_error: Mapping[str, object]

@dataclass(frozen=True)
class GroupedHoldoutResult:
    labels: tuple[str, ...]
    sources: tuple[str, ...]
    multipliers: Mapping[str, float]
    groups: tuple[GroupHoldout, ...]
    batch_evaluable: int
    batch_mean_squared_error: object
    batch_derivatives: object

    def as_dict(self):
        if isinstance(self.batch_derivatives, str):
            derivatives = self.batch_derivatives
        else:
            derivatives = {source: dict(columns)
                           for source, columns in self.batch_derivatives.items()}
        if isinstance(self.batch_mean_squared_error, str):
            mse = self.batch_mean_squared_error
        else:
            mse = dict(self.batch_mean_squared_error)
        return {
            'labels': list(self.labels),
            'sources': list(self.sources),
            'multipliers': dict(self.multipliers),
            'groups': [
                {
                    'group': list(item.group),
                    'abstained': list(item.abstained),
                    'evaluable': item.evaluable,
                    'mean_squared_error': dict(item.mean_squared_error),
                }
                for item in self.groups
            ],
            'batch_evaluable': self.batch_evaluable,
            'batch_mean_squared_error': mse,
            'batch_derivatives': derivatives,
        }
