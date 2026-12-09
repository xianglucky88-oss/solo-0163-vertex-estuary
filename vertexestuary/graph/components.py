"""独立标记图中的连通组件。"""
from collections import deque

def components(rows):
    unseen = set(range(len(rows)))
    groups = []
    for start in range(len(rows)):
        if start not in unseen:
            continue
        queue, group = deque([start]), []
        unseen.remove(start)
        while queue:
            vertex = queue.popleft()
            group.append(vertex)
            for neighbor, _ in rows[vertex]:
                if neighbor in unseen:
                    unseen.remove(neighbor)
                    queue.append(neighbor)
        groups.append(tuple(sorted(group)))
    return tuple(groups)

