"""O que a TV e o celular dizem quando algo falha: o que houve e o que fazer.

Ate 23/12/2026 a frase da biblioteca ia direto para a tela ("Error opening Stream:
Device unavailable [PaErrorCode -9985]"), em ingles e sem o proximo passo. O codigo
curto continua no fim, entre parenteses, para quem for investigar.
"""

from __future__ import annotations

import re

from .server_client import OfflineError, ServerError

PAIR = ("Este microfone e esta saída de som não funcionam juntos.",
        "Escolha outro par em Configurações > Microfone")
# codigos do PortAudio (portaudio.h): o que houve, o que fazer
SOUND = {
    -9985: ("O microfone ou a saída de som está em uso por outro programa, ou foi desligado.",
            "Feche o outro programa e confira os cabos"),
    -9993: PAIR, -9997: PAIR, -9998: PAIR,
    -9996: ("O microfone ou a saída de som escolhida não está mais ligada neste computador.",
            "Confira os cabos"),
    -9999: ("O Windows não deixou usar o microfone ou a saída de som.",
            "Confira os cabos e, no Windows, Privacidade e segurança > Microfone"),
}
SOUND_OTHER = ("O som não abriu.", "Confira o microfone e a saída de som")


def sound(e: Exception, then: str = "") -> str:
    """Microfone ou saida de som que nao abriu. then: onde tocar depois de conferir."""
    code = next((a for a in e.args[1:2] if isinstance(a, int)), None)
    if code is None:
        found = re.search(r"PaErrorCode (-\d+)", str(e))
        code = int(found.group(1)) if found else None
    if code is None and isinstance(e, RuntimeError) and str(e):      # frase do proprio app
        text = str(e)[0].upper() + str(e)[1:].rstrip(".") + "."
    else:
        what, do = SOUND.get(code, SOUND_OTHER)
        text = f"{what} {do}."
    if then and "toque em" not in text:
        text += f" Depois, {then}."
    return text + (f" (código {code})" if code else "")


def song(e: Exception) -> str:
    """Musica que nao abriu."""
    if isinstance(e, OfflineError):
        return ("O servidor não respondeu, e esta música ainda não está guardada neste computador. "
                "Confira a internet ou escolha outra música.")
    if isinstance(e, ServerError):
        return "O servidor não conseguiu entregar esta música. Escolha outra."
    return ("Os arquivos desta música estão incompletos ou com defeito. Escolha outra; "
            f"para cantar esta, prepare de novo. ({type(e).__name__})")


def search(errors: list[str]) -> list[str]:
    """Busca na internet que nao respondeu, sem repetir a mesma frase por fonte."""
    out = ["A busca de hoje acabou, ela tem um limite por dia. Escolha uma música da lista." if "quota" in e.lower()
           else "Falta o endereço da busca, em Configurações > Músicas." if "sem endereco" in e
           else "A busca está fora do ar agora. Tente daqui a pouco ou escolha uma música da lista." for e in errors]
    return list(dict.fromkeys(out))


def download(text: str) -> str:
    """Musica que nao baixou. Recebe texto porque o erro tambem chega pronto do servidor."""
    t = text.lower()
    if "expirou" in t or "autoriza" in t:              # frases do proprio app
        return text
    if any(k in t for k in ("indisponivel em", "fora do alcance", "conexão", "timed out", "http 5")):
        return "o serviço que baixa as músicas não respondeu; tente daqui a pouco"
    return "não consegui baixar esta versão; tente outra"
