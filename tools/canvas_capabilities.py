"""Print actual app canvas capabilities without launching an app or a worker."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from dydact.canvas.engine import capabilities

if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--app', default='illustrator')
    args = parser.parse_args()
    print(json.dumps(capabilities(args.app), indent=2))
