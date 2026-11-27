#!/usr/bin/env python3
"""Ponto de entrada principal do ML Cupom Bot."""

from __future__ import annotations

import sys
from pathlib import Path

# Garante que ./src esteja no sys.path mesmo sem instalação editável
SRC_DIR = Path(__file__).resolve().parent / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from ml_cupom.cli import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
