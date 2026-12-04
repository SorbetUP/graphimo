"""A normal Python experiment, runnable without Graphimo."""

# graphimo:node
def generate(n: int = 12, seed: int = 42):
    import random
    rng = random.Random(seed)
    return [round(rng.gauss(10, 2), 3) for _ in range(n)]


# graphimo:node
def normalize(data: list, scale: float = 1.0) -> list:
    import statistics
    mean = statistics.mean(data)
    std = statistics.pstdev(data) or 1.0
    return [round((x - mean) / std * scale, 4) for x in data]


# graphimo:node
def summarize(data: list) -> tuple[float, float]:
    import statistics
    mean = round(statistics.mean(data), 5)
    deviation = round(statistics.pstdev(data), 5)
    print(f'Mean: {mean} | Std: {deviation}')
    return mean, deviation


# graphimo:node
def plot(data: list):
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(figsize=(4.5, 2.5))
    ax.plot(data, marker='o', color='#457bcb')
    ax.set(title='Normalized values', xlabel='Sample')
    fig.tight_layout()
    return fig


if __name__ == '__main__':
    # graphimo:run
    # graphimo:instance 1a2b3c4d
    g_generate_1a2b3c4d = generate(n=12)
    # graphimo:instance 2a2b3c4d
    g_normalize_2a2b3c4d = normalize(data=g_generate_1a2b3c4d)
    # graphimo:instance 3a2b3c4d
    g_summarize_3a2b3c4d = summarize(data=g_normalize_2a2b3c4d)
    # graphimo:instance 4a2b3c4d
    g_plot_4a2b3c4d = plot(data=g_normalize_2a2b3c4d)
    pass
    # graphimo:end
