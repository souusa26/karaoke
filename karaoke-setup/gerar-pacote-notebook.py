"""Monta o pacote de instalacao do cliente para o notebook.

Gera E:\\karaoke\\dist\\karaoke-notebook.zip so com o codigo que o cliente
precisa (sem musicas, sem banco, sem configuracoes desta maquina):

    karaoke-client\\      app (QML, motor, pagina dos convidados)
    shared\\              scoring.py, yin.py, loudness.py, keyshift.py e syllables.py
    karaoke-server\\      so db.py e providers\\ (o cliente importa o formato)
    instalar-notebook.ps1
    preparar ambiente.bat, karaoke_ext.bat   (os dois de clicar no notebook)

Leve para o notebook (pendrive, Taildrop do Tailscale, pasta compartilhada),
descompacte onde quiser (ex.: C:\\karaoke) e clique em "preparar ambiente".

    E:\\karaoke\\.venv-client\\Scripts\\python.exe E:\\karaoke\\karaoke-setup\\gerar-pacote-notebook.py

Fonte unica: o tutorial fica na raiz; o zip e o tutorial de
preparacao-ambiente\\Fora da rede\\ sao copiados daqui a cada execucao, para
nao ficarem desatualizados.
"""

from __future__ import annotations

import shutil
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "dist" / "karaoke-notebook.zip"
SETUP_DIR = ROOT / "preparacao-ambiente" / "Fora da rede"   # o que levar ao notebook
TUTORIAL = ROOT / "Tutorial instalação fora da rede.html"

SKIP_DIRS = {"__pycache__", "data", "logs", ".pytest_cache"}
SKIP_FILES = {"settings.json"}


def add_tree(z: zipfile.ZipFile, src: Path, arc: str) -> int:
    n = 0
    for f in sorted(src.rglob("*")):
        rel = f.relative_to(src)
        if any(p in SKIP_DIRS for p in rel.parts) or f.name in SKIP_FILES or not f.is_file():
            continue
        if f.suffix in (".pyc", ".png", ".log") and "qml" not in rel.parts:
            continue
        z.write(f, f"{arc}/{rel.as_posix()}")
        n += 1
    return n


def main() -> int:
    OUT.parent.mkdir(exist_ok=True)
    with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED) as z:
        n = add_tree(z, ROOT / "karaoke-client", "karaoke-client")
        n += add_tree(z, ROOT / "shared", "shared")
        z.write(ROOT / "karaoke-server" / "db.py", "karaoke-server/db.py")
        n += 1 + add_tree(z, ROOT / "karaoke-server" / "providers", "karaoke-server/providers")
        z.write(ROOT / "karaoke-setup" / "instalar-notebook.ps1", "instalar-notebook.ps1")
        n += 1
        for bat in ("preparar ambiente.bat", "karaoke_ext.bat"):   # os dois de clicar do notebook
            z.write(ROOT / bat, bat)
            n += 1
        if TUTORIAL.exists():
            z.write(TUTORIAL, TUTORIAL.name)
            n += 1
    print(f"{OUT}  ({n} arquivos, {OUT.stat().st_size / 1e6:.1f} MB)")
    if SETUP_DIR.is_dir():
        shutil.copy2(OUT, SETUP_DIR / OUT.name)
        if TUTORIAL.exists():
            shutil.copy2(TUTORIAL, SETUP_DIR / TUTORIAL.name)
        print(f"copiado para {SETUP_DIR}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
