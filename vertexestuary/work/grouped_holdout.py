"""按组留出标签并评估概率平方误差与来源倍率导数。"""
from math import fsum, isfinite
from types import MappingProxyType
from ..graph.scaled import scaled_transition, transition_derivative
from ..labels.seeds import encode_seeds
from ..labels.vectors import one_hot
from ..solve.boundary import component_solution
from ..report.grouped import GroupHoldout, GroupedHoldoutResult, NOT_ESTIMABLE

def _validated_inputs(graph, catalog, seeds, groups, multipliers):
    encoded = encode_seeds(graph, catalog, seeds)
    if not groups:
        raise ValueError('at least one holdout group is required')
    prepared = []
    seen = set()
    for group in groups:
        members = tuple(group)
        if not members:
            raise ValueError('holdout groups must be nonempty')
        ids = []
        for name in members:
            vertex = graph.index.id(name)
            if vertex not in encoded:
                raise ValueError(f'holdout vertex is not a seed: {name}')
            if vertex in seen:
                raise ValueError(f'seed appears in multiple holdout groups: {name}')
            seen.add(vertex)
            ids.append(vertex)
        prepared.append(tuple(ids))
    values = dict.fromkeys(graph.sources, 1.0)
    for source, value in (multipliers or {}).items():
        if source not in values:
            raise ValueError(f'unknown edge source: {source}')
        if not isfinite(value) or value <= 0:
            raise ValueError(f'multiplier must be positive and finite: {source}')
        values[source] = float(value)
    return encoded, prepared, values

def grouped_holdout(graph, catalog, seeds, groups, target_labels, *,
                    multipliers=None, batch_size=None):
    """对每个留出组交付可评估顶点数与各类别平均概率平方误差。

    groups: 每组为种子顶点名, 组间不相交。
    target_labels: 调用方指定的类别; 目标值为原标签是否属于该类别的 0/1 指示。
    multipliers: 各来源正权重倍率, 缺省为 1.0, 导数在此点求值。
    batch_size: 逻辑划批大小, 只改变处理顺序, 不改变结果。

    整批无可评估顶点时, 全批 MSE 与来源导数报告 not_estimable。
    """
    encoded, prepared, values = _validated_inputs(graph, catalog, seeds, groups, multipliers)
    width = len(catalog.labels)
    target_labels = tuple(target_labels)
    target_columns = tuple(catalog.encode(label) for label in target_labels)
    names = graph.index.names
    if batch_size is not None:
        if isinstance(batch_size, bool) or not isinstance(batch_size, int) or batch_size < 1:
            raise ValueError('batch_size must be a positive integer')

    transition = scaled_transition(graph, values)
    dtransitions = {source: transition_derivative(graph, values, source)
                    for source in graph.sources}
    component_of = {vertex: component
                    for component in graph.components for vertex in component}
    # 同一分量在相同存活种子下的边界方程与求解完全一致, 跨组精确复用。
    solution_cache = {}

    # 池化的平方误差与导数分子, 跨批用 fsum 汇总, 与划批方式无关。
    pooled_sse = {label: [] for label in target_labels}
    pooled_dsse = {source: {label: [] for label in target_labels}
                   for source in graph.sources}
    reports = []

    def run_group(members):
        held = set(members)
        remaining = {vertex: label for vertex, label in encoded.items()
                     if vertex not in held}
        group_sse = {label: [] for label in target_labels}
        group_dsse = {source: {label: [] for label in target_labels}
                      for source in graph.sources}
        abstained = []
        evaluable = 0

        def solution_for(vertex):
            component = component_of[vertex]
            support = frozenset(v for v in component if v in remaining)
            if not support:
                return None
            key = (component, support)
            if key not in solution_cache:
                free_set = set(component) - support
                fixed_rows = {v: one_hot(width, remaining[v]) for v in support}
                solution_cache[key] = component_solution(
                    transition, component, free_set, fixed_rows, width, dtransitions)
            return solution_cache[key]

        for vertex in members:
            solved = solution_for(vertex)
            if solved is None:
                # 留出后所在分量失去全部种子, 沿用弃权。
                abstained.append(names[vertex])
                continue
            probabilities, derivatives = solved
            row = probabilities[vertex]
            true_label = encoded[vertex]
            evaluable += 1
            for label, column in zip(target_labels, target_columns):
                target = 1.0 if true_label == column else 0.0
                group_sse[label].append((row[column] - target) ** 2)
                for source in graph.sources:
                    dprob = derivatives[source][vertex][column]
                    group_dsse[source][label].append(
                        2.0 * (row[column] - target) * dprob)
        group_mse = {}
        for label in target_labels:
            terms = group_sse[label]
            group_mse[label] = fsum(terms) / len(terms) if terms else NOT_ESTIMABLE
        reports.append(GroupHoldout(
            tuple(names[v] for v in members),
            tuple(abstained),
            evaluable,
            MappingProxyType(group_mse)))
        for label in target_labels:
            pooled_sse[label].extend(group_sse[label])
            for source in graph.sources:
                pooled_dsse[source][label].extend(group_dsse[source][label])

    if batch_size is None:
        for members in prepared:
            run_group(members)
    else:
        for start in range(0, len(prepared), batch_size):
            for members in prepared[start:start + batch_size]:
                run_group(members)

    total_evaluable = len(pooled_sse[target_labels[0]])
    if total_evaluable == 0:
        batch_mse = NOT_ESTIMABLE
        batch_derivatives = NOT_ESTIMABLE
    else:
        batch_mse = MappingProxyType({
            label: fsum(pooled_sse[label]) / total_evaluable
            for label in target_labels})
        batch_derivatives = MappingProxyType({
            source: MappingProxyType({
                label: fsum(pooled_dsse[source][label]) / total_evaluable
                for label in target_labels})
            for source in graph.sources})
    return GroupedHoldoutResult(
        catalog.labels,
        graph.sources,
        MappingProxyType(values),
        tuple(reports),
        total_evaluable,
        batch_mse,
        batch_derivatives)
