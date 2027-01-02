// Ayarlar sayfası: beş başlık (Genel, Hedefler, Uygulamalar, Bulut, Gelişmiş) ve kapalı gelen listeler.
// Form tektir: başlık değiştirmek yazılanı silmez, "Ayarları kaydet" hepsini birden kaydeder.

let ayarSekmesi = "genel";

// Kartlar index.html'deki data-sekme'yi, form grupları sunucudan gelen sekmeyi taşır.
function ayarSekmesiAc(ad = ayarSekmesi) {
  ayarSekmesi = ad;
  $("ayar-formu").dataset.acik = ad;
  for (const dugme of document.querySelectorAll("[data-ayar-sekmesi]")) {
    dugme.setAttribute("aria-pressed", String(dugme.dataset.ayarSekmesi === ad));
  }
  for (const parca of document.querySelectorAll("#sayfa-ayarlar [data-sekme]")) {
    parca.hidden = parca.dataset.sekme !== ad;
  }
}

// Uzun listeler kapalı gelir; kapalıyken ilk iki öğesi ve sayısı görünür. Boş liste açık gelir.
function listeCekmecesi(alan) {
  const ogeler = alan.deger || [];
  const cekmece = el("details", "liste-cekmece");
  cekmece.open = !ogeler.length;
  const ilkler = ogeler.slice(0, 2).join(", ");
  const kalan = ogeler.length - 2;
  const ozet = !ogeler.length ? "Liste boş" : kalan > 0 ? `${ilkler} ve ${kalan} tane daha` : ilkler;
  cekmece.append(el("summary", "", ozet));
  return cekmece;
}

// Hata başka başlıktaki bir alandaysa o başlığı açar, yoksa kullanıcı neyin yanlış olduğunu göremez.
function hataliAyariGoster() {
  const alan = document.querySelector("#ayar-formu .ayar-alan.hatali");
  if (!alan) return;
  ayarSekmesiAc(alan.closest("[data-sekme]").dataset.sekme);
  const cekmece = alan.querySelector("details");
  if (cekmece) cekmece.open = true;
  alan.scrollIntoView({ block: "center" });
}

function ayarlariKur() {
  for (const dugme of document.querySelectorAll("[data-ayar-sekmesi]")) {
    dugme.addEventListener("click", () => ayarSekmesiAc(dugme.dataset.ayarSekmesi));
  }
  $("geri-iptal").addEventListener("click", geriYuklemeyiIptalEt);
  ayarSekmesiAc();
}

// ---------- Yedekten geri yükle ----------
// Bir yedek seçilince önce ne olacağı gösterilir; "Evet, geri yükle" ayrı bir adımdır.
// Veritabanı burada değişmez: Heatmap yeniden açılınca uygulanır (bkz. heatmap/geri_yukleme.py).

const YEDEK_TURU_ADI = {
  gunluk: "",
  geri_yukleme_oncesi: "geri yükleme öncesi",
  guncelleme_oncesi: "güncelleme öncesi",
  gocmeden_once: "güncelleme öncesi",
};

const yedekTarihi = (sn) =>
  new Date(sn * 1000).toLocaleDateString("tr-TR", { day: "numeric", month: "long", year: "numeric" });

const saatliTarih = (sn) =>
  new Date(sn * 1000).toLocaleString("tr-TR", { day: "numeric", month: "long", hour: "2-digit", minute: "2-digit" });

// "geri yükleme öncesi" yedeklerinden aynı günde birkaç tane olabilir; onlarda saat de yazar.
const yedekAdi = (y) => (y.tur === "geri_yukleme_oncesi" ? saatliTarih(y.zaman) : yedekTarihi(y.zaman));

const boyutBicimi = (bayt) =>
  bayt < 1024 * 1024
    ? `${Math.max(1, Math.round(bayt / 1024))} KB`
    : `${(bayt / 1024 / 1024).toLocaleString("tr-TR", { maximumFractionDigits: 1 })} MB`;

// api() hata ayrıntısını atar; burada sunucunun açıklaması kullanıcıya gösterilmeli.
async function yedekIstegi(yol, yontem = "GET", govde) {
  const yanit = await fetch(yol, {
    method: yontem,
    headers: { "Content-Type": "application/json", "X-Heatmap": "1" },
    body: govde ? JSON.stringify(govde) : undefined,
  });
  const veri = await yanit.json().catch(() => ({}));
  if (!yanit.ok) throw new Error(typeof veri.detail === "string" ? veri.detail : "İşlem yapılamadı.");
  return veri;
}

function geriMesaji(metin, hata = false) {
  $("geri-mesaj").textContent = metin;
  $("geri-mesaj").hidden = !metin;
  $("geri-mesaj").classList.toggle("hata", hata);
}

async function geriYuklemeyiYenile() {
  const d = await yedekIstegi("/api/yedek");
  $("geri-iptal").hidden = !d.bekleyen;
  if (d.bekleyen) {
    geriMesaji(`${yedekAdi(d.bekleyen)} yedeği sırada. Uygulamak için Heatmap'i kapatıp yeniden aç `
      + "(saat yanındaki simge > Çıkış).");
  } else if (d.sonuc && d.sonuc.tamam) {
    geriMesaji(`${yedekAdi(d.sonuc)} yedeği geri yüklendi. Vazgeçersen "geri yükleme öncesi" yedeğini seç.`);
  } else if (d.sonuc) {
    geriMesaji(`Geri yükleme yapılamadı, verin aynen duruyor. ${d.sonuc.hata}`, true);
  } else {
    geriMesaji("");
  }

  $("geri-ozet").textContent = !d.yedekler.length ? "Yedek yok"
    : `${d.yedekler.length} yedek, en yenisi ${yedekTarihi(d.yedekler[0].zaman)}`;
  $("geri-liste").replaceChildren(...d.yedekler.map(yedekSatiri));
}

function yedekSatiri(yedek) {
  const satir = el("li");
  const dugme = el("button", "geri-satir");
  dugme.type = "button";
  dugme.setAttribute("aria-expanded", "false");
  dugme.append(
    el("span", "geri-tarih", yedekAdi(yedek)),
    el("span", "geri-tur", YEDEK_TURU_ADI[yedek.tur] || ""),
    el("span", "geri-boyut", boyutBicimi(yedek.boyut)),
  );
  dugme.addEventListener("click", () => yedekOnizlemesiniAc(satir, yedek));
  satir.append(dugme);
  return satir;
}

function onizlemeyiKapat() {
  for (const eski of document.querySelectorAll(".geri-onizleme")) eski.remove();
  for (const dugme of document.querySelectorAll(".geri-satir")) dugme.setAttribute("aria-expanded", "false");
}

async function yedekOnizlemesiniAc(satir, yedek) {
  const dugme = satir.querySelector(".geri-satir");
  const acikti = dugme.getAttribute("aria-expanded") === "true";
  onizlemeyiKapat();
  if (acikti) return;
  dugme.setAttribute("aria-expanded", "true");
  const kutu = el("div", "geri-onizleme");
  kutu.append(el("span", "soluk", "Bakılıyor…"));
  satir.append(kutu);
  try {
    const o = await yedekIstegi(`/api/yedek/onizleme?ad=${encodeURIComponent(yedek.ad)}`);
    const onayla = el("button", "dugme kucuk degil", "Evet, geri yükle");
    const vazgec = el("button", "dugme kucuk", "Vazgeç");
    onayla.type = vazgec.type = "button";
    onayla.addEventListener("click", () => geriYukle(yedek.ad, onayla));
    vazgec.addEventListener("click", onizlemeyiKapat);
    const dugmeler = el("div", "araclar");
    dugmeler.append(onayla, vazgec);
    kutu.replaceChildren(
      el("span", "", o.son_kayit ? `Yedekteki son kayıt: ${saatliTarih(o.son_kayit)}` : "Yedekte kayıt yok"),
      el("strong", o.kaybolacak_gun ? "geri-kayip" : "",
        o.kaybolacak_gun ? `${o.kaybolacak_gun} günlük kayıt kaybolacak` : "Kayıt kaybolmaz"),
      el("span", "soluk", "Şimdiki verinin yedeği de alınır."),
      dugmeler,
    );
  } catch (hata) {
    kutu.replaceChildren(el("span", "geri-kayip", hata.message));
  }
}

async function geriYukle(ad, dugme) {
  dugme.disabled = true;
  try {
    await yedekIstegi("/api/yedek/geri-yukle", "POST", { ad, onay: true });
    $("geri-cekmece").open = false;
    await geriYuklemeyiYenile();
  } catch (hata) {
    geriMesaji(hata.message, true);
    dugme.disabled = false;
  }
}

async function geriYuklemeyiIptalEt() {
  try {
    await yedekIstegi("/api/yedek/geri-yukle", "DELETE");
    await geriYuklemeyiYenile();
  } catch (hata) {
    geriMesaji(hata.message, true);
  }
}
