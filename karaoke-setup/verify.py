"""
verify.py - Confere se o ambiente esta de pe.

Existe por um motivo concreto: o torch instala sem erro nenhum mesmo quando o
pip pega a versao CPU em vez da CUDA. Nada reclama, nada falha, e o Demucs
passa a levar minutos em vez de segundos. Sem uma verificacao explicita, isso
so aparece semanas depois como "ta lento".

Uso:
    python verify.py --client     confere o que o notebook precisa
    python verify.py --server     confere o que o desktop precisa
    python verify.py --server --warm-models   baixa tambem os pesos do Demucs

Sai com codigo 1 se algo essencial estiver faltando.
"""

from __future__ import annotations

import argparse
import importlib
import shutil
import subprocess
import sys

OK = "  [ok]  "
WARN = "  [av]  "
BAD = "  [!!]  "

problems: list[str] = []
warnings_: list[str] = []


def ok(msg: str) -> None:
    print(OK + msg)


def warn(msg: str, hint: str = "") -> None:
    print(WARN + msg)
    if hint:
        print(" " * 9 + hint)
    warnings_.append(msg)


def bad(msg: str, hint: str = "") -> None:
    print(BAD + msg)
    if hint:
        print(" " * 9 + hint)
    problems.append(msg)


def head(title: str) -> None:
    print(f"\n{title}\n" + "-" * 66)


# --------------------------------------------------------------------------

def check_python() -> None:
    head("PYTHON")
    v = sys.version_info
    label = f"{v.major}.{v.minor}.{v.micro}"
    if v < (3, 10):
        bad(f"Python {label}: muito antigo",
            "Instale 3.11 ou 3.12 em python.org")
    elif v >= (3, 14):
        warn(f"Python {label}: muito novo",
             "torch e demucs costumam demorar a publicar wheel. Se a instalacao "
             "falhar, use 3.12")
    else:
        ok(f"Python {label}")

    if sys.prefix == sys.base_prefix:
        warn("rodando fora de ambiente virtual",
             "os scripts .bat criam um .venv. Prefira usar ele")
    else:
        ok("ambiente virtual ativo")


HINTS = {
    # sounddevice levanta OSError, nao ImportError, quando o pacote esta
    # instalado mas a biblioteca nativa nao. Um verificador que quebra em vez
    # de reportar e pior que verificador nenhum.
    "sounddevice": "o pacote esta instalado mas o PortAudio nativo nao foi "
                   "encontrado. No Windows ele vem junto; em Linux: "
                   "apt install libportaudio2",
    "soundfile": "falta a libsndfile nativa. Em Linux: apt install libsndfile1",
}


def check_import(module: str, label: str | None = None, hard: bool = True) -> object | None:
    """
    Importa e reporta. Captura Exception e nao apenas ImportError de proposito:
    varios pacotes com dependencia nativa falham com OSError no import.
    """
    name = label or module
    try:
        mod = importlib.import_module(module)
    except ImportError as e:
        (bad if hard else warn)(f"{name}: nao instalado", str(e)[:120])
        return None
    except Exception as e:
        (bad if hard else warn)(
            f"{name}: instalado mas nao carrega ({type(e).__name__})",
            HINTS.get(module, str(e)[:120]),
        )
        return None
    version = getattr(mod, "__version__", "?")
    ok(f"{name} {version}")
    return mod


def check_core() -> None:
    head("BIBLIOTECAS BASE")
    check_import("numpy")
    check_import("scipy")


def check_ffmpeg() -> None:
    head("FFMPEG")
    for tool in ("ffmpeg", "ffprobe"):
        path = shutil.which(tool)
        if not path:
            bad(f"{tool} nao esta no PATH",
                "Windows: winget install Gyan.FFmpeg   (depois feche e reabra o terminal)")
            continue
        try:
            out = subprocess.run([tool, "-version"], capture_output=True,
                                 text=True, timeout=10)
            first = out.stdout.splitlines()[0] if out.stdout else "?"
            ok(f"{tool}: {first[:52]}")
        except Exception as e:
            bad(f"{tool} encontrado mas nao executa", str(e)[:120])


def check_client() -> None:
    head("AUDIO (CLIENTE)")
    sf = check_import("soundfile")
    sd = check_import("sounddevice")
    if sd is None:
        return
    try:
        devices = sd.query_devices()
    except Exception as e:
        bad("nao consegui listar dispositivos de audio", str(e)[:120])
        return

    ins = [d for d in devices if d["max_input_channels"] > 0]
    outs = [d for d in devices if d["max_output_channels"] > 0]

    if not ins:
        bad("nenhum dispositivo de entrada",
            "conecte um microfone e rode de novo")
    else:
        ok(f"{len(ins)} dispositivos de entrada")
    if not outs:
        bad("nenhum dispositivo de saida")
    else:
        ok(f"{len(outs)} dispositivos de saida")

    try:
        di, do = sd.default.device
        if di is not None and di >= 0:
            ok(f"entrada padrao: {devices[di]['name'][:44]}")
        if do is not None and do >= 0:
            ok(f"saida padrao:   {devices[do]['name'][:44]}")
    except Exception:
        warn("nao consegui ler os dispositivos padrao")

    print()
    print("       Lembre: use FONE DE OUVIDO. Com caixa de som o microfone")
    print("       capta a propria musica e a pontuacao sai errada.")


def check_server(warm: bool) -> None:
    head("MACHINE LEARNING (SERVIDOR)")
    torch = check_import("torch")
    check_import("torchaudio")
    check_import("demucs")
    check_import("torchcrepe")

    if torch is None:
        return

    head("CUDA")
    build = getattr(torch.version, "cuda", None)
    if build:
        ok(f"torch compilado com CUDA {build}")
    else:
        bad("torch foi instalado na versao CPU",
            "e o erro silencioso mais comum. Veja as instrucoes no fim")

    if not torch.cuda.is_available():
        bad("torch.cuda.is_available() devolveu False",
            "a GPU nao vai ser usada. O Demucs vai levar minutos por musica")
        return

    n = torch.cuda.device_count()
    ok(f"{n} GPU(s) visivel(is)")
    for i in range(n):
        props = torch.cuda.get_device_properties(i)
        vram = props.total_memory / (1024 ** 3)
        ok(f"GPU {i}: {props.name}, {vram:.1f} GB, "
           f"compute {props.major}.{props.minor}")
        if vram < 6:
            warn("menos de 6 GB de VRAM",
                 "rode os modelos em sequencia e descarregue cada um da memoria")

    try:
        a = torch.randn(512, 512, device="cuda")
        (a @ a).sum().item()
        torch.cuda.synchronize()
        ok("multiplicacao de matriz na GPU funcionou")
    except Exception as e:
        bad("GPU visivel mas calculo falhou", str(e)[:140])

    if warm:
        head("PESOS DOS MODELOS")
        try:
            from demucs.pretrained import get_model
            get_model("htdemucs")
            ok("pesos do htdemucs em cache")
        except Exception as e:
            warn("nao consegui baixar os pesos do htdemucs agora",
                 f"serao baixados na primeira musica. {str(e)[:90]}")


def check_optional() -> None:
    head("OPCIONAIS")
    if shutil.which("fpcalc"):
        ok("fpcalc (Chromaprint) disponivel: identificacao automatica ligada")
    else:
        print(WARN + "fpcalc ausente: a ingestao segue com tags e nome do arquivo")
        print(" " * 9 + "Windows: winget install AcoustID.Chromaprint")
        print(" " * 9 + "Nao e obrigatorio. Melhora o catalogo, nao e requisito")


# --------------------------------------------------------------------------

CUDA_HELP = """
COMO CONSERTAR O TORCH SEM CUDA

  1. Desinstale o que esta la:
       pip uninstall -y torch torchaudio

  2. Veja em https://pytorch.org/get-started/locally/ qual variante de CUDA
     esta disponivel hoje (o site muda as opcoes com o tempo).

  3. Instale apontando para o indice correspondente. Para uma RTX 3060
     qualquer variante de CUDA 11.8 em diante serve:

       pip install torch torchaudio --index-url https://download.pytorch.org/whl/cu128
       pip install torch torchaudio --index-url https://download.pytorch.org/whl/cu126
       pip install torch torchaudio --index-url https://download.pytorch.org/whl/cu121

  4. Rode este verify.py de novo.

  Se nenhuma funcionar, confira se o driver da NVIDIA esta instalado rodando
  nvidia-smi no terminal. Sem driver, nenhuma variante vai funcionar.
"""


def main() -> None:
    ap = argparse.ArgumentParser(description="Confere o ambiente do karaoke")
    ap.add_argument("--client", action="store_true")
    ap.add_argument("--server", action="store_true")
    ap.add_argument("--warm-models", action="store_true")
    args = ap.parse_args()

    if not args.client and not args.server:
        args.client = args.server = True

    print("=" * 66)
    print("VERIFICACAO DE AMBIENTE")
    print("=" * 66)

    check_python()
    check_core()
    check_ffmpeg()
    if args.client:
        check_client()
    if args.server:
        check_server(args.warm_models)
        check_optional()

    print("\n" + "=" * 66)
    if problems:
        print(f"{len(problems)} problema(s) a resolver:")
        for p in problems:
            print(f"  - {p}")
        if any("CPU" in p or "cuda" in p.lower() for p in problems):
            print(CUDA_HELP)
        sys.exit(1)

    if warnings_:
        print(f"tudo essencial presente, com {len(warnings_)} aviso(s)")
    else:
        print("ambiente completo, pode seguir")
    sys.exit(0)


if __name__ == "__main__":
    main()
