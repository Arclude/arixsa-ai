"""Claude Code beyni, araç köprüsü ve yedeğe geçiş (K-046).

Gerçek `claude` çağrılmaz: aynı stream-json protokolünü konuşan küçük bir betik
gerçek alt süreç olarak başlatılır ve araçlara gerçek köprüden bağlanır.
"""

from __future__ import annotations

import asyncio
import json
import sys

import pytest

from jarvis.brain import beyin_olustur, claude_code
from jarvis.brain.agent import BrainError
from jarvis.brain.claude_code import ClaudeCodeBrain, alt_surec_ortami
from jarvis.brain.yedekli import DerinDusun, YedekliBrain
from jarvis.config import BrainCfg, Config, Secrets

SAHTE = r'''
import json, subprocess, sys, time
a = sys.argv
srv = json.loads(a[a.index("--mcp-config") + 1])["mcpServers"]["arixsa"]
k = subprocess.Popen([srv["command"], *srv["args"]], stdin=subprocess.PIPE,
                     stdout=subprocess.PIPE, text=True)
def rpc(m, **p):
    k.stdin.write(json.dumps({"jsonrpc": "2.0", "id": 1, "method": m, "params": p}) + "\n")
    k.stdin.flush()
    return json.loads(k.stdout.readline())["result"]
def yaz(**o): print(json.dumps(o), flush=True)
def olay(**e): yaz(type="stream_event", event=e)
def metin(t):
    olay(type="message_start")
    olay(type="content_block_delta", delta={"type": "text_delta", "text": t})
    olay(type="message_stop")
rpc("initialize", protocolVersion="2025-06-18")
araclar = [t["name"] for t in rpc("tools/list")["tools"]]
n = 0
for satir in sys.stdin:
    n += 1
    m = json.loads(satir)["message"]["content"]
    komut = m.rsplit("\n", 1)[-1]
    yaz(type="system", subtype="init",
        tools=[] if komut == "aracsiz" else ["mcp__arixsa__" + x for x in araclar])
    if komut.startswith("arac"):
        metin("Bakıyorum.")
        r = rpc("tools/call", name="ac", arguments={"ad": "x"})
        if komut == "arac-cok": sys.exit(1)
        metin(r["content"][0]["text"])
    elif komut == "cok": sys.exit(1)
    elif komut == "sus": time.sleep(60)
    elif komut == "limit":
        yaz(type="rate_limit_event",
            rate_limit_info={"status": "rejected", "resetsAt": time.time() + 900})
        yaz(type="result", subtype="success", is_error=True, result="limit doldu")
        continue
    elif komut == "uzun":
        metin("Birinci cümle burada. İkinci")
        time.sleep(60)
    else:
        metin(f"{n}|{m}")
    yaz(type="result", subtype="success", is_error=False)
'''


class Arac:
    name = "ac"
    description = "açar"
    input_schema = {"type": "object", "properties": {}}

    def __init__(self) -> None:
        self.cagrilar: list[dict] = []

    async def call(self, girdi: dict) -> str:
        self.cagrilar.append(girdi)
        return "Açıldı."


class Yedek:
    model = "yedek-model"

    def __init__(self) -> None:
        self.gecmis: list[dict] = []
        self.komutlar: list[str] = []

    def gecmisi_yukle(self, g: list[dict]) -> None:
        self.gecmis = g

    async def respond(self, metin: str, on_sentence=None) -> str:
        self.komutlar.append(metin)
        return "yedek cevap"

    async def onden_baglan(self) -> None: ...
    async def aclose(self) -> None: ...


@pytest.fixture
async def kur(tmp_path):
    betik = tmp_path / "sahte.py"
    betik.write_text(SAHTE)
    acik = []

    def _kur(araclar=()):
        cfg = Config(brain=BrainCfg(provider="claude_code"))
        b = ClaudeCodeBrain(cfg, list(araclar), komut=[sys.executable, str(betik)])
        acik.append(b)
        return b

    yield _kur
    for b in acik:
        await b.aclose()


async def test_surec_turlar_arasinda_acik_kalir(kur):
    b = kur()
    assert await b.respond("bir") == "1|bir"
    assert await b.respond("iki") == "2|iki"  # aynı süreç, geçmiş tekrar gitmez


async def test_arac_ana_surecte_calisir_ve_ilk_cumle_beklemez(kur):
    arac, duyulan = Arac(), []

    async def duy(c):
        duyulan.append((c, len(arac.cagrilar)))

    assert await kur([arac]).respond("arac", duy) == "Bakıyorum. Açıldı."
    assert arac.cagrilar == [{"ad": "x"}]
    assert duyulan[0] == ("Bakıyorum.", 0)


async def test_aracsiz_acilan_surec_hata_sayilir(kur):
    with pytest.raises(BrainError, match="araçlara bağlanamadı"):
        await kur([Arac()]).respond("aracsiz")


async def test_soz_kesilince_surec_yenilenir_ve_sohbet_korunur(kur):
    b, duyuldu = kur(), asyncio.Event()

    async def duy(_):
        duyuldu.set()

    tur = asyncio.create_task(b.respond("uzun", duy))
    await asyncio.wait_for(duyuldu.wait(), 10)
    tur.cancel()
    with pytest.raises(asyncio.CancelledError):
        await tur
    cevap = await b.respond("devam")
    assert cevap.startswith("1|<onceki_konusma>")
    assert "Birinci cümle burada." in cevap


async def test_sessiz_kalan_claude_beklenmez(kur, monkeypatch):
    monkeypatch.setattr(claude_code, "_ACILIS_S", 1.0)
    with pytest.raises(BrainError, match="zamanında"):
        await kur().respond("sus")


async def test_surec_belirli_turda_yenilenir(kur, monkeypatch):
    monkeypatch.setattr(claude_code, "_AZAMI_TUR", 2)
    b = kur()
    await b.respond("bir")
    await b.respond("iki")
    assert (await b.respond("üç")).startswith("1|<onceki_konusma>")


@pytest.mark.parametrize("komut", ["cok", "limit"])
async def test_yedege_gecilir_ve_sohbet_ortaktir(kur, komut):
    ana, yedek = kur(), Yedek()
    b = YedekliBrain(ana, yedek)
    await b.respond("bir")
    assert b.son_model == ana.model
    assert await b.respond(komut) == "yedek cevap"
    assert b.son_model == "yedek-model"
    assert yedek.gecmis[0]["content"] == "bir"
    # Bekleme süresince Claude denenmez; süre dolunca yedeğin turunu da bilir.
    await b.respond("ara")
    assert yedek.komutlar == [komut, "ara"]
    b._ana_kapali = 0.0
    assert "yedek cevap" in await b.respond("döndüm")


async def test_arac_calistiysa_yedek_isi_tekrarlamaz(kur):
    arac, yedek = Arac(), Yedek()
    with pytest.raises(BrainError):
        await YedekliBrain(kur([arac]), yedek).respond("arac-cok")
    assert len(arac.cagrilar) == 1 and yedek.komutlar == []


async def test_derin_is_arka_planda_biter_ve_duyurulur(kur):
    duyurular = []

    async def duyur(gorev, sonuc):
        duyurular.append((gorev, sonuc))

    d = DerinDusun(kur, duyur)
    assert "Devredildi" in await d.call({"gorev": "plan"})
    assert "sürüyor" in await d.call({"gorev": "ikinci"})
    await d.bekle()
    assert duyurular == [("plan", "1|plan")]


async def test_derin_is_hatasi_da_duyurulur(kur):
    sonuclar = []

    async def duyur(_, sonuc):
        sonuclar.append(sonuc)

    d = DerinDusun(kur, duyur)
    await d.call({"gorev": "cok"})
    await d.bekle()
    assert "tamamlanamadı" in sonuclar[0]


def test_gizli_anahtarlar_alt_surece_gecmez(monkeypatch):
    for ad in ("ANTHROPIC_API_KEY", "GEMINI_API_KEY", "CLAUDECODE", "ANTHROPIC_BASE_URL"):
        monkeypatch.setenv(ad, "gizli")
    assert "gizli" not in json.dumps(alt_surec_ortami())


async def test_kurulum_claude_ve_yedegi_secer(monkeypatch):
    monkeypatch.setattr(claude_code, "claude_yolu", lambda: "/bin/true")
    cfg = Config(
        brain=BrainCfg(provider="claude_code", model="gem", base_url="https://x.test/v1"),
        secrets=Secrets(openai_api_key="k"),
    )
    b = beyin_olustur(cfg, [Arac()])
    assert isinstance(b, YedekliBrain)
    assert b._ana.model == "claude-haiku-5-5" and b._yedek.model == "gem"
    assert "derin_dusun" in b._ana._sunucu._araclar
    assert "derin_dusun" not in b._yedek._araclar
    await b.aclose()


@pytest.mark.parametrize("provider", ["openai", "claude_code"])
def test_claude_terminalinin_adresi_gemini_adresini_ezmez(monkeypatch, provider):
    from jarvis import config

    toml = {"brain": {"provider": provider, "base_url": "https://gemini.test/v1"}}
    monkeypatch.setattr(config, "_load_toml", lambda yol: toml if "jarvis" in yol.name else {})
    monkeypatch.setattr(config, "_load_secrets", Secrets)
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "https://api.anthropic.com")
    assert config.load_config.__wrapped__().brain.base_url == "https://gemini.test/v1"
