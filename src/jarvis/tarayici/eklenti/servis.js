// Arixsa tarayıcı eklentisi — arterm-browser-bridge'den uyarlandı (LICENSES/).
//
// Ses motoruyla yerel bağlantı (native messaging) üzerinden konuşur. Yalnızca Arixsa'nın
// açtığı sekmelere dokunur; kullanıcının kendi sekmelerini listelemez ve okumaz.

const KONAK = 'com.arclude.arixsa';
const GRUP = 'Arixsa';
const YUKLEME_SINIRI = 15000;

let kapi = null;
let sekmeler = null; // Arixsa'nın sekmeleri; en son kullanılan sonda

// ---------------------------------------------------------------- bağlantı

function baglan() {
  if (kapi) return;
  kapi = chrome.runtime.connectNative(KONAK);
  kapi.onMessage.addListener(istek);
  kapi.onDisconnect.addListener(() => { void chrome.runtime.lastError; kapi = null; });
}

chrome.runtime.onStartup.addListener(baglan);
chrome.runtime.onInstalled.addListener(baglan);
chrome.alarms.create('baglan', { periodInMinutes: 1 });
chrome.alarms.onAlarm.addListener(baglan);
baglan();

async function istek({ id, islem, ...p }) {
  let cevap;
  try {
    if (!Object.hasOwn(ISLEMLER, islem)) throw new Error('bilinmeyen işlem');
    cevap = { id, tamam: true, sonuc: await ISLEMLER[islem](p) };
  } catch (e) {
    cevap = { id, tamam: false, hata: String(e?.message ?? e) };
  }
  kapi?.postMessage(cevap);
}

// ---------------------------------------------------------------- sekmeler

// Servis çalışanı uykuya dalınca değişkenler silinir; liste oturum deposunda durur.
async function yukle() {
  sekmeler ??= (await chrome.storage.session.get('sekmeler')).sekmeler ?? [];
}

async function sahiplen(no) {
  await yukle();
  sekmeler = [...sekmeler.filter((s) => s !== no), no];
  await chrome.storage.session.set({ sekmeler });
}

chrome.tabs.onRemoved.addListener(async (no) => {
  await yukle();
  sekmeler = sekmeler.filter((s) => s !== no);
  await chrome.storage.session.set({ sekmeler });
});

// Arixsa'nın sekmesindeki bir bağlantı yeni sekme açarsa o da Arixsa'nındır.
chrome.tabs.onCreated.addListener(async (sekme) => {
  await yukle();
  if (sekme.openerTabId != null && sekmeler.includes(sekme.openerTabId)) await sahiplen(sekme.id);
});

async function gecerli() {
  await yukle();
  const [etkin] = await chrome.tabs.query({ active: true, lastFocusedWindow: true });
  if (etkin && sekmeler.includes(etkin.id)) return etkin.id;
  if (!sekmeler.length) throw new Error('açık sayfa yok');
  return sekmeler.at(-1);
}

async function grupla(no) {
  try {
    const sekme = await chrome.tabs.get(no);
    const [grup] = await chrome.tabGroups.query({ title: GRUP, windowId: sekme.windowId });
    const groupId = await chrome.tabs.group(
      grup ? { tabIds: [no], groupId: grup.id } : { tabIds: [no], createProperties: { windowId: sekme.windowId } });
    if (!grup) await chrome.tabGroups.update(groupId, { title: GRUP, color: 'purple' });
  } catch { /* gruplama yalnızca görünüş */ }
}

const bekle = (ms) => new Promise((r) => setTimeout(r, ms));

// Süre dolunca hata verilmez: yavaş sayfada o ana kadar yüklenen okunur.
async function yuklenmesiniBekle(no) {
  const son = Date.now() + YUKLEME_SINIRI;
  await bekle(300);
  while (Date.now() < son) {
    const s = await chrome.tabs.get(no);
    if (s.status === 'complete' && !s.pendingUrl) break;
    await bekle(100);
  }
  await bekle(300); // betikle çizilen sayfalar için
}

function adresDenetle(adres) {
  if (!/^https?:\/\//i.test(adres)) throw new Error('yalnızca web adresi açılır');
}

// ---------------------------------------------------------------- sayfa

async function sayfada(no, func, args = []) {
  const target = { tabId: no };
  await chrome.scripting.executeScript({ target, files: ['sayfa.js'] });
  // Chrome sayfadaki hatayı buraya taşımaz; kendimiz taşıyoruz.
  const [{ result }] = await chrome.scripting.executeScript({ target, func, args });
  if (result?.hata) throw new Error(result.hata);
  return result?.deger;
}

const nokta = (n, e) => { try { return { deger: globalThis.arixsa.nokta(n, e) }; } catch (x) { return { hata: x.message }; } };
const odakla = (n, e) => { try { globalThis.arixsa.odakla(n, e); return {}; } catch (x) { return { hata: x.message }; } };
const okuSayfa = (b, u, a) => { try { return { deger: globalThis.arixsa.oku(b, u, a) }; } catch (x) { return { hata: x.message }; } };

// Hata ayıklayıcı yalnızca tıklarken ve yazarken bağlanır, hemen bırakılır.
async function girdiyle(no, is) {
  const hedef = { tabId: no };
  await chrome.debugger.attach(hedef, '1.3');
  try {
    await is((yontem, p) => chrome.debugger.sendCommand(hedef, yontem, p));
  } finally {
    await chrome.debugger.detach(hedef).catch(() => {});
  }
}

async function ayniSayfa(no, adres) {
  if ((await chrome.tabs.get(no)).url !== adres) throw new Error('sayfa değişti');
}

const ISLEMLER = {
  async ac({ adres, yeni }) {
    adresDenetle(adres);
    let no = yeni ? null : await gecerli().catch(() => null);
    if (no === null) no = (await chrome.tabs.create({ url: adres, active: true })).id;
    else await chrome.tabs.update(no, { url: adres, active: true });
    await sahiplen(no);
    await grupla(no);
    const { windowId } = await chrome.tabs.get(no);
    await chrome.windows.update(windowId, { focused: true }).catch(() => {});
    await yuklenmesiniBekle(no);
    return {};
  },

  async oku({ bas, uzunluk, azami }) {
    const no = await gecerli();
    const { url, title } = await chrome.tabs.get(no);
    return { ...(await sayfada(no, okuSayfa, [bas, uzunluk, azami])), sekme: no, adres: url, baslik: title };
  },

  async tikla({ sekme, adres, no, etiket }) {
    await yukle();
    if (!sekmeler.includes(sekme)) throw new Error('sayfa kapandı');
    await ayniSayfa(sekme, adres);
    await chrome.tabs.update(sekme, { active: true });
    await girdiyle(sekme, async (cdp) => {
      // Bağlanınca üstte çıkan bilgi çubuğu sayfayı kaydırır; yer ondan sonra ölçülür.
      await bekle(150);
      const { x, y } = await sayfada(sekme, nokta, [no, etiket]);
      const fare = { x, y, button: 'left', clickCount: 1 };
      await cdp('Input.dispatchMouseEvent', { type: 'mousePressed', ...fare });
      await cdp('Input.dispatchMouseEvent', { type: 'mouseReleased', ...fare });
    });
    await bekle(200);
    await yuklenmesiniBekle(await gecerli());
    return {};
  },

  async yaz({ sekme, adres, no, etiket, metin, gonder }) {
    await yukle();
    if (!sekmeler.includes(sekme)) throw new Error('sayfa kapandı');
    await ayniSayfa(sekme, adres);
    await chrome.tabs.update(sekme, { active: true });
    await girdiyle(sekme, async (cdp) => {
      await sayfada(sekme, odakla, [no, etiket]);
      await cdp('Input.insertText', { text: metin });
      if (!gonder) return;
      const enter = { key: 'Enter', code: 'Enter', windowsVirtualKeyCode: 13 };
      await cdp('Input.dispatchKeyEvent', { type: 'keyDown', text: '\r', ...enter });
      await cdp('Input.dispatchKeyEvent', { type: 'keyUp', ...enter });
    });
    await yuklenmesiniBekle(await gecerli());
    return {};
  },

  async gezin({ yon }) {
    const no = await gecerli();
    if (yon === 'kapat') await chrome.tabs.remove(no);
    else if (yon === 'geri') {
      // tabs.goBack, kullanıcının dokunmadığı sayfaları atlıyor; bizimkilerin çoğu öyle.
      await sayfada(no, () => { history.back(); return {}; });
      await yuklenmesiniBekle(no);
    }
    else {
      await sayfada(no, (k) => { scrollBy({ top: k * innerHeight * 0.85, behavior: 'instant' }); return {}; },
        [yon === 'asagi' ? 1 : -1]);
      await bekle(300);
    }
    return {};
  },
};
