"""构造明确标签和均匀先验的概率行。"""
def one_hot(size, selected):
    return tuple(float(i == selected) for i in range(size))

def uniform(size):
    return (1.0 / size,) * size

