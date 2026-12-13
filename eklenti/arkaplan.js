// Heatmap Bağlantısı: Brave/Chrome eklentisinin arka plan betiği.
//
// NE YAPAR: Öndeki pencerenin etkin sekmesine bakar ve bilgisayardaki Heatmap
// uygulamasına (yalnızca 127.0.0.1, yani bu bilgisayar) üç bilgi gönderir:
//   alan_adi : sitenin adı, örn. "youtube.com"  (adresin geri kalanı GÖNDERİLMEZ)
//   sesli    : sekme şu an ses çalıyor mu (video oynuyor mu anlamak için)
//   odakta   : tarayıcı penceresi şu an önde mi
//
// Sayfa başlığı, adresin tamamı, sayfa içeriği ya da geçmiş GÖNDERİLMEZ.
// Heatmap kapalıysa istek sessizce başarısız olur; eklenti hiçbir şey saklamaz.

const ADRES = "http://127.0.0.1:8765/api/tarayici";

// CheckPaper eşitlemesi için TEK yol istisnası: Chess Coach'un GitHub Pages yolu.
// Başka hiçbir adres yolu gönderilmez.
const CHESS_COACH_ALANI = "mswindler-mert.github.io/chess-coach";
const TAKMA_ADLAR = { "twitter.com": "x.com", "youtu.be": "youtube.com" };

// Adresten yalnızca site adını çıkarır: "https://www.youtube.com/watch?v=..." -> "youtube.com".
// www./m./mobile. ön ekleri atılır; twitter.com -> x.com, youtu.be -> youtube.com.
// http/https dışındaki sayfalar (brave://, dosyalar, yeni sekme) için boş döner.
function alanAdi(adres) {
  try {
    const url = new URL(adres);
    if (url.protocol !== "http:" && url.protocol !== "https:") return "";
    let alan = url.hostname.toLowerCase();
    // Yol yalnızca chess-coach için korunur ("/chess-coach" ya da "/chess-coach/...", büyük/küçük harf duyarsız).
    const yol = url.pathname.toLowerCase();
    if (alan === "mswindler-mert.github.io" && (yol === "/chess-coach" || yol.startsWith("/chess-coach/"))) {
      return CHESS_COACH_ALANI;
    }
    let degisti = true;
    while (degisti) {
      degisti = false;
      for (const onek of ["www.", "m.", "mobile."]) {
        // Ön ekten sonra en az bir nokta kalmalı ("m.com" -> "com" olmasın)
        if (alan.startsWith(onek) && alan.slice(onek.length).includes(".")) {
          alan = alan.slice(onek.length);
          degisti = true;
        }
      }
    }
    return TAKMA_ADLAR[alan] || alan;
  } catch {
    return "";
  }
}

async function bildir() {
  let rapor = { alan_adi: "", sesli: false, odakta: false };
  try {
    // Kullanıcının en son odaklandığı pencere ve onun etkin sekmesi
    const pencere = await chrome.windows.getLastFocused({ populate: true });
    const sekme = (pencere.tabs || []).find((s) => s.active);
    if (sekme) {
      rapor = { alan_adi: alanAdi(sekme.url || ""), sesli: Boolean(sekme.audible), odakta: pencere.focused };
    }
  } catch {
    // Açık pencere yoksa boş rapor gider
  }
  try {
    await fetch(ADRES, {
      method: "POST",
      // X-Heatmap başlığı: Heatmap, web sitelerinden gelen sahte istekleri bununla ayırt eder.
      headers: { "Content-Type": "application/json", "X-Heatmap": "1" },
      body: JSON.stringify(rapor),
    });
  } catch {
    // Heatmap kapalı: sorun değil, bir sonraki olayda yeniden denenir.
  }
}

// Sekme değişince çok sayıda olay arka arkaya gelir; 300 ms bekleyip tek rapor gönder.
let bekleyen = null;
function yakinda_bildir() {
  clearTimeout(bekleyen);
  bekleyen = setTimeout(bildir, 300);
}

chrome.tabs.onActivated.addListener(yakinda_bildir);
chrome.tabs.onUpdated.addListener((_id, degisen) => {
  // Yalnızca işimize yarayan değişikliklerde: adres, ses durumu, yükleme bitti
  if ("url" in degisen || "audible" in degisen || degisen.status === "complete") yakinda_bildir();
});
chrome.windows.onFocusChanged.addListener(yakinda_bildir);

// Hiç olay olmasa bile (örn. aynı videoyu izlerken) 30 saniyede bir "hâlâ buradayım" de.
chrome.alarms.create("nabiz", { periodInMinutes: 0.5 });
chrome.alarms.onAlarm.addListener(bildir);
chrome.runtime.onStartup.addListener(bildir);
chrome.runtime.onInstalled.addListener(bildir);
