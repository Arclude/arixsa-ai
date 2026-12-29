// Sayfanın içinde, sayfanın kendi kodundan yalıtılmış dünyada çalışır: site buradaki
// değişkenleri göremez ve değiştiremez.
(() => {
  if (globalThis.arixsa) return;

  const SECICI = [
    'a[href]', 'button', 'input:not([type=hidden])', 'textarea', 'summary',
    '[role=button]', '[role=link]', '[role=menuitem]', '[role=tab]', '[role=checkbox]',
    '[role=textbox]', '[contenteditable=""]', '[contenteditable=true]', '[onclick]',
  ].join(',');
  const DUGME_TURLERI = ['button', 'submit', 'reset', 'image', 'checkbox', 'radio', 'file', 'color', 'range'];
  const GIZLI = /password|one-time-code|\bcc-|kart|card|cvv|cvc|parola|sifre|şifre/i;
  let ogeler = [];

  const kisalt = (s, n) => (s || '').replace(/\s+/g, ' ').trim().slice(0, n);

  function gorunur(el) {
    const r = el.getBoundingClientRect();
    return r.width > 1 && r.height > 1 &&
      el.checkVisibility({ opacityProperty: true, visibilityProperty: true });
  }

  function yaziAlani(el) {
    if (el.matches('textarea,[role=textbox]') || el.isContentEditable) return true;
    return el.tagName === 'INPUT' && !DUGME_TURLERI.includes(el.type);
  }

  function tanim(el) {
    const alan = yaziAlani(el);
    const dugmeYazisi = el.tagName === 'INPUT' && ['button', 'submit', 'reset'].includes(el.type) ? el.value : '';
    // Alanın İÇİNDEKİ yazı okunmaz: kullanıcının yazdığı özel bir şey olabilir.
    const ad = el.getAttribute('aria-label') || el.labels?.[0]?.innerText || (alan ? '' : el.innerText) ||
      dugmeYazisi || el.getAttribute('placeholder') || el.title || el.querySelector?.('img[alt]')?.alt ||
      el.getAttribute('name') || '';
    const link = el.tagName === 'A' && el.getAttribute('role') !== 'button' && /^https?:$/.test(el.protocol);
    return {
      tur: alan ? 'alan' : link ? 'bağlantı' : 'düğme',
      etiket: kisalt(ad, 100),
      adres: link ? el.href : '',
      gizli: alan && (el.type === 'password' ||
        GIZLI.test([el.autocomplete, el.name, el.id, el.placeholder, ad].join(' '))),
    };
  }

  function bul(no, etiket) {
    const el = ogeler[no - 1];
    // Onay sorulurken sayfa düğmeyi değiştirdiyse basılmaz.
    if (!el?.isConnected || tanim(el).etiket !== etiket) throw new Error('sayfa değişti');
    return el;
  }

  globalThis.arixsa = {
    oku(bas, uzunluk, azami) {
      const ana = document.querySelector('main, article, [role=main]');
      const metin = (ana?.innerText.length > 400 ? ana : document.body)?.innerText ?? '';
      const adresler = new Set();
      let hepsi = [...document.querySelectorAll(SECICI)].filter((el) => !el.disabled && gorunur(el))
        .map((el) => [el, tanim(el)]).filter(([, t]) => t.etiket)
        .filter(([, t]) => !t.adres || (!adresler.has(t.adres) && adresler.add(t.adres)));
      // Liste sığmıyorsa ekranın üstünde kalanlar atlanır; aşağı kaydırınca devamı gelir.
      if (hepsi.length > azami) hepsi = hepsi.filter(([el]) => el.getBoundingClientRect().bottom > 0);
      hepsi = hepsi.slice(0, azami);
      ogeler = hepsi.map(([el]) => el);
      const liste = hepsi.map(([, t]) => t);
      const sade = metin.replace(/[ \t]+/g, ' ').replace(/\s*\n\s*/g, '\n').trim();
      return { metin: sade.slice(bas, bas + uzunluk), toplam: sade.length, ogeler: liste };
    },

    // Tıklanacak nokta. Üstünü başka bir şey örtüyorsa hata: yanlış yere basılmasın.
    nokta(no, etiket) {
      const el = bul(no, etiket);
      el.scrollIntoView({ block: 'center', inline: 'center', behavior: 'instant' });
      const r = el.getClientRects()[0] ?? el.getBoundingClientRect();
      const x = r.left + r.width / 2, y = r.top + r.height / 2;
      const ust = document.elementFromPoint(x, y);
      if (!ust || !(el.contains(ust) || ust.contains(el) || ust.closest('label')?.control === el)) {
        throw new Error('öğenin üstü örtülü');
      }
      return { x, y };
    },

    odakla(no, etiket) {
      const el = bul(no, etiket);
      const t = tanim(el);
      if (t.tur !== 'alan') throw new Error('yazı alanı değil');
      if (t.gizli) throw new Error('gizli alan');
      el.scrollIntoView({ block: 'center', behavior: 'instant' });
      el.focus();
      if (el.select) el.select();
      else getSelection().selectAllChildren(el);
      // Sayfa odağı başka alana kaçırdıysa yazma.
      if (document.activeElement !== el && !el.contains(document.activeElement)) throw new Error('alan seçilemedi');
    },
  };
})();
