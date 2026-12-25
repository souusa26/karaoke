"""Monta o zip para instalar o karaoke em outro computador (de um amigo).

Gera E:\\karaoke\\dist\\karaoke-amigo.zip com o programa inteiro, para rodar
sozinho naquele computador (preparar e cantar), sem nada desta casa:

    INSTALAR.bat, instalar.ps1, requisitos-*.txt, Abrir Karaoke.bat, LEIA-ME.txt
    karaoke-client\\  karaoke-slice\\  karaoke-server\\  shared\\

Fica de fora: musicas e pacotes, banco e fotos (data\\), configuracoes
(settings.json), o PIN desta casa (pin-padrao.json), logs e copias .bak.
O instalador pede para o amigo criar o PIN dele.

    E:\\karaoke\\.venv-client\\Scripts\\python.exe E:\\karaoke\\karaoke-setup\\gerar-pacote-amigo.py
"""

from __future__ import annotations

import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
AMIGO = Path(__file__).resolve().parent / "amigo"
OUT = ROOT / "dist" / "karaoke-amigo.zip"
TOP = "karaoke"                     # pasta criada ao descompactar

DIRS = ["karaoke-client", "karaoke-slice", "karaoke-server", "shared"]
SKIP_DIRS = {"__pycache__", "data", "logs", ".pytest_cache", "tom"}
SKIP_FILES = {"settings.json", "pin-padrao.json"}
SKIP_EXT = {".bak", ".pyc", ".log", ".db", ".sqlite"}


def wanted(rel: Path) -> bool:
    return (not any(p in SKIP_DIRS for p in rel.parts[:-1])
            and rel.name not in SKIP_FILES and rel.suffix not in SKIP_EXT)


def main() -> None:
    OUT.parent.mkdir(parents=True, exist_ok=True)
    n = 0
    with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted(AMIGO.iterdir()):
            z.write(f, f"{TOP}/{f.name}"); n += 1
        for d in DIRS:
            for f in sorted((ROOT / d).rglob("*")):
                rel = f.relative_to(ROOT / d)
                if f.is_file() and wanted(rel):
                    z.write(f, f"{TOP}/{d}/{rel.as_posix()}"); n += 1
    print(f"{OUT}  ({n} arquivos, {OUT.stat().st_size / 1e6:.1f} MB)")


if __name__ == "__main__":
    main()
