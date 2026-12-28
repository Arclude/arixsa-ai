"""'Hey Arixsa' uyandırma modelini eğitir (docs/kararlar.md K-036).

openWakeWord'ün donmuş ses gömmesi üstüne küçük bir sınıflandırıcı eğitir.
Aşamalar `veri/` dizini üzerinden haberleşir:

    ses   <veri> <parça> <toplam>   Piper ile konuşma sentezler   (projenin .venv'i)
    oznitelik <veri> <parça> <toplam>  bozar + gömmeye çevirir     (projenin .venv'i)
    egit  <veri> <çıktı.onnx> [tür] [adım] [çekirdek]             (torch'lu ayrı ortam)
    birlestir <çıktı.onnx> <model.onnx>...  modellerin ortalamasını tek dosyaya yazar

Kullanılan model: mlp, mlp_siki ve evrisim türlerinin (4000 adım) ortalaması.

`veri/` içinde beklenen indirmeler: sesler/*.onnx (çok konuşmacılı Piper sesleri),
fleurs/{dev,test}.tar.gz (gerçek Türkçe konuşma), neg/acav_*.bin ve
neg/dogrulama.npy (davidscripka/openwakeword_features).

TEST AYRIMI: TEST_SESLERI, LibriTTS'in numarası 10'a bölünen konuşmacıları ve FLEURS
test bölümünün ikinci yarısı eğitime GİRMEZ.
"""

from __future__ import annotations

import io
import sys
import tarfile
from pathlib import Path

import numpy as np

HIZ = 16000
PENCERE = 2 * HIZ  # 2 sn → tam 16 gömme çerçevesi

# "[...]" → doğrudan IPA. İngilizce yazımla sesler "eriksa" diyor. Türkçedeki tek
# vuruşlu r (ɾ) İspanyolca/İtalyanca/Lehçe/Macarca gibi dillerde var; o yüzden
# çok konuşmacılı Almanca/Fransızca yerine (tek kelimede bozuluyorlar) bunlar.
OLUMLU = {
    "tr": ["Hey Ariksa", "Hey Arixsa", "Hey, Ariksa", "Hey Arıksa"],
    "en": ["[hˈeɪ ɑːɹˈiːksɑː]", "[hˈeɪ ɑːɹˈɪksɑː]", "[hˈeɪ ɑːɹˈiːksə]", "[hˈeɪ ɑːɾˈiːksɑː]"],
    "kk": ["хей арикса", "эй арикса"],
    "sr": ["хеј арикса", "hej ariksa"],
    "es": ["ei aríksa", "jey aríksa"],
    "it": ["hei arìksa", "ehi ariksa"],
    "ro": ["hei aricsa"],
    "ca": ["hei aricsa"],
    "hu": ["hé ariksza", "hej áriksza"],
    "": ["hej ariksa", "hej, ariksa"],
}
OLUMSUZ = {
    "tr": ["Hey Jarvis", "Hey Siri", "Hey", "Hey Arif", "Hey Rıza", "arıza var", "hey arkadaş",
           "Meksika", "arka kasa", "hey Ayşe", "marka", "Alaska", "hey Alexa", "arı kaçtı",
           "eksi", "hayır eksik", "bir saniye", "hey artık", "ay ne arıyorsa", "ne kadarsa",
           "Afrika", "Hey Afrika", "her ayrıksa", "karışıksa", "açıksa", "yazıksa", "hey baksana"],
    "en": ["hey jarvis", "hey siri", "hey", "hey alexa", "hey erica", "hey marissa", "alaska",
           "hey africa", "a risk", "hey rixon", "hey eric", "mexico", "area", "hey arizona",
           "a reed sir", "hey a week", "hey america", "hey there", "a brick saw"],
    "kk": ["хей", "африка", "хей алекса", "мексика", "хей жарвис", "хей арман"],
    "": ["hej", "hej jarvis", "hej alexa", "afrika", "meksika", "hej marika", "alaska", "arika",
         "hej erik", "hej amerika", "hej arian", "taksi", "hej maksa", "hej patrik", "ari kasa"],
}
# Eğitime hiç girmeyen sesler.
TEST_SESLERI = ("en_GB-vctk", "cs_CZ-kasandra", "hu_HU-imre", "it_IT-paola", "pl_PL-gosia")


def _adetler(ses: str, konusmaci: int) -> tuple[int, int]:
    """Konuşmacı başına (olumlu, olumsuz) klip sayısı."""
    if "libritts" in ses:
        return 4, 4
    if "vctk" in ses:
        return 5, 5
    if ses.startswith("tr_"):
        return 1500, 1500
    return (60, 60) if konusmaci > 2 else (160, 130)


def testte_mi(ses: str, konusmaci: int) -> bool:
    return ses.startswith(TEST_SESLERI) or ("libritts" in ses and konusmaci % 10 == 0)


def _kirp(x: np.ndarray) -> np.ndarray:
    esik = np.abs(x).max() * 0.02
    dolu = np.flatnonzero(np.abs(x) > esik)
    return x[max(0, dolu[0] - 160) : dolu[-1] + 160] if len(dolu) else x


def ses_uret(veri: Path, parca: int, toplam: int, sinir: int | None = None) -> None:
    import onnxruntime as ort
    from piper import PiperVoice, SynthesisConfig
    from scipy.signal import resample_poly

    rng = np.random.default_rng(1000 + parca)
    klipler, etiket, test, kimlik = [], [], [], []
    for yol in sorted((veri / "sesler").glob("*.onnx")):
        ses, dil = yol.stem, yol.stem[:2]
        ol, olsuz = (a.get(dil, a[""]) for a in (OLUMLU, OLUMSUZ))
        v = PiperVoice.load(yol)
        ayar = ort.SessionOptions()
        ayar.intra_op_num_threads = 1  # paralellik süreçlerden geliyor
        v.session = ort.InferenceSession(str(yol), ayar, providers=["CPUExecutionProvider"])
        fonem = {
            m: list(m[1:-1]) if m[0] == "[" else [f for c in v.phonemize(m) for f in c]
            for m in ol + olsuz
        }
        isler = [
            (k, y)
            for k in range(v.config.num_speakers)
            for y, n in zip((1, 0), _adetler(ses, k), strict=True)
            for _ in range(n)
        ][parca::toplam]
        if sinir:
            isler = isler[:sinir]
        for k, y in isler:
            metin = str(rng.choice(ol if y else olsuz))
            ayar_s = SynthesisConfig(
                speaker_id=k,
                length_scale=float(rng.uniform(0.75, 1.35)) * (v.config.length_scale or 1),
                noise_scale=float(rng.uniform(0.4, 0.8)),
                noise_w_scale=float(rng.uniform(0.4, 0.9)),
            )
            x = np.asarray(v.phoneme_ids_to_audio(v.phonemes_to_ids(fonem[metin]), ayar_s))
            # Hız+perde kaydırma: az sesten farklı boyda gırtlaklar türetir.
            kay = 1.0 if "libritts" in ses else rng.uniform(0.82, 1.25)
            x = _kirp(resample_poly(x, 320, int(441 * kay))).astype(np.float32)
            if not 0.15 * HIZ < len(x) < 1.9 * HIZ:
                continue
            klipler.append(x / (np.abs(x).max() + 1e-6))
            etiket.append(y)
            test.append(testte_mi(ses, k))
            kimlik.append(f"{ses}/{k}/{metin}")
    np.savez(
        veri / f"ses_{parca}.npz", x=np.concatenate(klipler), boy=[len(k) for k in klipler],
        y=etiket, test=test, kimlik=kimlik,
    )
    print(parca, len(klipler), "klip")


def klipleri_oku(yol: Path):
    d = np.load(yol)
    return np.split(d["x"], np.cumsum(d["boy"])[:-1]), d["y"], d["test"], d["kimlik"]


def fleurs_oku(veri: Path, ad: str, sec) -> list[np.ndarray]:
    from scipy.io import wavfile

    cikti = []
    with tarfile.open(veri / "fleurs" / f"{ad}.tar.gz") as t:
        for i, u in enumerate(u for u in t if u.name.endswith(".wav")):
            if not sec(i):
                continue
            hiz, x = wavfile.read(io.BytesIO(t.extractfile(u).read()))
            assert hiz == HIZ
            x = x.astype(np.float32) / (32768 if x.dtype == np.int16 else 1)
            cikti.append(x / (np.abs(x).max() + 1e-6))
    return cikti


def boz(x: np.ndarray, rng: np.random.Generator, konusma: list[np.ndarray]) -> np.ndarray:
    """Klibi 2 sn'lik gerçekçi bir mikrofon penceresine yerleştirir."""
    from scipy.signal import butter, fftconvolve, lfilter

    if rng.random() < 0.5:  # oda yankısı
        n = int(rng.uniform(0.05, 0.4) * HIZ)
        rir = rng.standard_normal(n) * np.exp(-6 * np.arange(n) / n) * rng.uniform(0.02, 0.12)
        rir[0] = 1
        x = fftconvolve(x, rir)[: len(x) + n // 3]
    # Kelime pencerenin sonunda biter; ardından 0-0.3 sn boşluk ya da konuşma.
    son = PENCERE - int(rng.uniform(0, 0.3) * HIZ)
    x = x[-son:]
    y = np.zeros(PENCERE)
    y[son - len(x) : son] = x
    if konusma and rng.random() < 0.35:  # tek nefeste devam eden / öncesi olan cümle
        k = konusma[rng.integers(len(konusma))]
        if len(k) > 2 * PENCERE:
            b = rng.integers(len(k) - PENCERE)
            p = k[b : b + PENCERE] * rng.uniform(0.3, 1)
            y[son:] += p[son:]
            if rng.random() < 0.5:
                y[: son - len(x)] += p[: son - len(x)]
    guc = np.sqrt(np.mean(x**2)) + 1e-6
    if konusma and rng.random() < 0.3:  # arka planda başka biri / TV
        k = konusma[rng.integers(len(konusma))]
        if len(k) > PENCERE:
            b = rng.integers(len(k) - PENCERE + 1)
            p = k[b : b + PENCERE]
            y += p * guc / (np.sqrt(np.mean(p**2)) + 1e-6) * 10 ** (-rng.uniform(5, 20) / 20)
    g = rng.standard_normal(PENCERE)
    if rng.random() < 0.6:  # fan/oda uğultusu
        g = lfilter([1], [1, -rng.uniform(0.7, 0.98)], g)
    y += g * guc / np.sqrt(np.mean(g**2)) * 10 ** (-rng.uniform(5, 40) / 20)
    if rng.random() < 0.4:  # ucuz mikrofon bandı
        b, a = butter(2, [rng.uniform(60, 300), rng.uniform(3000, 7500)], "band", fs=HIZ)
        y = lfilter(b, a, y)
    return (y / np.abs(y).max() * 32767 * 10 ** rng.uniform(-1.6, 0)).astype(np.int16)


def oznitelik(veri: Path, parca: int, toplam: int) -> None:
    from openwakeword.utils import AudioFeatures

    rng = np.random.default_rng(2000 + parca)
    f = AudioFeatures(ncpu=1)
    # FLEURS test: ilk 370 kayıt eğitime, kalanı ölçüme.
    egitim_konusma = fleurs_oku(veri, "dev", lambda i: i % toplam == parca)
    egitim_konusma += fleurs_oku(veri, "test", lambda i: i < 370 and i % toplam == parca)
    test_konusma = fleurs_oku(veri, "test", lambda i: i >= 370 and i % toplam == parca)
    klip, y, test, kimlik = klipleri_oku(veri / f"ses_{parca}.npz")
    X, Y, T, K = [], [], [], []
    for x, e, t, k in zip(klip, y, test, kimlik, strict=True):
        for _ in range(1 if t else 3):
            X.append(boz(x, rng, egitim_konusma))
            Y.append(e)
            T.append(t)
            K.append(k)
    oz = f.embed_clips(np.stack(X), batch_size=64).astype(np.float16)

    def akit(konusmalar):  # gerçek konuşma: kesintisiz akış → (çerçeve, 96)
        parcalar = []
        for x in konusmalar:
            s = (x * 32767 * 10 ** rng.uniform(-1.2, 0)).astype(np.int16)
            if len(s) >= PENCERE:
                parcalar.append(f.embed_clips(s[None], batch_size=64)[0].astype(np.float16))
        return np.concatenate(parcalar)

    np.savez(
        veri / f"oz_{parca}.npz", x=oz, y=Y, test=T, kimlik=K,
        tr_egitim=akit(egitim_konusma), tr_test=akit(test_konusma),
    )
    print(parca, oz.shape)


def pencereler(akis: np.ndarray) -> np.ndarray:
    """(çerçeve, 96) → (n, 16, 96); modelin canlıda gördüğü kayan pencere."""
    return np.lib.stride_tricks.sliding_window_view(akis, 16, axis=0).transpose(0, 2, 1)


def yanlis_uyari(skor: np.ndarray, esik: float) -> int:
    """2 sn soğuma süresiyle ayrı tetikleme sayısı."""
    n, son = 0, -99
    for i in np.flatnonzero(skor >= esik):
        if i - son >= 25:
            n, son = n + 1, i
    return n


def _ag(tur: str):
    from torch import nn

    if tur == "evrisim":  # zaman ekseninde evrişim: ezberlemesi zor, kaymaya dayanıklı
        class Cevir(nn.Module):
            def forward(self, x):
                return x.transpose(1, 2)

        return nn.Sequential(
            Cevir(), nn.BatchNorm1d(96), nn.Dropout(0.1),
            nn.Conv1d(96, 64, 3), nn.BatchNorm1d(64), nn.ReLU(), nn.Dropout(0.2),
            nn.Conv1d(64, 64, 3, stride=2), nn.BatchNorm1d(64), nn.ReLU(), nn.Dropout(0.2),
            nn.Conv1d(64, 64, 3), nn.BatchNorm1d(64), nn.ReLU(),
            nn.Flatten(), nn.Dropout(0.3), nn.Linear(64 * 4, 1),
        )
    dusur = 0.5 if tur == "mlp_siki" else 0.3
    return nn.Sequential(
        nn.Flatten(), nn.Dropout(0.1), nn.Linear(16 * 96, 128), nn.LayerNorm(128), nn.ReLU(),
        nn.Dropout(dusur), nn.Linear(128, 64), nn.LayerNorm(64), nn.ReLU(), nn.Linear(64, 1),
    )


def egit(veri: Path, cikti: Path, tur: str = "evrisim", adim_say: int = 12000,
         cekirdek: int = 6) -> None:
    import torch
    from torch import nn

    torch.manual_seed(0)
    torch.set_num_threads(cekirdek)
    rng = np.random.default_rng(0)
    d = [np.load(p) for p in sorted(veri.glob("oz_*.npz"))]
    X, y, test = (np.concatenate([p[a] for p in d]) for a in ("x", "y", "test"))
    tr_eg = np.concatenate([pencereler(p["tr_egitim"]) for p in d])
    acav_yol = sorted((veri / "neg").glob("acav_*"))
    # 3 GB: belleğe alınmaz, diskten eşlenir.
    acav = [np.memmap(p, np.float16, "r").reshape(-1, 16, 96) for p in acav_yol]
    dog = np.load(veri / "neg" / "dogrulama.npy")
    # İlk %40 eğitime (kesintisiz akış), kalanı ölçüme: ACAV pencereleri tek başına ezberleniyor.
    dog_eg, dog_ayar, dog_rapor = np.split(dog, [int(len(dog) * 0.4), int(len(dog) * 0.7)])
    dog_eg = pencereler(dog_eg)
    ol, zor = X[(y == 1) & ~test], X[(y == 0) & ~test]
    print(f"olumlu {len(ol)}  zor {len(zor)}  türkçe {len(tr_eg)}  acav {sum(map(len, acav))}")

    model = _ag(tur)
    opt = torch.optim.AdamW(model.parameters(), 1e-3, weight_decay=1e-2)
    plan = torch.optim.lr_scheduler.OneCycleLR(opt, 1e-3, adim_say)

    def sec(a, n):
        return a[rng.integers(len(a), size=n)]

    def skorla(a):
        model.eval()
        with torch.no_grad():
            s = [torch.sigmoid(model(torch.from_numpy(np.array(a[i : i + 8192], np.float32))))
                 for i in range(0, len(a), 8192)]
        model.train()
        return torch.cat(s).numpy()[:, 0]

    zor_arka = X[:0]
    kayip = torch.zeros(())
    for adim in range(adim_say):
        if adim and adim % (adim_say // 5) == 0:  # modelin yanıldığı arka planı öne çıkar
            zorlar, n = [], 0
            for a in (*acav, dog_eg):
                sk = skorla(a)
                n += int((sk > 0.5).sum())
                zorlar.append(a[np.sort(np.argsort(-sk)[: max(400, len(a) // 50)])])
            zor_arka = np.concatenate(zorlar).astype(np.float16)
            print(adim, f"kayıp {kayip.item():.4f}  arka plan>0.5: {n}", flush=True)
        parcalar = [sec(ol, 256), sec(zor, 192), sec(tr_eg, 256), sec(dog_eg, 256)]
        parcalar += [sec(acav[i], 128) for i in rng.integers(len(acav), size=4)]
        if len(zor_arka):
            parcalar.append(sec(zor_arka, 192))
        b = torch.from_numpy(np.concatenate(parcalar).astype(np.float32))
        h = torch.zeros(len(b))
        h[:256] = 1
        kayip = nn.functional.binary_cross_entropy_with_logits(
            model(b)[:, 0], h * 0.98 + 0.01, weight=1 + (1 - h) * 4 * adim / adim_say
        )
        opt.zero_grad()
        kayip.backward()
        opt.step()
        plan.step()

    s_ol, s_zor = skorla(X[(y == 1) & test]), skorla(X[(y == 0) & test])
    s_tr = np.concatenate([skorla(pencereler(p["tr_test"])) for p in d])
    s_a, s_r = skorla(pencereler(dog_ayar)), skorla(pencereler(dog_rapor))
    saat = 0.08 / 3600
    print(f"test: olumlu {len(s_ol)}, zor {len(s_zor)}, türkçe {len(s_tr) * saat:.2f} sa, "
          f"arka plan {len(s_a) * saat:.1f}+{len(s_r) * saat:.1f} sa")
    print("eşik  yakalama  zor-yanlış  türkçe-yanlış  arkaplan/sa(ayar)  arkaplan/sa(rapor)")
    for e in (0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9):
        print(f"{e:.1f}   {(s_ol >= e).mean():7.1%}  {(s_zor >= e).mean():9.1%}  "
              f"{yanlis_uyari(s_tr, e):8d}  {yanlis_uyari(s_a, e) / len(s_a) / saat:14.2f}  "
              f"{yanlis_uyari(s_r, e) / len(s_r) / saat:14.2f}")

    model.eval()
    torch.onnx.export(nn.Sequential(model, nn.Sigmoid()), (torch.zeros(1, 16, 96),), str(cikti),
                      input_names=["x"], output_names=["skor"], dynamo=False, opset_version=17)
    print("yazıldı:", cikti, cikti.stat().st_size // 1024, "KB")


def birlestir(cikti: Path, modeller: list[str]) -> None:
    """Farklı türler farklı yerlerde yanılıyor; ortalama yanlış uyanmayı düşürüyor."""
    import onnx
    from onnx import helper

    dugum, sabit, skorlar = [], [], []
    for i, yol in enumerate(modeller):
        m = onnx.compose.add_prefix(onnx.load(yol), f"m{i}_", rename_inputs=False)
        dugum += m.graph.node
        sabit += m.graph.initializer
        skorlar.append(m.graph.output[0].name)
    dugum.append(helper.make_node("Mean", skorlar, ["skor"]))
    tip = onnx.TensorProto.FLOAT
    g = helper.make_graph(
        dugum, "hey_arixsa", [helper.make_tensor_value_info("x", tip, [1, 16, 96])],
        [helper.make_tensor_value_info("skor", tip, [1, 1])], sabit,
    )
    son = helper.make_model(g, opset_imports=m.opset_import, ir_version=m.ir_version)
    onnx.checker.check_model(son, full_check=True)
    onnx.save(son, cikti)


if __name__ == "__main__":
    if len(sys.argv) < 4:
        sys.exit(__doc__)
    asama, veri = sys.argv[1], Path(sys.argv[2])
    if asama == "ses":
        ses_uret(veri, *map(int, sys.argv[3:]))
    elif asama == "oznitelik":
        oznitelik(veri, *map(int, sys.argv[3:]))
    elif asama == "egit":
        egit(veri, Path(sys.argv[3]), *sys.argv[4:5], *map(int, sys.argv[5:]))
    elif asama == "birlestir":
        birlestir(veri, sys.argv[3:])
    else:
        sys.exit(__doc__)
