"""Create a blank, standard-Python Graphimo project."""
from pathlib import Path
import argparse
TEMPLATE='''"""My Graphimo experiment — standard Python."""

# graphimo:node
def example(value: float = 1.0) -> float:
    return value * 2


if __name__ == '__main__':
    # graphimo:run
    pass
    # graphimo:end
'''

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('path', type=Path)
    args=p.parse_args()
    args.path.parent.mkdir(parents=True, exist_ok=True)
    with args.path.open('x', encoding='utf-8') as f:
        f.write(TEMPLATE)

if __name__ == '__main__':
    main()
