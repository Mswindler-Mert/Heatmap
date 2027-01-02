// Gece şehri çizimleri: gökyüzü, uzak binalar, kapı önündeki pencere karakterleri.
//
// Bu dosya yalnızca fonksiyon TANIMLAR; sayfaya bağlama işini en son yüklenen uygulama.js yapar.
// Renkler temadan gelir: svg() içine "isik3" yazınca CSS'teki --isik3 değişkeni kullanılır.
// Böylece tema değişince şehir de kendiliğinden renk değiştirir.

const SVG_ADRESI = "http://www.w3.org/2000/svg";
const RENK_OZELLIKLERI = new Set(["fill", "stroke"]);

// svg("rect", { x: 0, fill: "bina-1" }, altEleman...) -> SVG elemanı
function svg(etiket, ozellikler = {}, ...cocuklar) {
  const e = document.createElementNS(SVG_ADRESI, etiket);
  for (const [ad, deger] of Object.entries(ozellikler)) {
    if (deger === undefined || deger === null) continue;
    if (RENK_OZELLIKLERI.has(ad) && deger !== "none") {
      // "koyu:isaret" -> işaret renginin koyu tonu (karakterlerin gölgeli yerleri)
      const koyu = String(deger).startsWith("koyu:");
      const degisken = `var(--${koyu ? deger.slice(5) : deger})`;
      e.style.setProperty(ad, koyu ? `color-mix(in srgb, ${degisken} 68%, black)` : degisken);
    } else {
      e.setAttribute(ad, String(deger));
    }
  }
  e.append(...cocuklar.filter(Boolean));
  return e;
}

// Tohumlu rastgele sayı: her açılışta aynı gökyüzü, aynı silüet çizilsin
function tohumluRastgele(tohum) {
  let a = tohum;
  return () => {
    a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

const hareketAzMi = () => window.matchMedia("(prefers-reduced-motion: reduce)").matches;

// ---------- Her sayfanın arkasındaki sabit gökyüzü ----------

function gokyuzunuCiz() {
  const kutu = document.getElementById("gokyuzu");
  const r = tohumluRastgele(7);

  const yildizlar = svg("svg", { viewBox: "0 0 1360 860", preserveAspectRatio: "xMidYMin slice", class: "gok-katman" });
  for (let i = 0; i < 46; i++) {
    yildizlar.append(svg("circle", { cx: Math.round(r() * 1360), cy: Math.round(80 + r() * 330), r: [1.6, 2, 2.6][Math.floor(r() * 3)], fill: "yildiz" }));
  }

  // Silüetler pencere enine göre esner; düz kenarlı olduğu için bozulmaz
  const silueti = (enAz, enCok, renk) => {
    let yol = "M-10 860";
    let x = -10;
    while (x < 1370) {
      const y = Math.round(enAz + r() * (enCok - enAz));
      const genislik = Math.round(36 + r() * 60);
      yol += `V${y}H${x + genislik}`;
      x += genislik;
    }
    return svg("path", { d: `${yol}V860Z`, fill: renk });
  };
  const binalar = svg("svg", { viewBox: "0 0 1360 860", preserveAspectRatio: "none", class: "gok-katman" },
    silueti(360, 560, "siluet-1"), silueti(490, 640, "siluet-2"));

  kutu.replaceChildren(yildizlar, binalar);
}

// ---------- Pencere karakterleri (karar bekleyen sekmeler) ----------

const KARAKTER_RENKLERI = ["isaret", "tente-krem", "mavi", "isik3", "turkuaz"];
const AGIZLAR = {
  duz: { d: "M-12-74h24", "stroke-width": 6 },
  uzgun: { d: "M-14-72q14-12 28 0", "stroke-width": 6 },
  mutlu: { d: "M-16-84q16 18 32 0", "stroke-width": 7 },
};

// Ayakları (x, y) noktasına basan, iki ayaklı küçük bir pencere çizer
function karakter(x, y, olcek, renk, agiz, kol = false) {
  const koyu = `koyu:${renk}`;
  const yuz = "murekkep";
  const govde = svg("g", { class: "karakter-govde" },
    kol ? svg("path", { d: "M-60-92L-104-128", stroke: koyu, "stroke-width": 16, "stroke-linecap": "round" }) : null,
    svg("path", { d: "M-26-46V-4M26-46V-4", stroke: koyu, "stroke-width": 15, "stroke-linecap": "round" }),
    svg("path", { d: "M-34-2h20M18-2h20", stroke: "yer", "stroke-width": 13, "stroke-linecap": "round" }),
    svg("rect", { x: -66, y: -172, width: 132, height: 130, rx: 20, fill: renk }),
    svg("path", { d: "M-66-138v-14a20 20 0 0 1 20-20h92a20 20 0 0 1 20 20v14z", fill: koyu }),
    svg("circle", { cx: -46, cy: -155, r: 5, fill: "isik4" }),
    svg("circle", { cx: -30, cy: -155, r: 5, fill: "isik4" }),
    svg("circle", { cx: -22, cy: -108, r: 8, fill: yuz }),
    svg("circle", { cx: 22, cy: -108, r: 8, fill: yuz }),
    svg("path", { ...AGIZLAR[agiz], stroke: yuz, fill: "none", "stroke-linecap": "round" }),
  );
  return svg("g", { transform: `translate(${x} ${y}) scale(${olcek})` },
    svg("ellipse", { cx: 0, cy: 4, rx: 62, ry: 9, fill: "yer", opacity: ".75" }), govde);
}

// Apartman kapısı sahnesi. durum: { kapali, sirada: [{ renk, agiz }], kalabalik }
function kapiSahnesi({ kapali = false, sirada = [], kalabalik = 0 }) {
  const s = svg("svg", { viewBox: "0 0 740 860", preserveAspectRatio: "xMinYMax meet", class: "kapi-sahnesi", "aria-hidden": "true" });
  const pencere = (x, y, isik) => svg("rect", { x, y, width: 58, height: 76, rx: 3, fill: `isik${isik}` });
  const ISIKLAR = [[0, 4, 2], [2, 3, 3], [0, 2, 4]];

  s.append(svg("rect", { x: -400, width: 718, height: 760, fill: "bina-1" }), svg("rect", { x: 318, width: 18, height: 760, fill: "bina-kenar" }));
  ISIKLAR.forEach((satir, i) => satir.forEach((isik, j) => {
    const x = 36 + j * 92;
    const y = 96 + i * 104;
    s.append(pencere(x, y, kapali ? 4 : isik));
    if (!kapali) return;
    // Kapı kapandı: herkes penceresinden bakıyor
    const renk = KARAKTER_RENKLERI[(i * 3 + j) % KARAKTER_RENKLERI.length];
    s.append(svg("svg", { x, y, width: 58, height: 76, viewBox: "0 0 58 76" },
      svg("g", { transform: "translate(29 92) scale(.34)" },
        svg("rect", { x: -66, y: -172, width: 132, height: 190, rx: 20, fill: renk }),
        svg("path", { d: "M-66-138v-14a20 20 0 0 1 20-20h92a20 20 0 0 1 20 20v14z", fill: `koyu:${renk}` }),
        svg("circle", { cx: -22, cy: -108, r: 9, fill: "murekkep" }), svg("circle", { cx: 22, cy: -108, r: 9, fill: "murekkep" }),
        svg("path", { ...AGIZLAR.mutlu, stroke: "murekkep", fill: "none", "stroke-linecap": "round" }))));
  }));

  // Tente
  s.append(svg("path", { d: "M-400 408h744l22 40h-766z", fill: "tente-1" }), svg("path", { d: "M-400 448h766v12h-766z", fill: "koyu:tente-1" }));
  [28, 104, 180, 256].forEach((x, i) => s.append(svg("path", { d: `M${x} 408h38l${6 + i * 4} 40h-38z`, fill: "tente-krem" })));

  // Yer, kapı ve zil
  s.append(svg("rect", { x: -400, y: 760, width: 2600, height: 120, fill: "yer" }), svg("rect", { x: -400, y: 760, width: 2600, height: 7, fill: "yer-cizgi" }));
  s.append(svg("rect", { x: 70, y: 486, width: 176, height: 274, fill: "bina-kenar" }));
  if (kapali) {
    s.append(
      svg("rect", { x: 84, y: 500, width: 148, height: 260, fill: "koyu:isik1" }),
      svg("rect", { x: 104, y: 520, width: 108, height: 84, rx: 4, fill: "isik2" }),
      svg("path", { d: "M158 520v84M104 562h108", stroke: "koyu:isik1", "stroke-width": 5 }),
      svg("rect", { x: 100, y: 630, width: 116, height: 112, rx: 4, fill: "isik1", opacity: ".5" }),
      svg("circle", { cx: 214, cy: 620, r: 7, fill: "isik3" }));
  } else {
    s.append(
      svg("rect", { x: 84, y: 500, width: 148, height: 260, fill: "isik3" }),
      svg("path", { d: "M84 767h148l70 50H14z", fill: "isik3", opacity: ".4" }),
      svg("path", { d: "M232 500L176 520V780L232 760Z", fill: "koyu:isik1" }),
      svg("path", { d: "M222 520l-34 12v84l34-6z", fill: "isik4" }),
      svg("circle", { cx: 188, cy: 660, r: 6, fill: "isik3" }));
  }
  s.append(svg("rect", { x: 266, y: 560, width: 38, height: 66, rx: 6, fill: "soluk" }));
  for (let i = 0; i < 6; i++) {
    s.append(svg("circle", { cx: 278 + (i % 2) * 14, cy: 576 + Math.floor(i / 2) * 17, r: 4.5, fill: i ? "gok" : "isaret" }));
  }

  // Sokak lambası (kapı kapanınca söner, ay çıkar)
  s.append(svg("path", { d: "M612 760V360q0-26-26-26h-26", stroke: "bina-3", "stroke-width": 10, fill: "none" }),
    svg("path", { d: "M534 330h46l10 22h-66z", fill: "bina-3" }));
  if (kapali) {
    s.append(ayCiz(557, 196, 58, 1), svg("ellipse", { cx: 557, cy: 352, rx: 28, ry: 8, fill: "ikincil" }));
  } else {
    s.append(svg("path", { d: "M526 352h62l70 408H440z", fill: "isik3", opacity: ".14" }), svg("ellipse", { cx: 557, cy: 352, rx: 28, ry: 8, fill: "ay" }));
  }

  // Arkadaki kalabalık (toplu onayda), sonra sıradakiler; en öndeki kapının dibinde
  const r = tohumluRastgele(11);
  const agizSec = () => ["duz", "uzgun", "duz", "mutlu"][Math.floor(r() * 4)];
  for (let i = 0; i < Math.min(4, kalabalik); i++) s.append(karakter(478 + i * 62, 772, .66, KARAKTER_RENKLERI[(i * 2 + 2) % 5], agizSec()));
  for (let i = 0; i < Math.min(5, kalabalik - 4); i++) s.append(karakter(462 + i * 58, 790, .56, KARAKTER_RENKLERI[(i * 2 + 1) % 5], agizSec()));
  const YERLER = [[376, 776, 1.12], [512, 772, .86], [612, 770, .74]];
  sirada.slice(0, 3).map((k, i) => {
    const [x, y, olcek] = YERLER[i];
    const g = karakter(x, y, olcek, k.renk, k.agiz, i === 0);
    if (i === 0) g.classList.add("karakter-ondeki");
    return g;
  }).reverse().forEach((g) => s.append(g));
  return s;
}

// ---------- Ay: doluluk oranı günlük hedefin yüzdesidir ----------

function ayCiz(x, y, r, oran) {
  const dolu = Math.max(0, Math.min(1, oran));
  const ay = svg("g", { class: "ay" });
  ay.append(svg("circle", { cx: x, cy: y, r, fill: dolu >= 1 ? "ay" : "ay-golge" }));
  const kraterler = [[34, -38, 15], [52, 18, 10], [14, 44, 19], [4, -8, 8], [-46, -28, 12], [-38, 26, 16], [-68, 4, 6]]
    .map(([kx, ky, kr]) => svg("circle", { cx: x + kx * r / 92, cy: y + ky * r / 92, r: kr * r / 92, fill: "ay-krater" }));
  if (dolu >= 1) {
    ay.append(...kraterler);
  } else if (dolu > 0.01) {
    // Aydınlık taraf sağda: sağ yarım daire + ortadaki elips (yarımdan azsa içeri, çoksa dışarı)
    const ic = r * Math.abs(1 - 2 * dolu);
    const yol = `M${x} ${y - r}A${r} ${r} 0 0 1 ${x} ${y + r}A${ic} ${r} 0 0 ${dolu < .5 ? 0 : 1} ${x} ${y - r}Z`;
    const kirpma = svg("clipPath", { id: "ay-aydinlik" }, svg("path", { d: yol }));
    ay.append(kirpma, svg("path", { d: yol, fill: "ay" }), svg("g", { "clip-path": "url(#ay-aydinlik)" }, ...kraterler));
  }
  return ay;
}

// ---------- Sokak: 12 bina = son 12 ay, her pencere bir gün ----------

const TABELA_AYLARI = ["Oca", "Şub", "Mar", "Nis", "May", "Haz", "Tem", "Ağu", "Eyl", "Eki", "Kas", "Ara"];
const SAHNE_BOYU = 860;            // Çizim birimi; yatay genişlik pencereye göre hesaplanır
const BINA_ENI = 96;
const KAT_BOYU = 27;
const ZEMIN_Y = 742;

// Bitmiş ayların çatıları (sırayla değişir). tepe: çatının oturduğu y
function catiCiz(tur, tepe, renk) {
  const g = svg("g");
  if (tur === 0) {          // Su deposu
    g.append(svg("path", { d: `M56 ${tepe}v-14h-4v-24h30v24h-4v14`, fill: renk }), svg("path", { d: `M48 ${tepe - 36}l19-13 19 13z`, fill: "bina-kenar" }));
  } else if (tur === 1) {   // Üçgen çatı
    g.append(svg("path", { d: `M-2 ${tepe + 1}L48 ${tepe - 34}L98 ${tepe + 1}z`, fill: renk }));
  } else if (tur === 2) {   // Anten
    g.append(svg("path", { d: `M48 ${tepe}v-58M38 ${tepe - 50}h20M34 ${tepe - 40}h28`, stroke: renk, "stroke-width": 4 }), svg("circle", { cx: 48, cy: tepe - 60, r: 4, fill: "isaret" }));
  } else if (tur === 3) {   // Çatı katı
    g.append(svg("rect", { x: 20, y: tepe - 16, width: 58, height: 17, fill: renk }));
  } else {                  // Kubbe
    g.append(svg("path", { d: `M10 ${tepe + 1}a38 34 0 0 1 76 0z`, fill: renk }));
  }
  return g;
}

// ay: { ad, no, gunler: [{ tarih, seviye, gelecek, bugun, aciklama }] } -> { eleman, bugunYeri }
function binaCiz(ay, sira, gunSecilince) {
  const renk = `bina-${(sira % 3) + 1}`;
  const bitmis = !ay.gunler.some((g) => g.gelecek);
  const gecen = ay.gunler.filter((g) => !g.gelecek).length;
  const toplamKat = Math.ceil(ay.gunler.length / 4);
  const kat = bitmis ? toplamKat : Math.max(1, Math.ceil(gecen / 4));   // İçindeki ay hâlâ inşaat
  const tepe = ZEMIN_Y - 56 - kat * KAT_BOYU;
  const bina = svg("g");
  bina.append(svg("rect", { x: 0, y: tepe, width: BINA_ENI, height: ZEMIN_Y - tepe, fill: renk }), svg("rect", { x: 0, y: tepe, width: 10, height: ZEMIN_Y - tepe, fill: "bina-kenar" }));
  if (bitmis) {
    bina.append(catiCiz(sira % 5, tepe, renk));
  } else {
    const iskele = Math.min(3, toplamKat - kat + 1) * 17 + 2;
    let yol = "";
    for (const x of [12, 36, 61, 86]) yol += `M${x} ${tepe}v-${iskele}`;
    for (let y = 17; y <= iskele; y += 17) yol += `M4 ${tepe - y}h88`;
    bina.append(svg("path", { d: yol, stroke: "yildiz", "stroke-width": 3, opacity: ".75", fill: "none" }));
  }

  let bugunYeri = null;
  ay.gunler.forEach((g, i) => {
    const katNo = Math.floor(i / 4);
    if (katNo >= kat) return;
    const x = 15 + (i % 4) * 18.4;
    const y = ZEMIN_Y - 69 - katNo * KAT_BOYU;
    if (g.gelecek) {
      bina.append(svg("rect", { x, y, width: 13, height: 18, rx: 1.5, fill: "none", stroke: "ikincil", "stroke-width": 1.5 }));
      return;
    }
    const pencere = svg("rect", { x, y, width: 13, height: 18, rx: 1.5, fill: `isik${g.seviye}`, class: g.seviye ? "pencere yanik" : "pencere" });
    pencere.append(svg("title"));
    pencere.firstChild.textContent = g.aciklama;
    pencere.addEventListener("click", () => gunSecilince(g.tarih));
    bina.append(pencere);
    if (g.bugun) {
      bugunYeri = { x: x + 6.5, y };
      pencere.style.setProperty("fill", "var(--isik3)");
      bina.append(
        svg("rect", { x: x - 3, y: y - 3, width: 19, height: 24, rx: 3, fill: "none", stroke: "isaret", "stroke-width": 3, class: "bugun-cerceve" }),
        svg("path", { d: `M${x + 3} ${y + 18}v-5a3.5 3.5 0 0 1 7 0v5z`, fill: "bina-1" }), svg("circle", { cx: x + 6.5, cy: y + 7, r: 2.8, fill: "bina-1" }));
    }
  });

  // Dükkân katı: tente, tabela, kapı
  const tabela = svg("text", { x: 35, y: 735, "text-anchor": "middle", class: "tabela", fill: "isik-yazi" });
  tabela.textContent = ay.ad;
  bina.append(svg("path", { d: "M4 704h88l6 13h-100z", fill: `tente-${(sira % 3) + 1}` }), svg("rect", { x: 12, y: 717, width: 46, height: 25, fill: "tente-krem" }),
    tabela, svg("rect", { x: 66, y: 717, width: 18, height: 25, fill: "yer" }));
  return { eleman: bina, bugunYeri };
}

// Sokağın tamamı. Dönen değer: bugünün penceresinin sahnedeki yeri (baloncuk oraya bakar)
function sokakCiz(kutu, { aylar, oran, gunSecilince }) {
  const birim = parseFloat(getComputedStyle(document.documentElement).fontSize) / 16;
  const en = Math.round(kutu.clientWidth / birim);
  const adet = Math.max(3, Math.min(aylar.length, Math.floor((en - 40) / 88)));
  const gorunen = aylar.slice(-adet);
  const aralik = (en - 64) / adet;
  const olcek = Math.min(1.12, aralik / 108);
  const sahne = svg("svg", { viewBox: `0 0 ${en} ${SAHNE_BOYU}`, class: "sokak", role: "img" });
  sahne.setAttribute("aria-label", `Gece şehri: son ${adet} ay birer bina, her pencere bir gün. Ay, günlük hedefin yüzde ${Math.round(Math.min(1, oran) * 100)} kadarını gösteriyor.`);

  if (en > 1150) {
    if (oran >= 1) {
      sahne.append(svg("g", { class: "ay-hale" }, svg("circle", { cx: en * .616, cy: 206, r: 128, fill: "ay", opacity: ".10" }), svg("circle", { cx: en * .616, cy: 206, r: 110, fill: "ay", opacity: ".14" })));
    }
    sahne.append(ayCiz(en * .616, 206, 92, oran));
  }
  sahne.append(svg("rect", { x: 0, y: ZEMIN_Y, width: en, height: 200, fill: "yer" }));

  let bugunYeri = null;
  gorunen.forEach((ay, i) => {
    const x = 32 + aralik * i + (aralik - BINA_ENI * olcek) / 2;
    const { eleman, bugunYeri: yer } = binaCiz(ay, aylar.length - adet + i, gunSecilince);
    eleman.setAttribute("transform", `translate(${x} ${ZEMIN_Y * (1 - olcek)}) scale(${olcek})`);
    sahne.append(eleman);
    if (yer) bugunYeri = { x: x + yer.x * olcek, y: ZEMIN_Y * (1 - olcek) + yer.y * olcek };
  });

  // Kaldırım ve raylar
  sahne.append(
    svg("rect", { x: 0, y: ZEMIN_Y, width: en, height: 7, fill: "yer-cizgi" }),
    svg("path", { d: `M0 757H${en}`, stroke: "yer-cizgi", "stroke-width": 2 }),
    svg("path", { d: `M0 838H${en}`, stroke: "ikincil", "stroke-width": 3 }),
    svg("path", { d: `M0 845H${en}`, stroke: "ikincil", "stroke-width": 3, "stroke-dasharray": "4 14" }));
  kutu.replaceChildren(sahne);
  return bugunYeri;
}

// Hedef tutunca: ışıklar bugünün penceresinden bütün şehre yayılır
function isiklariYay(kutu, merkez) {
  const sahne = kutu.querySelector("svg");
  const birim = sahne.getBoundingClientRect().width / sahne.viewBox.baseVal.width;
  const sol = sahne.getBoundingClientRect();
  for (const p of kutu.querySelectorAll(".pencere.yanik")) {
    const k = p.getBoundingClientRect();
    const uzaklik = Math.hypot((k.left - sol.left) / birim - merkez.x, (k.top - sol.top) / birim - merkez.y);
    p.style.animationDelay = `${(0.4 + uzaklik / 700).toFixed(2)}s`;
    p.classList.add("yanan");
  }
  sahne.classList.add("kutlama");
}
