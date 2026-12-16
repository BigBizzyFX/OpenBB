import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
os.environ.setdefault("DATA_SOURCE", "synthetic")
os.environ.setdefault("SCAN_ON_STARTUP", "0")
os.environ.setdefault("DATA_CACHE_DIR", str(ROOT / ".pytest_cache" / "data"))
