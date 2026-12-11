"""PIN das acoes que nao devem ficar ao alcance de qualquer convidado
(remover musica da biblioteca).

O PIN nunca fica em texto: so o resumo PBKDF2. O padrao foi definido pelo
usuario em 10/12/2026 e fica em pin-padrao.json (fora do git); troca-se em Configuracoes > Musicas, e o novo resumo
vai para settings.json com sal proprio.

Nao e seguranca forte (4 digitos se descobrem por forca bruta a partir do
resumo); e uma trava contra toque acidental ou convidado curioso. Por isso
tambem limita tentativas: 5 erros seguidos bloqueiam por 60 s.
"""

from __future__ import annotations

import hashlib
import json
import hmac
import secrets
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
        self._fails = 0
        self._locked_until = 0.0

    def _rec(self) -> dict:
        r = self.store.last("pin", None)
        return r if isinstance(r, dict) and r.get("hash") and r.get("salt") else _default()

    def has_pin(self) -> bool:
        return self._rec() is not None

    def locked_for(self) -> float:
        return max(0.0, self._locked_until - time.time())

    def check(self, pin: str) -> tuple[bool, str]:
        if self.locked_for() > 0:
            return False, f"Muitas tentativas. Espere {int(self.locked_for()) + 1} s"
        r = self._rec()
        if r is None:
            return False, "Nenhum PIN definido. Crie um em Configurações > Músicas"
        if hmac.compare_digest(_digest(pin.strip(), r["salt"]), r["hash"]):
            self._fails = 0
            return True, ""
        self._fails += 1
        if self._fails >= MAX_TRIES:
            self._fails = 0
            self._locked_until = time.time() + LOCK_S
            return False, f"PIN errado. Bloqueado por {int(LOCK_S)} s"
        return False, "PIN errado"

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
