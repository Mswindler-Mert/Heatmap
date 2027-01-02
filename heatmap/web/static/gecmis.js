// Geçmiş sayfası. "Gün": seçili günün sokağı ve oturumları. "Genel": son 12 ay, saatler, dersler.
// Veriyi uygulama.js çeker (oturumlariYenile, cizelgeyiYenile, ...); buradakiler yalnızca çizer.

const LISTE_EN_COK = 7;            // Günlük listede en çok bu kadar satır; kalanı "kısa geçiş"
const KISA_GECIS_SN = 180;

let gunCizelgesi = null;           // Son /api/zaman-cizelgesi yanıtı
let gunOturumlari = [];            // Son /api/oturumlar yanıtı
const acikOturumlar = new Set();   // Ayrıntısı açık satırlar (30 sn'lik yenilemede kapanmasın)
let listeGunu = "";

const saatYaz = (iso) => iso.slice(11, 16).replace(":", ".");

// ---------- Gün: sokak ----------

// Arka arkaya gelen aynı hükümlü parçalar tek bina olsun (en çok 10 dk arayla)
function gunBloklari(parcalar) {
  const bloklar = [];
  for (const p of [...parcalar].sort((a, b) => a.bas_dk - b.bas_dk)) {
    const tur = p.tur === "bosta" ? "mola" : p.hukum;
    const onceki = bloklar[bloklar.length - 1];
    if (onceki && onceki.tur === tur && p.bas_dk - onceki.bit <= 10) {
      onceki.bit = Math.max(onceki.bit, p.bit_dk);
      onceki.sure += p.sure_sn;
      if (!onceki.adlar.includes(p.ad)) onceki.adlar.push(p.ad);
    } else {
      bloklar.push({ tur, bas: p.bas_dk, bit: p.bit_dk, sure: p.sure_sn, adlar: [p.ad] });
    }
  }
  return bloklar.filter((b) => b.sure >= 240);   // 4 dakikadan kısa bloğa bina dikilmez
}

const BINA_RENKLERI = {
  ders: { tente: "tente-3", isiklar: ["isik3", "isik3", "isik2", "isik4"] },
  ders_degil: { tente: "tente-1", isiklar: ["isaret", "koyu:isaret"] },
  belirsiz: { tente: "belirsiz-renk", isiklar: ["belirsiz-renk", "isik0", "isik0"] },
};

function gunBinasi(blok, x, en, zemin, sira) {
  const renk = BINA_RENKLERI[blok.tur] || BINA_RENKLERI.belirsiz;
  const kat = Math.max(2, Math.min(6, 1 + Math.round((blok.katSure || blok.sure) / 60 / 9)));
  const boy = 46 + kat * 27;
  const tepe = zemin - boy;
  const r = tohumluRastgele(Math.round(blok.bas) + 3);
  const g = svg("g", { class: "gun-binasi" });
  const baslik = svg("title");
  baslik.textContent = `${blok.adlar.slice(0, 3).join(", ")}: ${sureBicimi(blok.sure)}`;
  g.append(baslik, svg("rect", { x, y: tepe, width: en, height: boy, fill: "bina-1" }), svg("rect", { x, y: tepe, width: Math.min(10, en * .2), height: boy, fill: "bina-kenar" }));
  if (en >= 60) {          // Geniş binaya çatı süsü
    const cati = catiCiz([2, 3, 0, 4][sira % 4], tepe, "bina-1");
    cati.setAttribute("transform", `translate(${x + en / 2 - 48} 0)`);
    g.append(cati);
  }
  const ic = Math.min(10, en * .2);
  const sutun = Math.max(1, Math.floor((en - ic - 8) / 21));
  const bosluk = (en - ic - sutun * 13) / (sutun + 1);
  for (let k = 0; k < kat; k++) {
    for (let s = 0; s < sutun; s++) {
      g.append(svg("rect", { x: x + ic + bosluk + s * (13 + bosluk), y: tepe + 14 + k * 27, width: 13, height: 18, rx: 1.5, fill: renk.isiklar[Math.floor(r() * renk.isiklar.length)] }));
    }
  }
  g.append(
    svg("rect", { x: x + 4, y: zemin - 16, width: en - 8, height: 16, fill: "ikincil" }),
    svg("rect", { x: x + en - 18, y: zemin - 16, width: 11, height: 16, fill: "yer" }),
    svg("path", { d: `M${x - 2} ${zemin - 28}h${en + 4}l5 12h${-(en + 14)}z`, fill: renk.tente }));
  return g;
}

function gunParki(x, en, zemin) {
  const g = svg("g");
  const adet = Math.max(1, Math.min(5, Math.round(en / 34)));
  g.append(svg("path", { d: `M${x} ${zemin}q${en / 2} -22 ${en} 0z`, fill: "koyu:mola-renk" }));
  for (let i = 0; i < adet; i++) {
    const ax = x + (en * (i + .5)) / adet;
    const boy = [30, 42, 26, 36, 32][i];
    g.append(svg("path", { d: `M${ax} ${zemin - 4}v-22`, stroke: "yer", "stroke-width": 5 }), svg("ellipse", { cx: ax, cy: zemin - 20 - boy * .7, rx: boy * .44, ry: boy * .72, fill: "mola-renk" }));
  }
  const baslik = svg("title");
  baslik.textContent = "Mola: bilgisayar başında değildin";
  g.append(baslik);
  return g;
}

function gunSokaginiCiz() {
  const kutu = $("gun-sokagi");
  const d = gunCizelgesi;
  if (!d || !kutu.clientWidth) return;
  const birim = parseFloat(getComputedStyle(document.documentElement).fontSize) / 16;
  const en = Math.round(kutu.clientWidth / birim);
  const zemin = 250;
  const gb = d.gun_baslangici_dk || 0;
  const bloklar = gunBloklari(d.parcalar);

  // Görünen aralık: en az 8 saat, tam saatlere yuvarlanır
  let bas = bloklar.length ? Math.floor(bloklar[0].bas / 60) * 60 : 540 - gb;
  let son = bloklar.length ? Math.ceil(Math.max(...bloklar.map((b) => b.bit)) / 60) * 60 : bas + 480;
  if (son - bas < 480) son = bas + 480;
  const kenar = Math.min(110, en * .08);
  const x = (dk) => kenar + ((dk - bas) / (son - bas)) * (en - kenar * 2);

  const sahne = svg("svg", { viewBox: `0 0 ${en} 310`, role: "img" });
  sahne.setAttribute("aria-label", `Günün sokağı: ${bloklar.filter((b) => b.tur === "ders").length} çalışma binası, ${bloklar.filter((b) => b.tur === "mola").length} mola parkı`);
  sahne.append(svg("rect", { x: 0, y: zemin, width: en, height: 60, fill: "yer" }), svg("rect", { x: 0, y: zemin, width: en, height: 7, fill: "yer-cizgi" }));

  let sira = 0;
  for (const b of bloklar) {
    const sol = x(b.bas);
    const genis = Math.max(28, x(b.bit) - sol);
    if (b.tur === "mola") {
      sahne.append(gunParki(sol, genis, zemin));
      continue;
    }
    // Çok uzun çalışma tek geniş duvar yerine yan yana binalar olur
    const adet = Math.max(1, Math.round(genis / 120));
    for (let i = 0; i < adet; i++) {
      sahne.append(gunBinasi({ ...b, bas: b.bas + i * 7, katSure: adet > 1 ? Math.min(b.sure, 2400 + (i % 3) * 540) : 0 }, sol + (genis / adet) * i + 1, genis / adet - 2, zemin, sira++));
    }
  }

  const adim = Math.max(1, Math.ceil(((son - bas) / 60) / Math.max(4, Math.floor(en / 110)))) * 60;
  for (let dk = bas; dk <= son; dk += adim) {
    const yazi = svg("text", { x: x(dk), y: zemin + 32, "text-anchor": "middle", class: "sokak-saat", fill: "ikincil-yazi" });
    yazi.textContent = dakikaSaat(dk + gb).replace(":", ".");
    sahne.append(yazi);
  }
  sahne.append(svg("path", { d: `M0 ${zemin + 48}H${en}`, stroke: "ikincil", "stroke-width": 3, "stroke-dasharray": "26 20" }));

  // Oturum sürüyorsa "şimdi" bayrağı
  const suren = gunOturumlari.find((o) => o.suruyor);
  if (suren && d.parcalar.length) {
    const sonDk = Math.max(...d.parcalar.map((p) => p.bit_dk));
    const bx = x(sonDk) + 2;
    const yazi = svg("text", { x: bx + 42, y: 83, "text-anchor": "middle", class: "sokak-bayrak", fill: "isaret-yazi" });
    yazi.textContent = dakikaSaat(sonDk + gb).replace(":", ".");
    sahne.append(svg("path", { d: `M${bx} 60V${zemin + 6}`, stroke: "isaret", "stroke-width": 4 }), svg("path", { d: `M${bx} 60h72q10 0 10 10v14q0 10 -10 10h-72z`, fill: "isaret" }), yazi);
  }
  kutu.replaceChildren(sahne);
}

// ---------- Gün: liste ----------

// Arka arkaya gelen aynı uygulama + ders tek satırda toplanır
function oturumlariGrupla(oturumlar) {
  const gruplar = [];
  for (const o of [...oturumlar].sort((a, b) => a.baslangic.localeCompare(b.baslangic))) {
    const mola = o.kaynak === "bosta";          // Bilgisayar başında olunmayan süre
    const ad = mola ? "Mola" : o.gorunen_ad || o.uygulama || KAYNAK_ADI[o.kaynak] || "";
    const son = gruplar[gruplar.length - 1];
    const ayni = son && son.ad === ad && son.hukum === o.etkin_hukum && son.proje === o.proje && son.kaynak === o.kaynak
      && new Date(o.baslangic) - new Date(son.bitis) <= 120000;
    if (ayni) {
      son.bitis = o.bitis;
      son.sure += o.sure_sn;
      son.suruyor = o.suruyor;
      son.uyeler.push(o);
    } else {
      gruplar.push({ no: o.id, mola, ad, hukum: o.etkin_hukum, proje: o.proje, kaynak: o.kaynak, baslangic: o.baslangic, bitis: o.bitis, sure: o.sure_sn, suruyor: o.suruyor, uyeler: [o] });
    }
  }
  return gruplar;
}

function gunSatiri({ no, saat, renk, ad, ek, sure, uyeler, dugmeler }) {
  const satir = el("div", "gun-satir");
  const ac = el(uyeler ? "button" : "div", "gun-satir-ana");
  const adlar = el("span", "gun-adlar sigarsa");
  adlar.append(el("span", "gun-ad", ad));
  if (ek) adlar.append(el("span", "gun-ek", ek));
  adlar.title = ek ? `${ad} (${ek})` : ad;
  ac.append(el("span", "gun-saat", saat), el("i", `gun-renk ${renk}`), adlar);
  satir.append(ac);
  if (dugmeler) satir.append(dugmeler);
  satir.append(el("span", "gun-sure", sure));
  if (uyeler) {
    ac.type = "button";
    const acik = acikOturumlar.has(no);
    ac.setAttribute("aria-expanded", String(acik));
    ac.title = "Düzeltmek ya da ders eklemek için tıkla";
    ac.addEventListener("click", () => {
      if (!acikOturumlar.delete(no)) acikOturumlar.add(no);
      gunListesiniCiz();
    });
    if (acik) {
      const ayrinti = el("div", "gun-ayrinti");
      ayrinti.append(...uyeler.map(oturumSatiri));
      satir.append(ayrinti);
    }
  }
  return satir;
}

function kararDugmeleri(grup) {
  const kutu = el("span", "gun-karar");
  for (const [hukum, ad, sinif] of [["ders", "Çalışmaydı", "sari"], ["ders_degil", "Değildi", "mercan"]]) {
    const dugme = el("button", `kucuk-dugme ${sinif}`, ad);
    dugme.type = "button";
    dugme.addEventListener("click", async () => {
      for (const d of kutu.children) d.disabled = true;
      try {
        for (const o of grup.uyeler) await apiGonder(`/api/oturumlar/${o.id}/duzelt`, "POST", { hukum, ogren: false, kelime: null, site_ogren: false });
      } catch {
        kararBildir("Kaydedilemedi, tekrar dener misin?");
        for (const d of kutu.children) d.disabled = false;
      }
      await hepsiniYenile(true);   // Bir kısmı kaydedilmiş olabilir
    });
    kutu.append(dugme);
  }
  return kutu;
}

function gunListesiniCiz() {
  const kutu = $("gun-listesi");
  const gun = $("tarih").value;
  if (gun !== listeGunu) {
    listeGunu = gun;
    acikOturumlar.clear();
  }
  const gruplar = oturumlariGrupla(gunOturumlari);
  // Eşik: 3 dakika; yine de çok satır varsa en uzunlar kalır
  const sureler = gruplar.map((g) => g.sure).sort((a, b) => b - a);
  const esik = Math.max(KISA_GECIS_SN, sureler[LISTE_EN_COK - 1] || 0);
  const uzunlar = gruplar.filter((g) => g.sure >= esik || g.suruyor);
  const kisalar = gruplar.filter((g) => !uzunlar.includes(g));

  const satirlar = uzunlar.map((g) => ({
    an: g.baslangic,
    satir: gunSatiri({
      no: g.no,
      saat: `${saatYaz(g.baslangic)}-${g.suruyor ? "şimdi" : saatYaz(g.bitis)}`,
      renk: g.mola ? "mola" : g.hukum,
      ad: g.ad,
      ek: [g.proje, g.kaynak === "tablet" ? "tablet" : g.kaynak === "telefon" ? "telefon" : "", g.hukum === "belirsiz" ? "karar senin" : ""].filter(Boolean).join(", "),
      sure: sureBicimi(g.sure),
      uyeler: g.uyeler,
      dugmeler: g.hukum === "belirsiz" ? kararDugmeleri(g) : null,
    }),
  }));
  satirlar.sort((a, b) => b.an.localeCompare(a.an));
  kutu.replaceChildren(...satirlar.map((s) => s.satir));

  if (kisalar.length) {
    kutu.append(gunSatiri({
      no: "kisalar",
      saat: "Gün içinde",
      renk: "arti",
      ad: `${kisalar.length} kısa geçiş`,
      sure: sureBicimi(kisalar.reduce((t, g) => t + g.sure, 0)),
      uyeler: kisalar.flatMap((g) => g.uyeler),
    }));
  }
  if (!kutu.children.length) kutu.append(el("p", "gun-bos", gun === bugunMetni() ? "Bugün henüz kayıt yok." : "Bu gün için kayıt yok."));
  gunDersleriniCiz();
}

// Oran çubuklu kısa liste (dersler). ogeler: [{ ad, sure_sn }]
function dersCubuklari(kutu, ogeler) {
  const enUzun = Math.max(1, ...ogeler.map((o) => o.sure_sn));
  kutu.replaceChildren(...ogeler.map((o) => {
    const satir = el("div", "ders-cubuk");
    const dolgu = el("i");
    dolgu.style.width = `${Math.max(3, (o.sure_sn / enUzun) * 100)}%`;
    const ray = el("div", "ders-ray");
    ray.append(dolgu);
    satir.append(el("span", "", o.ad), el("strong", "", sureBicimi(o.sure_sn)), ray);
    return satir;
  }));
}

// En uzun 4 ders; kalanlar ve etiketsizler "Diğer"de toplanır
function dersleriTopla(ogeler) {
  const adli = ogeler.filter((o) => o.ad && o.ad !== "Etiketsiz").sort((a, b) => b.sure_sn - a.sure_sn);
  const diger = ogeler.reduce((t, o) => t + o.sure_sn, 0) - adli.slice(0, 4).reduce((t, o) => t + o.sure_sn, 0);
  return diger >= 60 ? [...adli.slice(0, 4), { ad: "Diğer", sure_sn: diger }] : adli.slice(0, 4);
}

// Oturum süreleri burada toplanmaz: güne kırpma ve bilgisayar + tablet çakışması sunucuda hesaplanır.
async function gunDersleriniCiz() {
  const gun = $("tarih").value;
  let dokum;
  try {
    dokum = await api(`/api/dokum?baslangic=${gun}&bitis=${gun}&gruplama=proje`);
  } catch { return; }
  if (gun !== $("tarih").value) return;
  const ogeler = dersleriTopla(dokum.uygulamalar);
  $("gun-dersler-baslik").hidden = !ogeler.length;
  dersCubuklari($("gun-dersler"), ogeler);
}

// uygulama.js iki yanıttan biri gelince çağırır
function gunuCiz({ cizelge, oturumlar }) {
  if (cizelge) gunCizelgesi = cizelge;
  if (oturumlar) gunOturumlari = oturumlar;
  const tarih = $("tarih").value;
  const gun = new Date(`${tarih}T12:00:00`);
  const buYil = tarih.slice(0, 4) === bugunMetni().slice(0, 4);
  $("gecmis-tarih").textContent = gun.toLocaleDateString("tr-TR", { day: "numeric", month: "long", weekday: "long", ...(buYil ? {} : { year: "numeric" }) });
  $("sonraki-gun").disabled = tarih >= bugunMetni();
  if (cizelge) $("gecmis-toplam").textContent = sureBicimi(Math.round((cizelge.toplam_sn.ders || 0) / 60) * 60 || 0);
  if ($("gecmis-gun").hidden) return;
  gunSokaginiCiz();
  gunListesiniCiz();
}

// ---------- Genel: 12 aylık apartman ----------

function apartmaniCiz(veri) {
  const kutu = $("genel-apartman");
  if (!kutu.clientWidth) return;
  const birim = parseFloat(getComputedStyle(document.documentElement).fontSize) / 16;
  const en = Math.round(kutu.clientWidth / birim);
  const hafta = Math.ceil(veri.gunler.length / 7);
  const gorunen = Math.min(hafta, Math.max(12, Math.floor((en - 40) / 21)));    // Dar ekranda son haftalar
  const gunler = veri.gunler.slice((hafta - gorunen) * 7);
  const adim = (en - 36) / gorunen;
  const pen = Math.min(17, adim - 5);
  const sahne = svg("svg", { viewBox: `0 0 ${en} 262`, role: "img" });
  sahne.setAttribute("aria-label", "Son 12 ay: her sütun bir hafta, her pencere bir gün");
  for (const [oran, g] of [[.07, 62], [.29, 34], [.51, 84], [.71, 38]]) {
    sahne.append(svg("rect", { x: en * oran, y: 2, width: g, height: 28, fill: "bina-1" }), svg("rect", { x: en * oran - 7, y: 2, width: 7, height: 28, fill: "bina-kenar" }));
  }
  sahne.append(svg("rect", { x: 0, y: 36, width: en, height: 196, fill: "bina-1" }), svg("rect", { x: 0, y: 36, width: 9, height: 196, fill: "bina-kenar" }),
    svg("rect", { x: -8, y: 26, width: en + 16, height: 12, fill: "bina-kenar" }), svg("rect", { x: -8, y: 230, width: en + 16, height: 7, fill: "yer-cizgi" }));

  let oncekiAy = "";
  let sonYaziX = -99;
  gunler.forEach((g, i) => {
    const x = 20 + Math.floor(i / 7) * adim;
    const y = 50 + (i % 7) * 25;
    if (g.gelecek) {
      sahne.append(svg("rect", { x, y, width: pen, height: 18, rx: 2, fill: "none", stroke: "ikincil", "stroke-width": 1.5 }));
      return;
    }
    const pencere = svg("rect", { x, y, width: pen, height: 18, rx: 2, fill: `isik${g.seviye}`, class: "pencere" });
    const baslik = svg("title");
    const [, ay, gun] = g.tarih.split("-");
    baslik.textContent = `${Number(gun)} ${TABELA_AYLARI[ay - 1]}: ${g.ders_sn ? sureBicimi(g.ders_sn) : "kayıt yok"}`;
    pencere.append(baslik);
    pencere.addEventListener("click", () => gunuIncele(g.tarih));
    sahne.append(pencere);
    if (i % 7 === 0 && ay !== oncekiAy && x - sonYaziX > 44) {
      const yazi = svg("text", { x, y: 257, class: "sokak-saat", fill: "ikincil-yazi" });
      yazi.textContent = TABELA_AYLARI[ay - 1];
      sahne.append(yazi);
      sonYaziX = x;
    }
    if (i % 7 === 0) oncekiAy = ay;
  });
  kutu.replaceChildren(sahne);
}

// "geçen haftanın 1 sa 20 dk önünde": iki hafta aynı güne kadar karşılaştırılır,
// yoksa çarşamba günü bakınca hep gerideymişsin gibi görünür.
function haftaOzetiniCiz(veri) {
  const bugun = bugunTarihi();
  const haftaninGunu = (bugun.getDay() + 6) % 7;
  const gunler = new Map(veri.gunler.map((g) => [g.tarih, g.ders_sn]));
  const topla = (geri) => {
    let t = 0;
    for (let i = 0; i <= haftaninGunu; i++) {
      const g = new Date(bugun);
      g.setDate(bugun.getDate() - haftaninGunu + i - geri);
      t += gunler.get(tarihMetni(g)) || 0;
    }
    return t;
  };
  const bu = topla(0);
  const fark = bu - topla(7);
  $("genel-hafta-sure").textContent = sureBicimi(bu);
  $("genel-hafta-fark").textContent = Math.abs(fark) < 300 ? "geçen haftayla aynı" : `geçen haftanın ${sureBicimi(Math.abs(fark))} ${fark > 0 ? "önünde" : "gerisinde"}`;
  $("genel-hafta-fark").title = "İki hafta aynı güne kadar karşılaştırılır.";
}

// ---------- Genel: verimli saatler ve dersler ----------

function saatBinalariniCiz(v) {
  const kutu = $("genel-saatler");
  if (!kutu.clientWidth) return;
  const dolu = v.saatler.filter((s) => s.ders_sn > 0).map((s) => s.saat);
  if (!dolu.length) {
    $("genel-saat-baslik").textContent = "Verimli saatlerin birkaç gün sonra görünür";
    kutu.replaceChildren();
    return;
  }
  // Yan yana en verimli iki saat başlıkta söylenir
  let enIyi = 0;
  for (let s = 0; s < 23; s++) {
    if (v.saatler[s].ders_sn + v.saatler[s + 1].ders_sn > v.saatler[enIyi].ders_sn + v.saatler[enIyi + 1].ders_sn) enIyi = s;
  }
  $("genel-saat-baslik").textContent = `En verimli saatlerin ${enIyi} ile ${enIyi + 2} arası`;

  let bas = Math.max(0, Math.min(dolu[0], 23) - 1);
  const son = Math.min(23, Math.max(dolu[dolu.length - 1], bas + 11));
  if (son - bas < 11) bas = Math.max(0, son - 11);
  const adet = son - bas + 1;
  const birim = parseFloat(getComputedStyle(document.documentElement).fontSize) / 16;
  const en = Math.round(kutu.clientWidth / birim);
  const adim = en / adet;
  const sahne = svg("svg", { viewBox: `0 0 ${en} 250`, role: "img" });
  sahne.setAttribute("aria-label", `Son ${v.gun_sayisi} günün saatlere dağılımı`);
  for (let i = 0; i < adet; i++) {
    const s = v.saatler[bas + i];
    const parlak = s.saat === enIyi || s.saat === enIyi + 1;
    const boy = 14 + s.oran * 176;
    const x = i * adim;
    const genis = adim - 6;
    const bina = svg("g");
    const baslik = svg("title");
    baslik.textContent = `${ikiHane(s.saat)}.00-${ikiHane(s.saat + 1)}.00: ${s.ders_sn ? sureBicimi(s.ders_sn) : "kayıt yok"}`;
    bina.append(baslik, svg("rect", { x, y: 216 - boy, width: genis, height: boy, fill: parlak ? "isik3" : "yer-cizgi" }), svg("rect", { x, y: 216 - boy, width: 6, height: boy, fill: parlak ? "isik2" : "ikincil" }));
    for (let y = 216 - boy + 12; y < 200; y += 20) {
      for (const k of [.38, .68]) bina.append(svg("rect", { x: x + genis * k, y, width: 7, height: 10, fill: parlak ? "koyu:isik2" : "bina-1" }));
    }
    sahne.append(bina);
    if ((bas + i) % 2 === 0) {
      const yazi = svg("text", { x: x + genis / 2, y: 243, "text-anchor": "middle", class: "sokak-saat", fill: "yazi" });
      yazi.textContent = ikiHane(s.saat);
      sahne.append(yazi);
    }
  }
  sahne.append(svg("rect", { x: 0, y: 216, width: en, height: 5, fill: "ikincil" }));
  kutu.replaceChildren(sahne);
}

async function geneliYenile() {
  if ($("gecmis-genel").hidden || aktifSayfa !== "oturumlar") return;
  if (sehirVerisi) {
    apartmaniCiz(sehirVerisi);
    haftaOzetiniCiz(sehirVerisi);
  }
  const [ilk, son] = aralikTarihleri("hafta");
  const [saatler, dersler] = await Promise.all([api("/api/verimli-saatler?gun=30"), api(`/api/dokum?baslangic=${ilk}&bitis=${son}&gruplama=proje`)]);
  saatBinalariniCiz(saatler);
  const ogeler = dersleriTopla(dersler.uygulamalar);
  $("genel-ders-baslik").textContent = ogeler.length && ogeler[0].ad !== "Diğer" ? `Bu hafta en çok ${ogeler[0].ad}` : ogeler.length ? "Bu hafta" : "Bu hafta henüz kayıt yok";
  dersCubuklari($("genel-dersler"), ogeler);
}

// ---------- Görünüm değiştirme ve olay bağlamaları ----------

function gecmisGorunumu(ad) {
  for (const g of ["gun", "genel"]) {
    $(`gecmis-${g}`).hidden = g !== ad;
    $(`gecmis-${g}-baslik`).hidden = g !== ad;
    $(`gecis-${g}`).setAttribute("aria-pressed", String(g === ad));
  }
  if (aktifSayfa !== "oturumlar") return;
  if (ad === "gun") gunuCiz({});
  else geneliYenile().catch(() => {});
}

function gecmisKur() {
  $("gecis-gun").addEventListener("click", () => gecmisGorunumu("gun"));
  $("gecis-genel").addEventListener("click", () => gecmisGorunumu("genel"));
  // Tarih yazısına tıklayınca tarayıcının takvimi açılır
  $("gecmis-tarih").addEventListener("click", () => {
    try { $("tarih").showPicker(); } catch { $("tarih").focus(); }
  });
  $("tarih").max = bugunMetni();
  $("gecmis-paylas").addEventListener("click", () => {
    const genel = !$("gecmis-genel").hidden;
    paylasimTuru = genel ? "haftalik" : "gunluk";
    paylasimTarihi = genel ? bugunMetni() : $("tarih").value;
    kutuyuAc("paylas-kutu");
    if (!$("paylas-kutu").hidden) paylasimiCiz();
  });
  $("defter-ac").addEventListener("click", () => {
    $("manuel-tarih").value = $("tarih").value;
    kutuyuAc("manuel-calisma-kart");
    if (!$("manuel-calisma-kart").hidden) $("manuel-sure").focus();
  });
  window.addEventListener("resize", () => {
    if (aktifSayfa !== "oturumlar") return;
    if ($("gecmis-genel").hidden) gunSokaginiCiz();
    else geneliYenile().catch(() => {});
  });
}
