"""Las pruebas de machines reutilizan los paquetes de ejemplo de `tests/package_samples.py`."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
