"""A small program that answers like deep_picker, which is not in HelSpin."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

posix = pytest.mark.skipif(sys.platform == "win32", reason="the stand-in is a script")

PROGRAM = '''#!{python}
import json, sys
given = dict(zip(sys.argv[1::2], sys.argv[2::2]))
if given.get("-h"):
    print("DEEP Picker package Version 1.2\\n-model   1")
    sys.exit()
{body}
json.dump(given, open({log!r}, "w"))
open(given["-out"], "w").write("""DATA  X_AXIS 1H 1 9 9ppm 7ppm
VARS   INDEX X_AXIS Y_AXIS X_PPM Y_PPM XW YW  X1 X3 Y1 Y3 HEIGHT ASS CONFIDENCE POINTER
FORMAT %5d %9.3f
    1    31.000    21.500  8.3 123.3  4.4  5.3 1 2 3 4 +1.0e+09 peak 0.90 <--
    2    41.000    31.000  8.1 121.3  4.4  5.3 1 2 3 4 -2.0e+09 peak 0.80 <--
    3    61.250    41.000  8.0 120.3  4.4  5.3 1 2 3 4 +4.0e+09 peak 0.95 <--
    4  9999.000    41.000  8.0 120.3  4.4  5.3 1 2 3 4 +4.0e+09 peak 0.95 <--
""")
'''


def write_stand_in(path: Path, body: str = "") -> Path:
    path.write_text(PROGRAM.format(python=sys.executable, body=body,
                                   log=str(path) + ".json"))
    path.chmod(0o755)
    return path
