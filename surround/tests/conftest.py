import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("ISV_SURROUND_DATA", tempfile.mkdtemp(prefix="isv_surround_test_"))
