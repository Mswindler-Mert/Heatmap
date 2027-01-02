// Bugün sayfası: süre, günlük hedef, seri, son 12 ayın sokağı ve odak paneli.
// Veriyi uygulama.js çeker; buradaki fonksiyonlar yalnızca çizer ve düğmeleri bağlar.

const ODAK_SURELERI = [["25", "25"], ["50", "50"], ["90", "90"], ["ozel", "Başka"], ["acik", "Süresiz"]];
const ODAK_RITIMLERI = [["", "Yok"], ["25_5", "25 dk'da bir"], ["50_10", "50 dk'da bir"]];
const PAYLASIM_TURLERI = [["gunluk", "Bugün"], ["haftalik", "Hafta"], ["yillik", "Yıl"]];
const ODAK_BASKA_DERS = "\u0000baska";   // "Başka" çipinin iç değeri; hiçbir ders adıyla çakışmaz

let sehirVerisi = null;           // Son /api/isi-haritasi yanıtı
let sehirImzasi = "";             // Aynı veri için sokağı boşuna yeniden çizme
let bugunPenceresi = null;        // Bugünün penceresinin sahnedeki yeri
let odakSecimi = { ders: "", sure: "50", ritim: "", ozelDk: 120 };
let paylasimTuru = "gunluk";
let paylasimTarihi = "";          // Boşsa bugün; Geçmiş sayfası seçili günü yazar

// localStorage kapalıysa (özel pencere) sessizce varsayılanla devam et
function hatirla(anahtar, deger) {
  try {
    if (deger === undefined) return localStorage.getItem(anahtar);
    localStorage.setItem(anahtar, deger);
  } catch { /* önemli değil */ }
  return null;
}
const tepkilerAcikMi = () => hatirla("heatmap_tepki") !== "0" && !hareketAzMi();

// 6480 -> "1 sa 48 dk", 45 -> "0 dk" (büyük sayaçta saniye titremesin)
function buyukSure(sn) {
  return sn < 60 ? "0 dk" : sureBicimi(sn);
}

// ---------- Üst bölüm (her saniye) ----------

function bugunuCiz(d) {
  const gun = new Date(`${d.bugun}T12:00:00`);
  $("bugun-baslik").textContent = `Bugün, ${gun.toLocaleDateString("tr-TR", { day: "numeric", month: "long", weekday: "long" })}`;
  $("sayac").textContent = buyukSure(d.bugun_ders_sn);

  const oran = gunlukHedefSn ? d.bugun_ders_sn / gunlukHedefSn : 0;
  const yuzde = Math.round(Math.min(1, oran) * 100);
  const tamam = oran >= 1;
  $("bugun-cubuk").hidden = !gunlukHedefSn;
  $("bugun-dolgu").style.width = `${Math.max(d.bugun_ders_sn ? 4 : 0, yuzde)}%`;
  $("bugun-cubuk").setAttribute("aria-label", `Günlük hedefin yüzde ${yuzde} kadarı doldu`);

  const kalan = Math.max(60, gunlukHedefSn - d.bugun_ders_sn);
  $("hedef-mesaj").textContent = !gunlukHedefSn ? "" : tamam ? "Hedef tuttu, dolunay çıktı"
    : d.bugun_ders_sn < 60 ? "Çalışmaya başlayınca kendisi sayar" : `Hedefe ${sureBicimi(kalan)} kaldı`;
  const odakDugmesi = $("odak-ac");
  odakDugmesi.textContent = tamam ? "Bir tur daha" : "Odak başlat";
  odakDugmesi.className = `buyuk-dugme ${tamam ? "mavi" : "sari"}`;

  sehriCiz(oran);
  buradasinCiz(d, tamam);
}

function buradasinCiz(d, tamam) {
  const kutu = $("buradasin");
  const ad = (d.anlik && (d.anlik.gorunen_ad || d.anlik.uygulama)) || "";
  let ust;
  let alt;
  if (d.duraklatildi) {
    [ust, alt] = ["Takip duraklatıldı", "Devam etmek için tıkla"];
  } else if (d.calisiyor) {
    const dk = Math.floor((d.oturum_suresi_sn || 0) / 60);
    [ust, alt] = [`Buradasın: ${d.proje || "çalışma"}`, dk ? `${ad}, ${sureBicimi(dk * 60)}dır` : ad];
    if (dk) alt = `${ad}, ${dk < 60 ? `${dk} dakikadır` : `${Math.floor(dk / 60)} sa ${dk % 60} dakikadır`}`;
  } else if (d.hukum === "belirsiz") {
    [ust, alt] = ["Emin değilim", `${ad || "Bu pencere"} şimdilik sayılmıyor`];
  } else {
    [ust, alt] = ["Mola", ad ? `${ad} sayılmıyor` : "Sayaç bekliyor"];
  }
  $("buradasin-ust").textContent = ust;
  $("buradasin-alt").textContent = alt;
  kutu.classList.toggle("tamam", tamam);
  kutu.hidden = !bugunPenceresi;
}

function seriyiCiz(z) {
  const gun = z.mevcut_seri || 0;
  $("bugun-seri").hidden = gun < 2;      // Yeni başlayana "0 gün" gösterme
  $("kpi-seri").textContent = `${gun} gün`;
  $("seri-kalkan").hidden = !z.kalkan_hakki;
  $("seri-kalkan-yazi").textContent = `${z.kalkan_hakki} yedek kalkan`;
  $("seri-kalkan").title = "Bir gün boş kalırsa yedek kalkan seriyi korur.";
}

// ---------- "Defterden mi çalıştın?" ----------

let defterAraligi = null;         // Sorulan ara: /api/ekransiz-araliklar'ın bir öğesi

// Yalnızca en son ara sorulur. Cevaplanınca ondan eskiler de sorulmuş sayılır (soru zinciri olmasın).
async function defterSorusunuYenile() {
  if (aktifSayfa !== "ozet") return;
  const { araliklar } = await api("/api/ekransiz-araliklar");
  const ara = araliklar[0];
  defterAraligi = ara && ara.bitis > (hatirla("heatmap_defter") || "") ? ara : null;
  $("defter-soru").hidden = !defterAraligi;
  if (!defterAraligi) return;
  const saat = (iso) => iso.slice(11, 16).replace(":", ".");
  $("defter-soru-yazi").textContent = `${saat(ara.baslangic)} ile ${saat(ara.bitis)} arası ekranda değildin. Defterden mi çalıştın?`;
}

async function defterCevabi(evet) {
  const ara = defterAraligi;
  if (!ara) return;
  const oncekiCevap = hatirla("heatmap_defter") || "";
  $("defter-soru").hidden = true;
  defterAraligi = null;
  hatirla("heatmap_defter", ara.bitis);
  if (!evet) return;
  try {
    const { oturum } = await apiGonder("/api/oturumlar/manuel", "POST",
      { tarih: bugunMetni(), sure_dk: ara.sure_dk, baslangic_saat: ara.baslangic_saat });
    kararBildir(`${sureBicimi(ara.sure_dk * 60)} eklendi`, async () => {
      await apiGonder(`/api/oturumlar/${oturum.id}`, "DELETE");
      hatirla("heatmap_defter", oncekiCevap);
    });
  } catch {
    hatirla("heatmap_defter", oncekiCevap);
    kararBildir("Eklenemedi.");
  }
  hepsiniYenile(true);
}

// ---------- Sokak ve tren ----------

function sehriGuncelle(veri) {
  sehirVerisi = veri;
  sehirImzasi = "";
  if (aktifSayfa === "ozet" && gunlukHedefSn) sehriCiz(sonBugunSn / gunlukHedefSn);
}

// Günleri aylara böler: içinde bulunulan ay en sağda, öncesinde 11 tam ay
function sehirAylari(veri) {
  const bugun = bugunMetni();
  const gunler = new Map(veri.gunler.map((g) => [g.tarih, g]));
  const [yil, ay] = bugun.split("-").map(Number);
  const aylar = [];
  for (let geri = 11; geri >= 0; geri--) {
    const ilk = new Date(yil, ay - 1 - geri, 1, 12);
    const gunSayisi = new Date(ilk.getFullYear(), ilk.getMonth() + 1, 0).getDate();
    const liste = [];
    for (let g = 1; g <= gunSayisi; g++) {
      const tarih = `${ilk.getFullYear()}-${ikiHane(ilk.getMonth() + 1)}-${ikiHane(g)}`;
      const kayit = gunler.get(tarih);
      liste.push({
        tarih,
        seviye: kayit ? kayit.seviye : 0,
        gelecek: tarih > bugun,
        bugun: tarih === bugun,
        aciklama: `${g} ${TABELA_AYLARI[ilk.getMonth()]}: ${kayit && kayit.ders_sn ? sureBicimi(kayit.ders_sn) : "kayıt yok"}`,
      });
    }
    aylar.push({ ad: TABELA_AYLARI[ilk.getMonth()], gunler: liste });
  }
  return aylar;
}

function sehriCiz(oran) {
  const kutu = $("bugun-sehir");
  if (!sehirVerisi || !kutu.clientWidth) return;
  // Ay yüzde 2'lik adımlarla dolar; her saniye bütün sokağı yeniden çizmeyelim
  const imza = [Math.floor(Math.min(1, oran) * 50), kutu.clientWidth, innerHeight, bugunMetni()].join();
  if (imza === sehirImzasi) return;
  sehirImzasi = imza;
  bugunPenceresi = sokakCiz(kutu, { aylar: sehirAylari(sehirVerisi), oran, gunSecilince: gunuIncele });

  // Baloncuk bugünün penceresinin üstünde durur, kuyruğu pencereye iner
  const balon = $("buradasin");
  const en = kutu.querySelector("svg").viewBox.baseVal.width;
  balon.style.setProperty("--pencere-sag", `${(en - bugunPenceresi.x) / 16}rem`);
  balon.style.setProperty("--kuyruk", `${Math.max(2, (bugunPenceresi.y - 446) / 16)}rem`);

  // Hedef bugün ilk kez tuttuysa bir kerelik kutlama
  if (oran >= 1 && hatirla("heatmap_kutlama") !== bugunMetni()) {
    hatirla("heatmap_kutlama", bugunMetni());
    if (tepkilerAcikMi()) isiklariYay(kutu, bugunPenceresi);
  }
}

function treniCiz(gunler) {
  const simdi = bugunMetni();
  $("bugun-tren").replaceChildren(...gunler.map((g) => {
    const satir = el("li");
    const gelecek = g.tarih > simdi;
    const vagon = el("button", `vagon${g.bugun ? " bugun" : ""}${gelecek ? " gelecek" : ""}`);
    vagon.type = "button";
    vagon.disabled = gelecek;
    const oran = gunlukHedefSn ? Math.min(1, g.ders_sn / gunlukHedefSn) : g.ders_sn ? 1 : 0;
    vagon.classList.toggle("tuttu", oran >= 1);
    const dolgu = el("i");
    dolgu.style.width = `${oran * 100}%`;
    const dk = Math.floor(g.ders_sn / 60);
    vagon.append(dolgu, el("span", "", g.gun_adi), el("strong", "", g.bugun ? "bugün" : gelecek ? "" : `${Math.floor(dk / 60)}:${ikiHane(dk % 60)}`));
    vagon.title = gelecek ? "" : `${sureBicimi(g.ders_sn)}, güne bakmak için tıkla`;
    vagon.addEventListener("click", () => gunuIncele(g.tarih));
    satir.append(vagon);
    return satir;
  }));
}

// ---------- Açılan kutular (odak, ders, paylaş) ----------

const ACILAN_KUTULAR = { "odak-panel": "odak-ac", "paylas-kutu": "paylas-ac", "proje-cubuk": "buradasin", "manuel-calisma-kart": "defter-ac" };

function kutuyuAc(acilacak) {
  for (const [kutu, dugme] of Object.entries(ACILAN_KUTULAR)) {
    const acik = kutu === acilacak && $(kutu).hidden;
    $(kutu).hidden = !acik;
    $(dugme).setAttribute("aria-expanded", String(acik));
  }
}

function cipleriCiz(kutuId, secenekler, secili, secince) {
  $(kutuId).replaceChildren(...secenekler.map(([deger, ad]) => {
    const cip = el("button", "cip", ad);
    cip.type = "button";
    cip.setAttribute("aria-pressed", String(deger === secili));
    cip.addEventListener("click", () => secince(deger));
    return cip;
  }));
}

function odakPaneliniCiz() {
  const sec = (alan) => (deger) => {
    odakSecimi[alan] = deger;
    odakPaneliniCiz();
    if (alan === "ders" && deger === ODAK_BASKA_DERS) $("odak-ders-yeni").focus();
    if (alan === "sure" && deger === "ozel") $("odak-ozel-dk").focus();
  };
  const dersler = kayitliProjeEtiketleri.map((ad) => [ad, ad]);
  cipleriCiz("odak-dersler", [...dersler, ["", "Farketmez"], [ODAK_BASKA_DERS, "Başka"]], odakSecimi.ders, sec("ders"));
  cipleriCiz("odak-sureler", ODAK_SURELERI, odakSecimi.sure, sec("sure"));
  cipleriCiz("odak-ritimler", ODAK_RITIMLERI, odakSecimi.ritim, sec("ritim"));
  $("odak-ders-yeni").hidden = odakSecimi.ders !== ODAK_BASKA_DERS;
  $("odak-ozel-dk").hidden = odakSecimi.sure !== "ozel";
}

// Ders listesi değişince çağrılır (uygulama.js); silinmiş ders seçili kalmasın
function odakDersleriniCiz(etiketler) {
  if (odakSecimi.ders && odakSecimi.ders !== ODAK_BASKA_DERS && !etiketler.includes(odakSecimi.ders)) odakSecimi.ders = "";
  if (!$("odak-panel").contains(document.activeElement)) odakPaneliniCiz();
}

function odakBaslat() {
  const baska = odakSecimi.ders === ODAK_BASKA_DERS;
  const proje = baska ? $("odak-ders-yeni").value.trim() : odakSecimi.ders;
  const ozelDk = Math.max(1, Math.min(960, Math.round(Number($("odak-ozel-dk").value)) || 120));
  const govde = { islem: "baslat", tur: odakSecimi.sure === "acik" ? "acik" : "hedefli", proje, ritim: odakSecimi.ritim || null };
  if (govde.tur === "hedefli") govde.hedef_dk = odakSecimi.sure === "ozel" ? ozelDk : Number(odakSecimi.sure);
  hatirla("heatmap_odak_secimi", JSON.stringify({ ders: proje, sure: odakSecimi.sure, ritim: odakSecimi.ritim, ozelDk }));
  kutuyuAc(null);
  odakIslem(govde);
}

// Başka bir uygulamadan (ör. CheckPaper) gelen bağlantı: /#odak=<ders adı>&dk=<dakika>
// Kutu dolu açılır ama KENDİLİĞİNDEN BAŞLAMAZ: bu adresi her web sitesi açabilir.
function odakBaglantisiniOku() {
  const p = new URLSearchParams(location.hash.slice(1));
  const ad = (p.get("odak") || "").trim().slice(0, 120);
  if (!ad) return;
  history.replaceState(null, "", location.pathname);
  const dk = Math.round(Number(p.get("dk")));
  if (dk >= 1 && dk <= 960) {
    const hazir = ODAK_SURELERI.some(([deger]) => deger === String(dk));
    odakSecimi.sure = hazir ? String(dk) : "ozel";
    $("odak-ozel-dk").value = String(dk);
  }
  const kayitli = kayitliProjeEtiketleri.find((e) => e.toLocaleLowerCase("tr") === ad.toLocaleLowerCase("tr"));
  odakSecimi.ders = kayitli || ODAK_BASKA_DERS;
  $("odak-ders-yeni").value = kayitli ? "" : ad;
  sayfaAc("ozet");
  odakPaneliniCiz();
  $("odak-panel").hidden = true;
  kutuyuAc("odak-panel");
}

// ---------- Paylaşım ----------

function paylasimiCiz() {
  const turler = PAYLASIM_TURLERI.map(([tur, ad]) => [tur, tur === "gunluk" && paylasimTarihi && paylasimTarihi !== bugunMetni() ? "Gün" : ad]);
  cipleriCiz("paylas-turler", turler, paylasimTuru, (tur) => {
    paylasimTuru = tur;
    paylasimiCiz();
  });
  $("kart-tur").value = paylasimTuru;
  $("kart-tarih").value = paylasimTarihi || bugunMetni();
  $("paylas-resim").src = `${kartAdresi()}&t=${Date.now()}`;
  $("paylas-indir").href = `${kartAdresi()}&indir=true`;
  $("paylas-kopyala").textContent = "Kopyala";
}

// ---------- Olay bağlamaları (uygulama.js çağırır) ----------

function bugunKur() {
  try {
    const kayitli = JSON.parse(hatirla("heatmap_odak_secimi") || "{}");
    if (typeof kayitli.ders === "string") odakSecimi.ders = kayitli.ders;
    if (ODAK_SURELERI.some(([d]) => d === kayitli.sure)) odakSecimi.sure = kayitli.sure;
    if (ODAK_RITIMLERI.some(([d]) => d === kayitli.ritim)) odakSecimi.ritim = kayitli.ritim;
    if (kayitli.ozelDk) $("odak-ozel-dk").value = String(kayitli.ozelDk);
  } catch { /* bozuk kayıt: varsayılan seçim kalır */ }
  odakPaneliniCiz();

  $("odak-ac").addEventListener("click", () => kutuyuAc("odak-panel"));
  $("defter-evet").addEventListener("click", () => defterCevabi(true));
  $("defter-hayir").addEventListener("click", () => defterCevabi(false));
  $("odak-baslat-dugme").addEventListener("click", odakBaslat);
  $("odak-ders-yeni").addEventListener("keydown", (olay) => { if (olay.key === "Enter") odakBaslat(); });
  $("paylas-ac").addEventListener("click", () => {
    paylasimTarihi = "";
    kutuyuAc("paylas-kutu");
    if (!$("paylas-kutu").hidden) paylasimiCiz();
  });
  $("paylas-kapat").addEventListener("click", () => kutuyuAc(null));
  $("paylas-kopyala").addEventListener("click", async () => {
    await kartiKopyala();
    $("paylas-kopyala").textContent = $("kart-mesaj").textContent.startsWith("Panoya") ? "Kopyalandı" : "Kopyalanamadı";
  });
  // Baloncuk: duraklatılmışsa devam ettirir, değilse ders seçtirir
  $("buradasin").addEventListener("click", () => {
    if (duraklatildi) $("duraklat-dugme").click();
    else kutuyuAc("proje-cubuk");
  });

  // Dışarı tıklayınca ya da Esc ile açık kutu kapanır
  document.addEventListener("pointerdown", (olay) => {
    if (!olay.target.closest(".acilan-kutu, #odak-ac, #paylas-ac, #gecmis-paylas, #defter-ac, #buradasin")) kutuyuAc(null);
  });
  document.addEventListener("keydown", (olay) => { if (olay.key === "Escape") kutuyuAc(null); });
  window.addEventListener("resize", () => { if (sehirVerisi) sehriCiz(gunlukHedefSn ? sonBugunSn / gunlukHedefSn : 0); });

  const tepki = $("sehir-tepkileri");
  tepki.checked = hatirla("heatmap_tepki") !== "0";
  tepki.addEventListener("change", () => hatirla("heatmap_tepki", tepki.checked ? "1" : "0"));

  // Ders listesi gelsin ki bağlantıdaki ad kayıtlı dersle eşleşebilsin
  projeDurumuYenile().catch(() => {}).then(odakBaglantisiniOku);
  window.addEventListener("hashchange", odakBaglantisiniOku);
}
