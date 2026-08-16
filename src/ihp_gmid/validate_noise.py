#!/usr/bin/env python3
"""CLI: compare PSP sid/sfl to .noise at one bias. Gate for LUT regeneration."""

import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "vendor")))

from ihp_gmid.noise.validation import main

if __name__ == "__main__":
    raise SystemExit(main())
