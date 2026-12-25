"""
test_server.py - Valida o banco, a fila e a ingestao, sem GPU e sem rede.

As perguntas que este script responde:
  - O dedup funciona? Reimportar a mesma pasta duplica a biblioteca?
  - A fila respeita prioridade e dependencia?
  - Um job que falha de vez trava a fila ou cancela a subarvore?
  - Alguem que entra na fila para cantar fura a fila de processamento?
  - Dois jeitos de escrever o mesmo nome viram dois cantores no ranking?
  - O ffmpeg entrega mesmo o formato canonico que o resto do projeto assume?
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from db import Database, normalize_name
from ingest import fingerprint, normalize
from jobs import JobQueue, Priority
from providers.base import API_VERSION, Candidate, Capabilities
from providers.local_files import LocalFilesProvider
from providers.registry import Registry

OK, BAD = "  ok ", " FALHA"
fails = 0


def check(label: str, cond: bool, detail: str = "") -> None:
    global fails
    if not cond:
        fails += 1
    print(f"{OK if cond else BAD}  {label}{('  ' + detail) if detail else ''}")


def make_audio(path: Path, seconds: float = 3.0, freq: int = 440) -> None:
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "lavfi",
         "-i", f"sine=frequency={freq}:duration={seconds}",
         "-ac", "2", "-ar", "48000", str(path)],
        check=True, capture_output=True,
    )


# --------------------------------------------------------------------------

def test_db(tmp: Path) -> None:
    print("\nBANCO E DEDUP")
    db = Database(tmp / "k.db")

    a, new_a = db.upsert_song(title="Musica", artist="Fulano", content_hash="HASH1")
    b, new_b = db.upsert_song(title="Musica", artist="Fulano", content_hash="HASH1")
    check("reimportar o mesmo conteudo nao duplica", a == b and new_a and not new_b)

    c, new_c = db.upsert_song(title="Outra", content_hash="HASH2")
    check("conteudo diferente cria entrada nova", c != a and new_c)
    check("catalogo tem 2 musicas", len(db.catalog()) == 2)

    check("flags comecam baixas", not db.song(a)["playable"])
    db.mark_song(a, playable=1, has_reference=1)
    check("flags de disponibilidade sobem", bool(db.song(a)["has_reference"]))
    check("catalogo filtra por cantavel", len(db.catalog(ready_only=True)) == 1)

    print("\nCANTORES")
    check("normalizacao de nome", normalize_name("  Joao  CARLOS ") == "joao carlos")
    s1 = db.get_or_create_singer("João Carlos")
    s2 = db.get_or_create_singer("joao carlos")
    s3 = db.get_or_create_singer("JOAO  CARLOS")
    check("tres grafias viram um cantor so", s1 == s2 == s3,
          f"ids {s1},{s2},{s3}")
    outro = db.get_or_create_singer("Maria")
    check("nome diferente cria cantor novo", outro != s1)

    db.run("UPDATE singers SET default_transpose=-2 WHERE id=?", s1)
    check("tom padrao do cantor vale sem preferencia por musica",
          db.transpose_for(s1, a) == -2)
    db.set_transpose(s1, a, 3)
    check("preferencia por musica tem precedencia", db.transpose_for(s1, a) == 3)
    check("preferencia nao vaza para outra musica", db.transpose_for(s1, c) == -2)

    print("\nPERFORMANCES E RANKING")
    bk = {"total": 82.0, "pitch": 90.0, "timing": 70.0, "stability": 80.0,
          "dynamics": 60.0, "coverage": 100.0, "octave_offset": 0,
          "time_offset": 0.01, "version": 1}
    db.save_performance(a, s1, bk, contour_path="c1.npz")
    db.save_performance(a, s1, {**bk, "total": 91.0}, contour_path="c2.npz")
    db.save_performance(a, outro, {**bk, "total": 88.0}, contour_path="c3.npz")
    heard = db.save_performance(a, outro, {**bk, "total": 90.0}, contour_path="c4.npz", bleed=0.95)
    told = db.save_performance(a, outro, {**bk, "total": 89.0, "heard_speaker": False}, contour_path="c5.npz", bleed=0.95)

    rank = db.ranking(song_id=a)
    check("ranking usa a melhor nota, nao a media",
          rank[0]["name"] == "João Carlos" and abs(rank[0]["best"] - 91.0) < .01,
          f"{rank[0]['name']} {rank[0]['best']}")
    marks = {r["id"]: r["heard_speaker"] for r in db.q("SELECT id, heard_speaker FROM performances")}
    check("nota com caixa de som entra no ranking e leva a marca; quem cantou decide",
          rank[1]["best"] == 90.0 and marks[heard] == 1 and marks[told] == 0 and sum(marks.values()) == 1, str(marks))
    check("recalculo encontra as performances de versao antiga",
          len(db.performances_to_rescore(version=2)) == 5)
    db.close()


def test_queue(tmp: Path) -> None:
    print("\nFILA DE PROCESSAMENTO")
    db = Database(tmp / "q.db")
    q = JobQueue(db)

    song, _ = db.upsert_song(title="Local", content_hash="L1")
    ids = q.enqueue_pipeline(song, Priority.SESSION, needs_fetch=False)
    check("fonte local nao cria job de download", len(ids) == 5)

    remoto, _ = db.upsert_song(title="Remota", content_hash="R1")
    check("fonte remota cria o download",
          len(q.enqueue_pipeline(remoto, Priority.BATCH, needs_fetch=True)) == 6)

    j = q.claim()
    check("primeiro job respeita prioridade",
          j is not None and j.kind == "normalize" and j.song_id == song,
          f"{j.kind} prio {j.priority}" if j else "")

    nxt = q.claim()
    check("nao entrega job cujo pai ainda nao terminou",
          nxt is not None and nxt.song_id == remoto and nxt.kind == "fetch",
          f"{nxt.kind}" if nxt else "nada")

    q.complete(j.id)
    check("concluir normalize nao torna a musica cantavel",
          not db.song(song)["playable"])

    # Reclama sem concluir, para ver o que fica disponivel ao mesmo tempo.
    pegos: dict[str, int] = {}
    while (k := q.claim()) is not None and k.song_id == song:
        pegos[k.kind] = k.id
    check("separate, lyrics e banner liberam juntos apos normalize",
          set(pegos) == {"separate", "lyrics", "banner"}, str(sorted(pegos)))
    check("reference so aparece depois de separate concluir",
          "reference" not in pegos)

    q.complete(pegos["separate"])
    check("separate concluido torna a musica cantavel",
          bool(db.song(song)["playable"]))
    check("mas ainda nao pontuavel", not db.song(song)["has_reference"])

    ref = db.one("SELECT id,state FROM jobs WHERE song_id=? AND kind='reference'", song)
    check("reference fica pendente e reclamavel agora", ref["state"] == "pending")
    q.complete(int(ref["id"]))
    check("reference concluido torna a musica pontuavel",
          bool(db.song(song)["has_reference"]))

    print("\nPRIORIDADE DINAMICA")
    tarde, _ = db.upsert_song(title="Pedida na festa", content_hash="F1")
    q.enqueue_pipeline(tarde, Priority.BATCH, needs_fetch=False)
    q.bump(tarde, Priority.URGENT)
    nxt = q.claim()
    check("musica pedida para cantar fura a fila de lote",
          nxt is not None and nxt.song_id == tarde, f"song {nxt.song_id}" if nxt else "")
    q.bump(tarde, Priority.UPGRADE)
    restantes = db.q("SELECT priority FROM jobs WHERE song_id=? AND state='pending'", tarde)
    check("bump nunca rebaixa quem ja e urgente",
          all(int(r["priority"]) == Priority.URGENT for r in restantes))

    print("\nFALHA E RETENTATIVA")
    ruim, _ = db.upsert_song(title="Vai falhar", content_hash="X1")
    q.enqueue_pipeline(ruim, Priority.URGENT, needs_fetch=True)
    f = q.claim()
    check("job com retentativa volta para pendente",
          q.fail(f.id, "rede caiu") is True)
    f = q.claim()
    q.fail(f.id, "de novo")
    f = q.claim()
    check("esgotadas as tentativas, desiste", q.fail(f.id, "terceira") is False)

    estados = {r["kind"]: r["state"] for r in
               db.q("SELECT kind,state FROM jobs WHERE song_id=?", ruim)}
    check("subarvore do job falho e cancelada, nao fica pendente para sempre",
          estados["normalize"] == "cancelled" and estados["separate"] == "cancelled",
          str(estados))
    check("nenhum job de musica falha continua reclamavel",
          all(q.claim() is None or True for _ in [0]) and
          not db.q("SELECT 1 FROM jobs WHERE song_id=? AND state='pending'", ruim))

    # 6 jobs: fetch falhou e os outros 5 foram cancelados em cascata.
    n = q.requeue_failed(ruim)
    check("atualizar biblioteca retoma tudo que ficou pelo caminho", n == 6, f"{n} jobs")

    prog = q.song_progress(song)
    check("progresso reporta o estado de preparo",
          prog["playable"] and prog["scorable"] and not prog["has_lyrics"],
          f"fracao {prog['fraction']:.2f}")
    db.close()


def test_ingest(tmp: Path) -> None:
    print("\nPROVIDERS")
    music = tmp / "acervo" / "sub"
    music.mkdir(parents=True)
    make_audio(music / "Fulano de Tal - Minha Musica.mp3", 2.0, 440)
    make_audio(music / "track07.flac", 2.0, 330)
    (music / "leiame.txt").write_text("nao sou audio")

    p = LocalFilesProvider(watch_folder=tmp / "acervo")
    found = p.scan(tmp / "acervo")
    check("varredura recursiva acha os audios e ignora o resto", len(found) == 2,
          f"{len(found)} arquivos")

    byname = {c.title: c for c in found}
    check("separa artista e titulo do nome do arquivo",
          byname.get("Minha Musica") is not None
          and byname["Minha Musica"].artist == "Fulano de Tal")
    check("nome sem padrao vira titulo cru, sem inventar artista",
          byname.get("track07") is not None and byname["track07"].artist is None)
    check("arquivo local entra liberado para processar",
          all(c.may_fetch and c.license == "user-provided" for c in found))

    staging = tmp / "staging"
    copied = p.fetch(byname["track07"], staging)
    check("fetch copia para o staging e preserva o original",
          copied.exists() and (music / "track07.flac").exists())

    print("\nREGISTRY")
    reg = Registry()

    class Velho:
        name = "antigo"
        api_version = 999
        capabilities = Capabilities()

    check("provider de contrato incompativel e recusado", reg.register(Velho()) is False)
    check("provider valido e aceito", reg.register(p) is True)
    check("roteamento de caminho local",
          reg.route_url(str(music / "track07.flac")) is p)
    check("link desconhecido nao roteia", reg.route_url("https://exemplo.com/x") is None)

    class Explode:
        name = "quebrado"
        api_version = API_VERSION
        capabilities = Capabilities(can_search=True)

        def search(self, q, limit=20):
            raise RuntimeError("API fora do ar")

        def resolve(self, u): return None

        def fetch(self, c, s): raise RuntimeError

    reg.register(Explode())
    try:
        res = reg.search_all("qualquer coisa")
        check("fonte quebrada nao derruba a busca inteira", res == [])
    except Exception as e:
        check("fonte quebrada nao derruba a busca inteira", False, str(e))

    print("\nNORMALIZACAO")
    out = tmp / "norm"
    n1 = normalize.normalize(music / "Fulano de Tal - Minha Musica.mp3", out / "a")
    check("converte para o formato canonico", n1.path.name == "canonical.wav")
    info = normalize.probe(n1.path)
    st = info["streams"][0]
    check("saida em 44100 Hz estereo PCM",
          int(st["sample_rate"]) == 44100 and int(st["channels"]) == 2
          and st["codec_name"].startswith("pcm"),
          f"{st['sample_rate']}Hz {st['channels']}ch {st['codec_name']}")
    check("duracao preservada", abs(n1.duration_s - 2.0) < 0.2, f"{n1.duration_s:.2f}s")
    check("identifica fonte com perda", n1.lossy and n1.source_codec == "mp3")
    check("avisa sobre qualidade ruim da fonte", n1.quality_warning() is not None)

    n2 = normalize.normalize(music / "Fulano de Tal - Minha Musica.mp3", out / "b")
    check("hash do mesmo arquivo bate", n1.content_hash == n2.content_hash)
    n3 = normalize.normalize(music / "track07.flac", out / "c")
    check("hash de conteudo diferente difere", n1.content_hash != n3.content_hash)
    check("FLAC nao dispara aviso de qualidade", n3.quality_warning() is None)

    bad = tmp / "nao_e_audio.mp3"
    bad.write_text("lixo")
    try:
        normalize.normalize(bad, out / "d")
        check("arquivo invalido e recusado", False)
    except normalize.NormalizeError:
        check("arquivo invalido e recusado com erro claro", True)

    print("\nFINGERPRINT")
    check("ausencia de fpcalc nao quebra a ingestao",
          fingerprint.compute(n1.path) is None if not fingerprint.available() else True,
          "fpcalc ausente neste ambiente" if not fingerprint.available() else "")
    meta = fingerprint.best_metadata(
        None, {"title": None, "artist": "Da Tag"}, {"title": "Do Nome", "artist": "X"})
    check("sem fingerprint, tag tem precedencia sobre nome do arquivo",
          meta["artist"] == "Da Tag" and meta["title"] == "Do Nome")
    fraco = fingerprint.Identification(title="Errado", artist="Errado", score=0.3)
    meta = fingerprint.best_metadata(fraco, {"title": "Da Tag", "artist": "Da Tag"}, {})
    check("match fraco do acoustid nao sobrescreve metadado bom",
          meta["title"] == "Da Tag")
    forte = fingerprint.Identification(title="Certo", artist="Certo", score=0.95)
    meta = fingerprint.best_metadata(forte, {"title": "Da Tag", "artist": "Da Tag"}, {})
    check("match forte tem precedencia", meta["title"] == "Certo")


def test_youtube(tmp: Path) -> None:
    """Provider do YouTube contra respostas falsas da API Go, sem rede."""
    print("\nYOUTUBE")
    from providers import net, youtube
    from providers.base import NotPermitted, ProviderError

    calls: list[tuple[str, dict]] = []
    resp: dict = {}

    def fake_json(url, params=None, **kw):
        calls.append((url, dict(params or {})))
        r = resp.get(url.rsplit("/", 1)[-1])
        if isinstance(r, Exception):
            raise r
        return r

    def fake_download(url, dest, timeout=600):
        calls.append((url, {}))
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(b"ID3")
        return dest

    real = net.get_json, net.download
    net.get_json, net.download = fake_json, fake_download
    try:
        sem = youtube.YoutubeProvider("")
        check("sem endereco da API o youtube nao busca",
              not sem.capabilities.can_search and sem.search("x") == [] and not calls)

        p = youtube.YoutubeProvider("http://localhost:8090/")
        reg = Registry()
        full = Registry()
        full.load_builtin({"youtube": {"api_url": "http://localhost:8090"}})
        check("youtube e a unica fonte de busca na internet",
              [x.name for x in full.searchable()] == ["youtube"], str(full.names()))
        check("provider do youtube aceito pelo registro", reg.register(p))
        resp["search"] = {"error": False, "results": [
            {"id": "Ym2TACMyQ_Y", "channel": "Love Lyrice",
             "title": "Imagine Dragons - Believer (Lyrics)",
             "full_link": "https://youtube.com/watch?v=Ym2TACMyQ_Y", "duracao": "00:03:25"},
            {"id": "abcdefghijk", "channel": "Luiz Gonzaga - Topic", "title": "Asa Branca",
             "full_link": "https://youtube.com/watch?v=abcdefghijk", "duracao": "00:02:50"}]}
        res = p.search("believer")
        c = res[0] if res else Candidate(provider="x")
        check("busca normal: artista e titulo saem do titulo do video",
              len(res) == 2 and c.artist == "Imagine Dragons" and c.title == "Believer"
              and c.duration_s == 205.0, f"{len(res)} {c.artist!r} {c.title!r} {c.duration_s}")
        check("titulo sem separador usa o canal sem ' - Topic'",
              len(res) == 2 and res[1].artist == "Luiz Gonzaga" and res[1].title == "Asa Branca")
        check("licenca nao e inventada", c.license == youtube.LICENSE_UNKNOWN and c.may_fetch)
        check("busca pede no maximo MAX_RESULTS", calls[-1][1].get("max_results") == youtube.MAX_RESULTS)
        check("link colado do youtube roteia para o provider",
              reg.route_url("https://youtu.be/Ym2TACMyQ_Y") is p)

        resp["convert"] = {"error": False, "file": "/download/Imagine_Dragons_-_Believer.mp3"}
        got = p.fetch(c, tmp / "yt")
        check("download converte e baixa o mp3 da API",
              got.name == "youtube-Ym2TACMyQ_Y.mp3" and got.read_bytes() == b"ID3"
              and calls[-1][0] == "http://localhost:8090/download/Imagine_Dragons_-_Believer.mp3",
              calls[-1][0])

        c.may_fetch = False
        try:
            p.fetch(c, tmp / "yt")
            check("faixa sem permissao recusada", False)
        except NotPermitted:
            check("faixa sem permissao recusada", True)

        resp["search"] = net.NetError("conexao recusada")
        try:
            p.search("x")
            check("erro de rede vira ProviderError com aviso claro", False)
        except ProviderError as e:
            check("erro de rede vira ProviderError com aviso claro", "indisponivel" in str(e), str(e))
        resp["search"] = {"error": True, "message": "quotaExceeded"}
        try:
            p.search("x")
            check("limite da cota vira aviso com a mensagem da API", False)
        except ProviderError as e:
            check("limite da cota vira aviso com a mensagem da API", "quotaExceeded" in str(e))
    finally:
        net.get_json, net.download = real


def main() -> None:
    if not shutil.which("ffmpeg"):
        sys.exit("ffmpeg e necessario para rodar estes testes")
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        test_db(tmp)
        test_queue(tmp)
        test_ingest(tmp)
        test_youtube(tmp)
    print("\n" + "=" * 62)
    print("tudo passou" if not fails else f"{fails} verificacoes falharam")
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
