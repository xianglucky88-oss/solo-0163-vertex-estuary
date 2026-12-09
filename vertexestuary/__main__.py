"""运行具名业务样例。"""
import argparse
import json
import sys
from . import Options, diffuse
from .graph.degree import weighted_degrees
from .report.compare import max_difference
from .report.coverage import component_coverage
from .report.decision import decisions
from .sample import example
from .work.rounds import rounds
from .work.holdout import holdout

CASES = ('components', 'degrees', 'iterate', 'direct', 'compare', 'budget',
         'decisions', 'rounds', 'holdout', 'validation')

ROUTE_SUBCOMMANDS = ('routes', 'route')


def _maybe_dispatch_routes(argv):
    """把 ``python3 -m vertexestuary routes ...`` 转发给路线查询 CLI。"""
    if argv and argv[0] in ROUTE_SUBCOMMANDS:
        from .routes.cli import main as routes_main
        return routes_main(argv[1:])
    return None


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
    try:
        diffuse(graph, catalog, {'absent': 'alpine'})
    except ValueError as exc:
        return str(exc)
    raise RuntimeError('invalid seed unexpectedly accepted')

def main():
    route_rc = _maybe_dispatch_routes(sys.argv[1:])
    if route_rc is not None:
        raise SystemExit(route_rc)
    parser = argparse.ArgumentParser()
    parser.add_argument('case', nargs='?', choices=CASES)
    selection = parser.parse_args().case
    for case in (selection,) if selection else CASES:
        print(json.dumps({'workflow': case, 'result': run(case)}, sort_keys=True))

if __name__ == '__main__':
    main()

