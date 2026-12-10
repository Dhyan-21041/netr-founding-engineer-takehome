"""Load optional local provider configuration without overriding the environment."""
import os
from pathlib import Path


def load_local_env(path=None):
    path = Path(path) if path else Path(__file__).resolve().parents[2] / '.env'
    if not path.exists():
        return
    for raw in path.read_text().splitlines():
        line = raw.strip()
        if not line or line.startswith('#') or '=' not in line:
            continue
        name, value = line.removeprefix('export ').split('=', 1)
        name, value = name.strip(), value.strip()
        if not name.isidentifier() or not value:
            continue
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ('"', "'"):
            value = value[1:-1]
        if value:
            os.environ.setdefault(name, value)
