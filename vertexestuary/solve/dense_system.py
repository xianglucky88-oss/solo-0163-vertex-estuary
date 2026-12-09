"""生成用于复核的自由顶点边界值方程。"""
def build_system(transition, rows, free, width):
    positions = {vertex: i for i, vertex in enumerate(free)}
    size = len(free)
    table = []
    for i, vertex in enumerate(free):
        row = [0.0] * (size + width)
        row[i] = 1.0
        for other, weight in transition[vertex]:
            if other in positions:
                row[positions[other]] -= weight
            else:
                for label, probability in enumerate(rows[other]):
                    row[size + label] += weight * probability
        table.append(row)
    return table

