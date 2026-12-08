import os, sys
from pathlib import Path

os.environ["PANDAS_COPY_ON_WRITE"] = "1"          # as pandas 3, which the Macs may have: what pandas hands out is read-only
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import config  # noqa: F401,E402  (first: puts modelV4/base on the path and stops .pyc files being written there)
