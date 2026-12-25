"""PIN das acoes que nao devem ficar ao alcance de qualquer convidado
(remover musica da biblioteca).

O PIN nunca fica em texto: so o resumo PBKDF2. O padrao foi definido pelo
usuario em 10/12/2026 e fica em pin-padrao.json (fora do git); troca-se em Configuracoes > Musicas, e o novo resumo
vai para settings.json com sal proprio.

Nao e seguranca forte (4 digitos se descobrem por forca bruta a partir do
resumo); e uma trava contra toque acidental ou convidado curioso. Por isso
tambem limita tentativas: 5 erros seguidos bloqueiam por 60 s aquele celular (ou
a TV), e so ele. Ate 23/12/2026 a conta era uma so: um celular errando trancava o
PIN para a festa inteira.
"""

from __future__ import annotations

import hashlib
import json
import hmac
import secrets
import threading
import time
from pathlib import Path

ITER = 200_000
# PIN padrao desta instalacao: so o resumo, em pin-padrao.json ao lado do
# cliente. Fica fora do git (4 digitos se descobrem pelo resumo) e vai no zip
# do notebook. Sem o arquivo e sem PIN em settings.json, o app pede para
# criar um PIN antes de remover musicas.
DEFAULT_FILE = Path(__file__).resolve().parent.parent / "pin-padrao.json"


def _default() -> dict | None:
    try:
        r = json.loads(DEFAULT_FILE.read_text(encoding="utf-8"))
        return r if r.get("salt") and r.get("hash") else None
    except (OSError, ValueError, AttributeError):
        return None

MAX_TRIES = 5
LOCK_S = 60.0


def _digest(pin: str, salt: str) -> str:
    return hashlib.pbkdf2_hmac("sha256", pin.encode(), salt.encode(), ITER).hex()


class PinGuard:
    def __init__(self, store) -> None:
        self.store = store
        self._guard = threading.Lock()             # cada celular confere numa thread
        self._fails: dict[str, int] = {}           # de onde veio -> erros seguidos
        self._locked: dict[str, float] = {}        # e ate quando nao pode tentar

    def _rec(self) -> dict:
        r = self.store.last("pin", None)
        return r if isinstance(r, dict) and r.get("hash") and r.get("salt") else _default()

    def has_pin(self) -> bool:
        return self._rec() is not None

    def locked_for(self, who: str = "") -> float:
        return max(0.0, self._locked.get(who, 0.0) - time.time())

    def check(self, pin: str, who: str = "") -> tuple[bool, str]:
        """who: de onde veio a tentativa ("" = a TV; nos celulares, o endereco).
        Campo vazio nao e tentativa: tocar em Liberar sem digitar contava como erro."""
        if not pin.strip():
            return False, "Digite o PIN"
        with self._guard:
            wait = self.locked_for(who)
            if wait > 0:
                return False, f"Muitas tentativas. Espere {int(wait) + 1} s"
            r = self._rec()
            if r is None:
                return False, "Nenhum PIN definido. Crie um em Configurações > Músicas"
            # conta antes de conferir: tentativas juntas nao passam do limite
            n = self._fails[who] = self._fails.get(who, 0) + 1
            if n >= MAX_TRIES:
                self._fails[who], self._locked[who] = 0, time.time() + LOCK_S
        if hmac.compare_digest(_digest(pin.strip(), r["salt"]), r["hash"]):
            with self._guard:
                self._fails.pop(who, None)
                self._locked.pop(who, None)
            return True, ""
        return False, f"PIN errado. Bloqueado por {int(LOCK_S)} s" if n >= MAX_TRIES else "PIN errado"

    def change(self, old: str, new: str) -> tuple[bool, str]:
        if self.has_pin():                 # sem PIN ainda: cria sem pedir o antigo
            ok, msg = self.check(old)
            if not ok:
                return False, msg
        new = new.strip()
        if not (4 <= len(new) <= 8 and new.isdigit()):
            return False, "O PIN novo precisa ter de 4 a 8 números"
        salt = secrets.token_hex(8)
        self.store.set_last(pin={"salt": salt, "hash": _digest(new, salt)})
        return True, "PIN trocado"
