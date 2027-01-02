// Kararlar sayfası: önce emin olunanlar tek onayla, sonra en uzun kayıtlar tek tek.
//
// Aşamalar (kararAsama, uygulama.js'te tanımlı):
//   "toplu"  -> "146 pencereden eminim" (hepsini tek düğmeyle işaretle)
//   "tek"    -> "Bu çalışma mıydı?" (C: çalışmaydı, D: değildi, boşluk: geç, Z: geri al)
//   "bitti"  -> "Herkes içeride"
//   "liste"  -> eski ayrıntılı liste (Listeye bak / Yine de göster)
// Pencere başlıkları dışarıdan gelen metindir: yalnızca textContent ile yazılır.

const KARAR_TUR_BOYU = 20;        // Bir turda en çok bu kadar soru sorulur
const KARAR_TOPLU_EN_AZ = 5;      // Bundan az emin kayıt varsa toplu ekran hiç çıkmaz
const KARAR_TOPLU_ESIK = 90;      // "Eminim" demek için gereken güven (%)

let kararToplu = null;            // Toplu onay önizlemesi (sunucudan)
let kararSirasi = [];             // Bu turda sorulacak kayıtlar
let kararVerilen = 0;
let kararTurBoyu = 0;
let kararKazanilanSn = 0;         // Bu ziyarette çalışmaya eklenen süre
let kararToplam = 0;              // Bekleyenlerin gerçek sayısı
let kararKucukSayisi = 0;         // Bu tura sığmayan küçük kayıtlar
let kararAciliyor = false;
let kararIsleniyor = false;
let kararBildirimZamanlayici = 0;

const kararTohumu = (kayit) => [...`${kayit.deger}`].reduce((t, h) => (t * 31 + h.codePointAt(0)) >>> 0, 7);

function kararAsamaGoster(asama) {
  kararAsama = asama;
  const listede = asama === "liste";
  $("karar-akis").hidden = listede;
  $("karar-liste").hidden = !listede;
  if (listede) {
    bekleyenListesiniCiz();
    tahminBilgisiniYenile().catch(() => {});
  } else {
    kararEkraniniCiz();
  }
}

// Sayfa açılınca: yarım kalan tur varsa kaldığı yerden, yoksa baştan
async function kararlariAc() {
  if (kararAsama === "tek" && kararSirasi.length) {
    kararAsamaGoster("tek");
    return;
  }
  if (kararAciliyor) return;
  kararAciliyor = true;
  try {
    await kararTurunuBaslat();
  } catch (hata) {
    // Sayfa boş kalmasın; bağlantı dönünce bekleyenleriYenile yeniden dener (kararAsama hâlâ boş)
    $("karar-panel").replaceChildren(el("p", "sahne-not", "Bağlantı yok. Dönünce kendiliğinden yenilenecek."));
    throw hata;
  } finally {
    kararAciliyor = false;
  }
}

async function kararTurunuBaslat({ topluyuAtla = false } = {}) {
  const [sayi, toplu, liste] = await Promise.all([
    api("/api/karar-bekleyenler/sayi"),
    topluyuAtla ? null : api(`/api/karar-bekleyenler/tahmin-onizleme?esik_yuzde=${KARAR_TOPLU_ESIK}`).catch(() => null),
    api("/api/karar-bekleyenler?sirala=sure"),
  ]);
  kararToplam = sayi.toplam;
  kararToplu = toplu && toplu.baslik_sayisi >= KARAR_TOPLU_EN_AZ ? toplu : null;
  kararSirasi = liste.slice(0, KARAR_TUR_BOYU);
  kararTurBoyu = kararSirasi.length;
  kararVerilen = 0;
  kararKucukSayisi = Math.max(0, kararToplam - kararTurBoyu);
  kararAsamaGoster(kararToplu ? "toplu" : kararTurBoyu ? "tek" : "bitti");
}

// ---------- Çizim ----------

function buyukDugme(metin, renk, tiklaninca, tus) {
  const d = el("button", `buyuk-dugme ${renk}`);
  d.type = "button";
  if (tus) d.append(el("kbd", "", tus));
  d.append(el("span", "", metin));
  d.addEventListener("click", tiklaninca);
  return d;
}

function kararEtiketi(hukum) {
  return el("span", `karar-etiket ${hukum}`, hukum === "ders" ? "Çalışma" : "Değil");
}

function kararEkraniniCiz() {
  const panel = $("karar-panel");
  const sahne = $("karar-sahne");
  const karakterler = kararSirasi.map((k) => ({
    renk: KARAKTER_RENKLERI[kararTohumu(k) % KARAKTER_RENKLERI.length],
    agiz: k.tahmin && k.tahmin.olasilik >= .65 ? (k.tahmin.hukum === "ders" ? "mutlu" : "uzgun") : "duz",
  }));
  if (kararAsama === "toplu") {
    sahne.replaceChildren(kapiSahnesi({ kalabalik: 9, sirada: [{ renk: "isaret", agiz: "mutlu" }] }));
    panel.replaceChildren(...kararTopluPaneli());
  } else if (kararAsama === "tek") {
    sahne.replaceChildren(kapiSahnesi({ sirada: karakterler }));
    panel.replaceChildren(...kararTekPaneli());
  } else {
    sahne.replaceChildren(kapiSahnesi({ kapali: true }));
    panel.replaceChildren(...kararBittiPaneli());
  }
}

function kararTopluPaneli() {
  const t = kararToplu;
  const kutu = el("div", "panel-kutu");
  const serit = el("div", "karar-serit");
  const ders = el("div", "ders", `${t.ders_baslik_sayisi} çalışma`);
  const degil = el("div", "degil", `${t.ders_degil_baslik_sayisi} değil`);
  ders.style.flexGrow = String(t.ders_baslik_sayisi);
  degil.style.flexGrow = String(t.ders_degil_baslik_sayisi);
  ders.hidden = !t.ders_baslik_sayisi;
  degil.hidden = !t.ders_degil_baslik_sayisi;
  serit.append(ders, degil);

  const ornekler = el("ul", "karar-ornekler");
  for (const o of t.karisik_ornekler) {
    const satir = el("li");
    const ad = el("span", "karar-ornek-ad sigarsa");
    const nerede = `${o.ad}, ${o.oturum_sayisi} kez`;
    ad.append(el("strong", "", o.deger), el("span", "soluk", nerede));
    ad.title = `${o.deger} (${nerede})`;
    satir.append(ad, kararEtiketi(o.hukum));
    ornekler.append(satir);
  }

  const dugmeler = el("div", "karar-dugmeler");
  dugmeler.append(
    buyukDugme("Hepsini böyle işaretle", "sari genis", kararTopluUygula),
    buyukDugme("Listeye bak", "mavi", () => kararAsamaGoster("liste")),
  );
  kutu.append(serit, ornekler, dugmeler);
  const kalan = Math.min(KARAR_TUR_BOYU, Math.max(0, kararToplam - t.baslik_sayisi));
  return [
    el("h2", "dev-baslik", `${t.baslik_sayisi} pencereden eminim`),
    kutu,
    el("p", "sahne-not", kalan ? `Sonra sana yalnız ${kalan} büyük kayıt kalıyor.` : "Sonra soracak bir şeyim kalmıyor."),
  ];
}

function kararTahminYazisi(k) {
  if (!k.tahmin || k.tahmin.olasilik < .65) return "Emin değilim";
  return k.tahmin.hukum === "ders" ? "Çalışma gibi duruyor" : "Çalışma değil gibi";
}

function kararTekPaneli() {
  const k = kararSirasi[0];
  const baslik = el("h2", "dev-baslik", "Bu çalışma mıydı?");
  baslik.id = "karar-soru";
  baslik.tabIndex = -1;

  const kutu = el("div", "panel-kutu");
  kutu.append(
    el("p", "karar-nerede", `${k.ad}, ${k.oturum_sayisi} kez, toplam ${sureBicimi(k.sure_sn)}`),
    el("p", "karar-baslik", k.tur === "baslik" ? k.deger : k.ad),
    el("p", "karar-tahmin", kararTahminYazisi(k)),
  );
  const cift = el("div", "karar-cift");
  cift.append(
    buyukDugme("Çalışmaydı", "sari", () => kararVer("ders"), "C"),
    buyukDugme("Değildi", "mercan", () => kararVer("ders_degil"), "D"),
  );
  const alt = el("div", "karar-alt");
  const hep = el("label", "kutucuk");
  const isaret = el("input");
  isaret.type = "checkbox";
  isaret.id = "karar-hep";
  isaret.checked = true;
  hep.append(isaret, el("span", "", "Hep böyle say"));
  const gec = el("button", "gec-dugme");
  gec.type = "button";
  gec.append(el("kbd", "", "boşluk"), el("span", "", "Geç"));
  gec.addEventListener("click", kararGec);
  alt.append(hep, gec);
  kutu.append(cift, alt);

  const ilerleme = el("div", "karar-ilerleme");
  const pencereler = el("div", "karar-pencereler");
  pencereler.setAttribute("role", "img");
  pencereler.setAttribute("aria-label", `${kararTurBoyu} karardan ${kararVerilen} tanesi verildi`);
  for (let i = 0; i < kararTurBoyu; i++) pencereler.append(el("i", i < kararVerilen ? "yandi" : ""));
  ilerleme.append(pencereler, el("span", "", `${kararVerilen} / ${kararTurBoyu}`));

  const ogeler = [baslik, kutu, ilerleme];
  const kucukKalan = Math.min(kararKucukSayisi, kararToplam);
  const not = el("p", "sahne-not", kucukKalan > 0 ? `Kalan ${kucukKalan} küçük kayıt acele değil. ` : "");
  not.append(listeBaglantisi(kucukKalan > 0 ? "Yine de göster" : "Listeye ve kurallara bak"));
  ogeler.push(not);
  return ogeler;
}

// Öğrenilen kurallar ve ayrıntılı liste her aşamadan açılabilmeli
function listeBaglantisi(metin) {
  const d = el("button", "yazi-dugme", metin);
  d.type = "button";
  d.addEventListener("click", () => kararAsamaGoster("liste"));
  return d;
}

function kararBittiPaneli() {
  const ogeler = [el("h2", "dev-baslik", "Herkes içeride")];
  if (kararKazanilanSn >= 60) {
    ogeler.push(el("p", "karar-bitti-buyuk", `Çalışma süren ${sureBicimi(kararKazanilanSn)} arttı.`),
      el("p", "sahne-not", "Benzerleri gelince artık sormam."));
  } else {
    ogeler.push(el("p", "sahne-not", "Karar bekleyen büyük kayıt yok."));
  }
  const dugmeler = el("div", "karar-dugmeler");
  dugmeler.append(buyukDugme("Bugün'e dön", "sari", () => sayfaAc("ozet")));
  if (kararToplam > 0) dugmeler.append(buyukDugme(`Kalan ${kararToplam} kayıt`, "mavi", () => kararAsamaGoster("liste")));
  ogeler.push(dugmeler);
  if (!kararToplam) {
    const not = el("p", "sahne-not");
    not.append(listeBaglantisi("Öğrendiğim kurallara bak"));
    ogeler.push(not);
  }
  return ogeler;
}

// ---------- Karar verme ve geri alma ----------

// Alttaki beyaz şerit: "146 pencere işaretlendi [Geri al]"
// jeton: toplu kararın geri alma jetonu ya da geri almayı yapan fonksiyon
function kararBildir(metin, jeton, geriAlinca) {
  clearTimeout(kararBildirimZamanlayici);
  const kutu = $("bildirim");
  kutu.replaceChildren(el("span", "", metin));
  if (jeton) {
    const d = el("button", "", "Geri al");
    d.type = "button";
    d.id = "bildirim-geri-al";
    d.addEventListener("click", async () => {
      d.disabled = true;
      try {
        if (typeof jeton === "function") await jeton();
        else await apiGonder("/api/karar-bekleyenler/geri-al", "POST", { jeton });
      } catch (hata) {
        // 404: sunucu artık hatırlamıyor. Bağlantı hatasında aynı jetonla yeniden denenebilir.
        if (String(hata.message).endsWith("-> 404")) kararBildir("Geri alınamadı.");
        else kararBildir("Geri alınamadı, tekrar dene.", jeton, geriAlinca);
        return;
      }
      kutu.hidden = true;
      if (geriAlinca) await Promise.resolve(geriAlinca()).catch(() => {});
      hepsiniYenile(true);
    });
    kutu.append(d);
  }
  kutu.hidden = false;
  kararBildirimZamanlayici = setTimeout(() => { kutu.hidden = true; }, jeton ? 20000 : 5000);
}

async function kararTopluUygula() {
  if (kararIsleniyor || !kararToplu) return;
  kararIsleniyor = true;
  const t = kararToplu;
  try {
    let yanit;
    try {
      yanit = await apiGonder("/api/karar-bekleyenler/tahmin-uygula", "POST", { esik_yuzde: t.esik_yuzde, imza: t.imza });
    } catch (hata) {
      // Liste arada değiştiyse (409) yeni önizleme gösterilir; hiçbir kayıt değişmemiştir
      const degisti = String(hata.message).endsWith("-> 409");
      if (degisti) await kararTurunuBaslat().catch(() => {});
      kararBildir(degisti ? "Liste değişmiş, yenisini gösteriyorum." : "Kaydedilemedi, tekrar dener misin?");
      return;
    }
    const onceki = kararKazanilanSn;
    kararKazanilanSn += t.ders_sure_sn;
    // Geri al şeridi liste yenilenmeden önce çıkar: yenileme hata verirse jeton kaybolmasın
    kararBildir(`${yanit.baslik_sayisi} pencere işaretlendi`, yanit.geri_al, async () => {
      kararKazanilanSn = onceki;
      await kararTurunuBaslat();
    });
    await kararTurunuBaslat({ topluyuAtla: true }).catch(() => { kararAsama = ""; });
    hepsiniYenile(true);
  } finally {
    kararIsleniyor = false;
  }
}

function kararSoruyaOdaklan() {
  const soru = $("karar-soru");
  if (soru) soru.focus({ preventScroll: true });   // Boşluk tuşu son basılan düğmeyi tekrar çalıştırmasın
}

// Öndeki karakter içeri girer (çalışma) ya da yoluna gider (değil)
function kararAnimasyonu(hukum) {
  const ondeki = document.querySelector("#karar-sahne .karakter-ondeki .karakter-govde");
  if (!ondeki || hareketAzMi()) return Promise.resolve();
  ondeki.classList.add(hukum === "ders" ? "giriyor" : "gidiyor");
  return new Promise((bitti) => setTimeout(bitti, 380));
}

async function kararVer(hukum) {
  const k = kararSirasi[0];
  if (kararIsleniyor || !k || kararAsama !== "tek") return;
  kararIsleniyor = true;
  const ogren = $("karar-hep").checked;
  try {
    const [yanit] = await Promise.all([
      apiGonder("/api/karar-bekleyenler", "POST", { tur: k.tur, deger: k.deger, hukum, ogren }),
      kararAnimasyonu(hukum),
    ]);
    const eklenen = hukum === "ders" ? k.sure_sn : 0;
    kararSirasi.shift();
    kararVerilen += 1;
    kararToplam = Math.max(0, kararToplam - 1);
    kararTurBoyu = kararVerilen + kararSirasi.length;
    kararKazanilanSn += eklenen;
    kararSonrakineGec();
    kararBildir(hukum === "ders" ? "Çalışma sayıldı" : "Çalışma sayılmadı", yanit.geri_al, async () => {
      kararSirasi.unshift(k);
      kararVerilen = Math.max(0, kararVerilen - 1);
      kararToplam += 1;
      kararKazanilanSn -= eklenen;
      kararAsamaGoster("tek");
      kararSoruyaOdaklan();
    });
    hepsiniYenile(true);
  } catch {
    kararBildir("Kaydedilemedi, tekrar dener misin?");
  } finally {
    kararIsleniyor = false;
  }
}

// "Geç": kayıt olduğu gibi kalır, bu turda bir daha sorulmaz
function kararGec() {
  if (kararIsleniyor || kararAsama !== "tek" || !kararSirasi.length) return;
  kararSirasi.shift();
  kararTurBoyu = kararVerilen + kararSirasi.length;
  kararSonrakineGec();
}

function kararSonrakineGec() {
  kararAsamaGoster(kararSirasi.length ? "tek" : "bitti");
  kararSoruyaOdaklan();
}

// ---------- Olay bağlamaları (uygulama.js çağırır) ----------

function kararlariKur() {
  $("karar-listeden-don").addEventListener("click", () => kararTurunuBaslat().catch(() => {}));
  document.addEventListener("keydown", (olay) => {
    if (aktifSayfa !== "bekleyenler" || olay.ctrlKey || olay.altKey || olay.metaKey || olay.repeat) return;
    const tus = (olay.key || "").toLocaleLowerCase("tr");
    if (tus === "z" && !yaziOdaktaMi(olay.target) && !$("bildirim").hidden) {
      const geri = $("bildirim-geri-al");
      if (geri) geri.click();
      return;
    }
    if (kararAsama !== "tek") return;
    // "Hep böyle say" kutusu odaktayken boşluk onu değiştirmeli; C ve D her yerde çalışır
    if (tus === "c") kararVer("ders");
    else if (tus === "d") kararVer("ders_degil");
    else if (tus === " " && !["INPUT", "BUTTON"].includes(olay.target.tagName)) {
      olay.preventDefault();
      kararGec();
    }
  });
}
