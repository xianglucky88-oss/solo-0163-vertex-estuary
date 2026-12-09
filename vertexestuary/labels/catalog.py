"""固定概率列使用的标签顺序。"""
from dataclasses import dataclass

@dataclass(frozen=True)
class Catalog:
    labels: tuple[str, ...]

    def __post_init__(self):
        labels = tuple(self.labels)
        object.__setattr__(self, 'labels', labels)
        if not labels or any(not isinstance(label, str) or not label for label in labels):
            raise ValueError('labels must be nonempty strings')
        if len(set(labels)) != len(labels):
            raise ValueError('duplicate labels')

    def encode(self, label):
        try:
            return self.labels.index(label)
        except ValueError:
            raise ValueError(f'unknown label: {label}') from None

