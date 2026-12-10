"""运行具名业务样例。"""
import argparse
import json
from . import Options, diffuse
from .graph.degree import weighted_degrees
from .report.compare import max_difference
from .report.coverage import component_coverage
from .report.decision import decisions
from .sample import example
from .work.rounds import rounds
from .work.holdout import holdout

CASES = ('components', 'degrees', 'iterate', 'direct', 'compare', 'budget',
         'decisions', 'rounds', 'holdout', 'validation', 'encounters')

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
    if case == 'encounters':
        return run_encounters()
    try:
        diffuse(graph, catalog, {'absent': 'alpine'})
    except ValueError as exc:
        return str(exc)
    raise RuntimeError('invalid seed unexpectedly accepted')

def run_encounters():
    """两位行者从不同起点出发的相遇与不同类别吸收样例。"""
    from .encounters import bundle_from_request, solve_bundle

    request = {
        'graph': {
            'vertices': ['s-alpine', 's-coastal', 'ridge', 'pass', 'bend'],
            'edges': [['s-alpine', 'ridge', 1], ['ridge', 'bend', 1],
                      ['bend', 'pass', 1], ['pass', 's-coastal', 1],
                      ['ridge', 'pass', 1]],
        },
        'partition': {'western': ['s-alpine', 'ridge'], 'central': ['bend', 'pass'],
                      'eastern': ['s-coastal']},
        'seeds': {'s-alpine': 'alpine', 's-coastal': 'coastal'},
        'queries': [{'id': 'ridge-pass', 'start_a': 'ridge', 'start_b': 'pass',
                     'meeting_deadline': 3, 'absorption_deadline': 6}],
    }
    result = solve_bundle(bundle_from_request(request))[0]
    return result.to_dict()

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('case', nargs='?', choices=CASES)
    selection = parser.parse_args().case
    for case in (selection,) if selection else CASES:
        print(json.dumps({'workflow': case, 'result': run(case)}, sort_keys=True))

if __name__ == '__main__':
    main()

