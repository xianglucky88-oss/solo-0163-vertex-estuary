"""运行具名业务样例。"""
import argparse
import json
from . import Options, diffuse
from .graph.degree import weighted_degrees
from .report.compare import max_difference
from .report.coverage import component_coverage
from .report.decision import decisions
from .sample import (
    example,
    example_labels,
    partitioned_variants,
)
from .partition import assemble, batch_diffuse
from .work.rounds import rounds
from .work.holdout import holdout

CASES = ('components', 'degrees', 'iterate', 'direct', 'compare', 'budget',
         'decisions', 'rounds', 'holdout', 'validation', 'partitions')

def run(case):
    graph, catalog, seeds = example()
    if case == 'components':
        return component_coverage(graph, diffuse(graph, catalog, seeds), seeds)
    if case == 'degrees':
        return weighted_degrees(graph)
    if case in ('iterate', 'direct'):
        result = diffuse(graph, catalog, seeds, exact=case == 'direct')
        return {'rows': dict(result.probabilities), 'steps': result.steps, 'residual': result.residual}
    if case == 'compare':
        return max_difference(diffuse(graph, catalog, seeds), diffuse(graph, catalog, seeds, exact=True))
    if case == 'budget':
        result = diffuse(graph, catalog, seeds, Options(max_steps=1))
        return {'steps': result.steps, 'converged': result.converged}
    if case == 'decisions':
        return decisions(diffuse(graph, catalog, seeds), .7)
    if case == 'rounds':
        return [decisions(result) for result in rounds(graph, catalog, (seeds, {'reef': 'coastal'}), Options())]
    if case == 'holdout':
        return holdout(graph, catalog, seeds)
    if case == 'partitions':
        return run_partitions()
    try:
        diffuse(graph, catalog, {'absent': 'alpine'})
    except ValueError as exc:
        return str(exc)
    raise RuntimeError('invalid seed unexpectedly accepted')

def run_partitions():
    graph, _, seeds = example()
    catalog, _ = example_labels()
    whole = diffuse(graph, catalog, seeds)
    whole_exact = diffuse(graph, catalog, seeds, exact=True)
    variants = partitioned_variants()
    reports = {}
    for label, shards in variants.items():
        partition = assemble(shards)
        result = batch_diffuse(partition, catalog, seeds)
        exact = batch_diffuse(partition, catalog, seeds, exact=True)
        budgeted = batch_diffuse(partition, catalog, seeds, Options(max_steps=1))
        reports[label] = {
            'shards': list(partition.shard_names),
            'max_error_vs_whole': max_difference(whole, result),
            'max_error_vs_exact': max_difference(whole_exact, exact),
            'unresolved': list(result.unresolved),
            'steps': result.steps,
            'residual': result.residual,
            'converged': result.converged,
            'budget_steps': budgeted.steps,
            'budget_converged': budgeted.converged,
            'budget_residual': budgeted.residual,
        }
    return reports

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('case', nargs='?', choices=CASES)
    selection = parser.parse_args().case
    for case in (selection,) if selection else CASES:
        print(json.dumps({'workflow': case, 'result': run(case)}, sort_keys=True))

if __name__ == '__main__':
    main()

