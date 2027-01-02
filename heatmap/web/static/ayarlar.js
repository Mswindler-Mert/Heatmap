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
  ayarSekmesiAc();
}
