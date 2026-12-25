"""Coloca a pasta shared/ (raiz do projeto) no sys.path.

scoring.py, yin.py e loudness.py existem numa copia so, em E:\\karaoke\\shared. Nunca copie
esses arquivos para dentro do cliente. Importe este modulo antes deles.
"""

from __future__ import annotations

import sys
from pathlib import Path

CLIENT_DIR = Path(__file__).resolve().parent.parent
SHARED_DIR = CLIENT_DIR.parent / "shared"

if str(SHARED_DIR) not in sys.path:
    sys.path.insert(0, str(SHARED_DIR))
