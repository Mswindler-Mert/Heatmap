"""Ayarları arayüzden düzenleme: hangi ayarlar düzenlenebilir, nasıl doğrulanır, dosyaya nasıl yazılır.

Arayüzdeki "Ayarlar" bölümü bu dosyadaki ALANLAR listesinden OTOMATİK oluşturulur; yeni bir
ayarı arayüze eklemek için listeye bir satır eklemek yeterli.

Dosyaya yazarken `tomlkit` kullanılır: config.toml'daki yorumlar, boş satırlar ve düzen korunur.
Listelerde (örn. ders_surecleri) yalnızca çıkarılan öğeler silinir, yeniler sona eklenir; kalan
öğelerin yanındaki yorumlar ("Code.exe",  # VS Code) yerinde kalır.

Kaydetmeden önce eski dosyanın kopyası data/yedek/config-YYYYAAGG-SSDDss.toml olarak saklanır.
"""

import shutil
from datetime import datetime
from pathlib import Path

from heatmap.ayarlar import ORNEK_DOSYA, _toml_oku
from heatmap.gun import GUN_BASLANGICI_EN_GEC, gun_baslangici_coz, gun_baslangici_metni, tasma_tarihi_coz

# Ayarlar sayfasındaki sekmeler ve her birinde sırayla görünen gruplar.
SEKMELER: dict[str, list[str]] = {
    "genel": ["Açılış ve yedek"],
    "hedefler": ["Günlük hedef", "Zincir", "Hatırlatmalar"],
    "uygulamalar": ["Uygulamalar", "Gizlilik", "Tarayıcı ve siteler"],
    "bulut": ["Bulut"],
    "gelismis": ["Sayaç hassasiyeti", "Öğrenen tahmin", "Algılama modülleri", "Sunucu"],
}

# Grup adı -> o gruptaki alanlar. Her alan:
#   anahtar  : "bolum.ayar" (config.toml'daki yeri)
#   tur      : tamsayi | metin | liste | secim | evet_hayir | saat ("SS:DD")
#              | tarih ("YYYY-AA-GG" ya da boş)
#   etiket   : arayüzde görünen ad;  aciklama: kısa yardım metni
#   en_az / en_cok (tamsayi), en_uzun (metin), oge_en_kisa (liste), secenekler (secim: [(değer, görünen ad), ...])
ALANLAR: list[dict] = [
    # --- Hedef ve süreler ---
    {"grup": "Günlük hedef", "anahtar": "hedef.gunluk_dk", "tur": "tamsayi", "etiket": "Günlük hedef",
     "birim": "dk", "en_az": 0, "en_cok": 1440, "aciklama": "Seri ve kartlardaki hedef. 0 = hedef yok."},
    {"grup": "Günlük hedef", "anahtar": "hedef.gun_baslangici", "tur": "saat",
     "etiket": "Günün başladığı saat", "en_az": "00:00", "en_cok": gun_baslangici_metni(GUN_BASLANGICI_EN_GEC),
     "aciklama": "Gece geç saate kadar çalışıyorsan 04:00 yap: 04:00'ten önceki çalışma önceki günün sayılır. "
                 "Geçmiş günler de yeni sınırla yeniden hesaplanır; oturumların silinmez."},
    {"grup": "Günlük hedef", "anahtar": "hedef.gece_tasmasi_baslangic", "tur": "tarih",
     "etiket": "Gece taşması başlangıcı",
     "aciklama": "Bu günden sonra, günün başladığı saati kesintisiz (en çok 45 dk arayla) geçen çalışma en geç "
                 "07:00'ye kadar başladığı güne yazılır. Boş = kapalı. CheckPaper'daki tarihle aynı olmalı."},
    {"grup": "Zincir", "anahtar": "zincir.otomatik_tak", "tur": "evet_hayir",
     "etiket": "Zincir halkasını otomatik tak",
     "aciklama": "Kapalıyken hedefe ulaşınca halkayı sen sürükleyip (veya tıklayıp) zincire takarsın."},
    {"grup": "Zincir", "anahtar": "zincir.kurtarma_dk", "tur": "tamsayi",
     "etiket": "Bronz kurtarma eşiği", "birim": "dk", "en_az": 0, "en_cok": 720,
     "aciklama": "Yoğun günlerde zinciri koparmamak için gereken en az süre (0 = kapalı)."},
    {"grup": "Sayaç hassasiyeti", "anahtar": "tolerans.baslatma_sn", "tur": "tamsayi", "etiket": "Sayacın başlaması",
     "birim": "sn", "en_az": 0, "en_cok": 600, "aciklama": "Çalışma bu kadar kesintisiz sürünce sayaç başlar."},
    {"grup": "Sayaç hassasiyeti", "anahtar": "tolerans.durdurma_sn", "tur": "tamsayi", "etiket": "Sayacın durması",
     "birim": "sn", "en_az": 1, "en_cok": 3600, "aciklama": "Çalışmadan bu kadar uzun ayrılınca sayaç durur."},
    {"grup": "Sayaç hassasiyeti", "anahtar": "bosta.esik_sn", "tur": "tamsayi", "etiket": "Boşta kalma eşiği",
     "birim": "sn", "en_az": 10, "en_cok": 7200, "aciklama": "Klavye/fare bu kadar kullanılmazsa 'başında değil'."},
    {"grup": "Sayaç hassasiyeti", "anahtar": "bosta.video_esik_sn", "tur": "tamsayi", "etiket": "Video izlerken eşik",
     "birim": "sn", "en_az": 60, "en_cok": 21600, "aciklama": "Video izlerken boşta kalmaya izin verilen süre."},
    {"grup": "Hatırlatmalar", "anahtar": "bosta.donuste_sor", "tur": "evet_hayir",
     "etiket": "Uzun aradan dönünce sor",
     "aciklama": "15 dakikadan uzun ayrılıp dönünce Bugün ekranında defterden çalışıp çalışmadığını sorar."},

    # --- Uygulamalar ---
    {"grup": "Uygulamalar", "anahtar": "pencere.ders_surecleri", "tur": "liste", "etiket": "Çalışma uygulamaları",
     "aciklama": "Her satıra bir süreç adı (Görev Yöneticisi > Ayrıntılar), örn. Code.exe"},
    {"grup": "Uygulamalar", "anahtar": "pencere.ders_degil_surecleri", "tur": "liste",
     "etiket": "Çalışma dışı uygulamalar", "aciklama": "Her satıra bir süreç adı, örn. steam.exe"},
    {"grup": "Uygulamalar", "anahtar": "pencere.tarayici_surecleri", "tur": "liste", "etiket": "Tarayıcılar",
     "aciklama": "Bunlarda karar sekme başlığına (ve eklenti varsa siteye) göre verilir."},
    {"grup": "Uygulamalar", "anahtar": "pencere.bilinmeyen_hukum", "tur": "secim",
     "etiket": "Listede olmayan uygulama",
     "secenekler": [("belirsiz", "Belirsiz (sonra ben karar veririm)"), ("ders_degil", "Çalışma değil")],
     "aciklama": "Hiçbir listede olmayan uygulamalar nasıl sayılsın."},

    # --- Tarayıcı ve siteler ---
    {"grup": "Tarayıcı ve siteler", "anahtar": "baslik.ders_kelimeleri", "tur": "liste",
     "etiket": "Çalışma kelimeleri", "aciklama": "Sekme başlığında geçerse çalışma (tam kelime), örn. Lecture"},
    {"grup": "Tarayıcı ve siteler", "anahtar": "baslik.ders_degil_kelimeleri", "tur": "liste",
     "etiket": "Çalışma dışı kelimeler", "aciklama": "Sekme başlığında geçerse çalışma değil, örn. Gameplay"},
    {"grup": "Tarayıcı ve siteler", "anahtar": "baslik.ders_alanlari", "tur": "liste", "etiket": "Çalışma siteleri",
     "aciklama": "Eklenti kuruluysa: bu sitelerdeki her şey çalışma, örn. github.com"},
    {"grup": "Tarayıcı ve siteler", "anahtar": "baslik.ders_degil_alanlari", "tur": "liste",
     "etiket": "Çalışma dışı siteler", "aciklama": "Eklenti kuruluysa: bu siteler hiçbir zaman çalışma değil."},
    {"grup": "Tarayıcı ve siteler", "anahtar": "baslik.video_isaretleri", "tur": "liste", "etiket": "Video siteleri",
     "aciklama": "Eklenti yoksa: başlıkta bunlar geçerse 'video izleniyor' sayılır."},
    {"grup": "Tarayıcı ve siteler", "anahtar": "baslik.yok_sayilan_basliklar", "tur": "liste",
     "etiket": "Yok sayılan sekmeler", "aciklama": "Bunlara bakmak sayacı etkilemez. 'Takip Paneli'ni silme."},

    # --- Gizlilik ---
    {"grup": "Gizlilik", "anahtar": "gizlilik.gizli_liste", "tur": "liste", "oge_en_kisa": 3,
     "etiket": "Gizli uygulama ve siteler",
     "aciklama": "Her satıra bir uygulama, site ya da kelime (en az 3 harf), örn. WhatsApp. Kayda adı ve "
                 "başlığı yazılmaz; yalnızca 'Gizli' ve süresi kalır. Çalışma sayılmaz, buluta gitmez. "
                 "Site adresi yalnızca tarayıcı eklentisiyle tanınır; eklenti yoksa başlıkta geçen bir kelime yaz. "
                 "Önceki kayıtları değiştirmez."},

    # --- Öğrenen tahmin ---
    {"grup": "Öğrenen tahmin", "anahtar": "tahmin.etkin", "tur": "evet_hayir", "etiket": "Tahmin önerileri",
     "aciklama": "Karar bekleyen başlıklar için 'Tahmin: çalışma %87' önerisi göster."},
    {"grup": "Öğrenen tahmin", "anahtar": "tahmin.otomatik_karar", "tur": "evet_hayir",
     "etiket": "Tahmin karar versin",
     "aciklama": "Açıksa, kuralların karar veremediği başlıklarda yeterince emin tahmin karar verir."},
    {"grup": "Öğrenen tahmin", "anahtar": "tahmin.esik_yuzde", "tur": "tamsayi", "etiket": "Güven eşiği",
     "birim": "%", "en_az": 50, "en_cok": 99, "aciklama": "Otomatik karar için model en az bu kadar emin olmalı."},

    # --- Diğer ---
    {"grup": "Açılış ve yedek", "anahtar": "kart.ust_metin", "tur": "metin", "etiket": "Kartın üst yazısı", "en_uzun": 22,
     "aciklama": "Paylaşım kartının sol üstünde görünür (örn. adın)."},
    {"grup": "Açılış ve yedek", "anahtar": "yedek.saklanacak_gun", "tur": "tamsayi", "etiket": "Saklanacak yedek",
     "birim": "gün", "en_az": 1, "en_cok": 365, "aciklama": "Günlük veritabanı yedeklerinden kaç tanesi tutulsun."},
    {"grup": "Açılış ve yedek", "anahtar": "genel.acilista_arayuzu_ac", "tur": "evet_hayir",
     "etiket": "Açılışta arayüzü aç", "aciklama": "Elle başlatınca tarayıcıda bu sayfa açılsın."},
    {"grup": "Açılış ve yedek", "anahtar": "genel.acilista_mini_sayac", "tur": "evet_hayir",
     "etiket": "Açılışta mini sayacı aç", "aciklama": "Başlangıçta köşede kayan mini sayaç penceresi açılsın."},
    {"grup": "Hatırlatmalar", "anahtar": "bildirim.hedef_tamam", "tur": "evet_hayir",
     "etiket": "Hedef tamamlanınca bildir", "aciklama": "Günlük hedefine ulaştığında masaüstü bildirimi göster."},
    {"grup": "Hatırlatmalar", "anahtar": "bildirim.aksam_hatirlatma", "tur": "evet_hayir",
     "etiket": "Akşam zincir hatırlatması", "aciklama": "Zincirin sürüyorsa akşam hedefe kalan süreyi hatırlat."},
    {"grup": "Hatırlatmalar", "anahtar": "bildirim.hatirlatma_saati", "tur": "tamsayi",
     "etiket": "Hatırlatma saati", "birim": "saat", "en_az": 0, "en_cok": 23,
     "aciklama": "Akşam hatırlatmasının gönderileceği saat (0–23)."},
    {"grup": "Hatırlatmalar", "anahtar": "bildirim.mola_hatirlatma_dk", "tur": "tamsayi",
     "etiket": "Mola hatırlatması", "birim": "dk", "en_az": 0, "en_cok": 360,
     "aciklama": "Bu kadar ara vermeden çalışınca bir kez hatırlatır. Kapatmak için 0."},
    {"grup": "Hatırlatmalar", "anahtar": "bildirim.uzun_odak_bildirim", "tur": "evet_hayir",
     "etiket": "Uzun odak bloğu bildirimi",
     "aciklama": "Kesintisiz uzun bir çalışma bloğunu bitirdiğinde masaüstü bildirimi göster."},
    {"grup": "Hatırlatmalar", "anahtar": "bildirim.uzun_odak_dk", "tur": "tamsayi",
     "etiket": "Uzun odak eşiği", "birim": "dk", "en_az": 15, "en_cok": 360,
     "aciklama": "Bu kadar dakika kesintisiz odak bloğu bitince bildirim gönderilir."},
    {"grup": "Hatırlatmalar", "anahtar": "odak.distraction_bildirim", "tur": "evet_hayir",
     "etiket": "Odak oturumunda dağılma bildirimi",
     "aciklama": "Odak oturumu sürerken dikkat dağıtan bir uygulama veya sitede kalırsan masaüstü bildirimi göster "
                 "(en çok 10 dakikada bir)."},
    {"grup": "Hatırlatmalar", "anahtar": "odak.distraction_bildirim_dk", "tur": "tamsayi",
     "etiket": "Dağılma bildirimi eşiği", "birim": "dk", "en_az": 1, "en_cok": 60,
     "aciklama": "Kesintisiz bu kadar dakika dağılınca bildirim gönderilir."},
    {"grup": "Algılama modülleri", "anahtar": "tarayici.etkin", "tur": "evet_hayir", "etiket": "Tarayıcı eklentisi modülü",
     "aciklama": "Eklentiden gelen site adını ve ses bilgisini kullan."},
    {"grup": "Algılama modülleri", "anahtar": "kamera.etkin", "tur": "evet_hayir", "etiket": "Kamera modülü",
     "aciklama": "Deneysel; önce kamera_isci/README.md'deki kurulum gerekir."},

    # --- Bulut ve güncelleme ---
    {"grup": "Açılış ve yedek", "anahtar": "guncelleme.acilista_kontrol", "tur": "evet_hayir",
     "etiket": "Açılışta yeni sürüm kontrolü",
     "aciklama": "Açılışta GitHub üzerinden yeni Heatmap sürümü var mı sessizce kontrol eder."},
    {"grup": "Sunucu", "anahtar": "bulut.supabase_url", "tur": "metin",
     "etiket": "Supabase Proje URL", "en_uzun": 300, "bos_olabilir": True,
     "aciklama": "İsteğe bağlı (örn. https://xxxx.supabase.co). Boş bırakılırsa tamamen yerel çalışır."},
    {"grup": "Sunucu", "anahtar": "bulut.supabase_anon_key", "tur": "metin",
     "etiket": "Supabase Anon Anahtarı", "en_uzun": 600, "bos_olabilir": True,
     "aciklama": "Genel anon/publishable anahtar (service_role anahtarını asla yazma)."},
    {"grup": "Bulut", "anahtar": "bulut.senkron_araligi_dk", "tur": "tamsayi",
     "etiket": "Bulut eşitleme sıklığı", "birim": "dk", "en_az": 1, "en_cok": 120,
     "aciklama": "Giriş yapılmışsa yalnızca günlük özet süresi bu aralıkla eşitlenir."},
    {"grup": "Bulut", "anahtar": "bulut.canli_durum_paylas", "tur": "evet_hayir",
     "etiket": "Canlı çalışma durumunu paylaş",
     "aciklama": "Arkadaşlarına yalnızca 'Çalışıyor' (isteğe bağlı ders adı) bilgisini gösterir; pencere başlığı paylaşılmaz."},
    {"grup": "Bulut", "anahtar": "bulut.proje_adlari_paylas", "tur": "evet_hayir",
     "etiket": "Ders/proje adlarını buluta gönder",
     "aciklama": "Kapalıysa yalnızca toplam süre gider; IDE klasör ve proje adları buluta ve arkadaşlara gönderilmez."},
    {"grup": "Bulut", "anahtar": "bulut.gecmis_yukle", "tur": "evet_hayir",
     "etiket": "Geçmiş 30 günü buluta yükle",
     "aciklama": "Kapalıysa yalnızca bugünden itibaren günlük toplamlar gider; açarsan girişte ve 'Şimdi eşitle'de son 30 gün de buluta yüklenir."},
    {"grup": "Bulut", "anahtar": "bulut.checkpaper_senkron", "tur": "evet_hayir",
     "etiket": "CheckPaper oturum eşitlemesi",
     "aciklama": "Kapalı başlar. Açarsan oturum blokları (ders / satranç / sosyal / diğer + izinli site adı) CheckPaper'a gönderilir; pencere başlığı, uygulama adı ve proje adı asla gitmez."},
    {"grup": "Bulut", "anahtar": "bulut.mobil_oturumlari_cek", "tur": "evet_hayir",
     "etiket": "Tablet / telefon oturumlarını çek (Heatmap Mobil)",
     "aciklama": "Kapalı başlar. Açarsan Heatmap Mobil'in buluta bıraktığı ders oturumları (yalnızca uygulama paket adı ve zaman) bilgisayara çekilir ve süreye çift saymadan eklenir. YouTube hiçbir zaman ders sayılmaz."},
]
ALAN = {a["anahtar"]: a for a in ALANLAR}

# Sözlük/tablo şeklindeki ayar bölümleri: config.toml'da kendi [bölüm] başlıkları altında durur.
TABLOLAR: list[dict] = [
    {
        "anahtar": "adlar",
        "etiket": "Okunabilir adlar",
        "tur": "metin_tablo",
        "anahtar_etiket": "Süreç adı (.exe)",
        "deger_etiket": "Görünen ad",
        "anahtar_ornek": "Discord.exe",
        "deger_ornek": "Discord",
        "aciklama": "Dökümde ve paylaşım kartında süreç adı yerine gösterilecek ad. Örnek dosyadaki varsayılan satırların değeri değiştirilebilir ama silinemez.",
    },
    {
        "anahtar": "siteler",
        "etiket": "Siteler",
        "tur": "liste_tablo",
        "anahtar_etiket": "Site adı",
        "deger_etiket": "Başlık kelimeleri / alan adları",
        "anahtar_ornek": "GitLab",
        "deger_ornek": "GitLab, gitlab.com",
        "aciklama": "Öğeleri virgülle veya yeni satırla ayır. Noktalı öğeler (youtube.com) tarayıcı eklentisinin alan adıyla, diğerleri sekme başlığıyla eşleşir.",
    },
    {
        "anahtar": "kategoriler",
        "etiket": "Kategoriler",
        "tur": "liste_tablo",
        "anahtar_etiket": "Kategori adı",
        "deger_etiket": "Uygulama ve site adları",
        "anahtar_ornek": "Tasarım",
        "deger_ornek": "Figma, Canva",
        "aciklama": "Süre nereden geldi? ve paylaşım kartında süreleri gruplamak için görünen uygulama/site adlarını virgülle ayırarak yaz.",
    },
    {
        "anahtar": "proje_kurallari",
        "etiket": "Ders / Proje Kuralları",
        "tur": "liste_tablo",
        "anahtar_etiket": "Ders / Proje adı",
        "deger_etiket": "Anahtar kelimeler",
        "anahtar_ornek": "Veri Yapıları",
        "deger_ornek": "veri yapıları, CS201, agac-odevi",
        "aciklama": "Manuel ders/proje seçili değilken pencere başlığında, klasör adında veya site adında bu kelimelerden biri geçerse oturum otomatik bu etikete atanır.",
    },
]
TABLO = {t["anahtar"]: t for t in TABLOLAR}

LISTE_EN_FAZLA = 500       # Bir listede (ya da tabloda) en fazla bu kadar öğe
OGE_EN_UZUN = 200          # Liste öğesi / tablo anahtarı en fazla bu kadar karakter
SAKLANACAK_AYAR_YEDEGI = 10


class AyarDosyasiHatasi(Exception):
    """config.toml okunamıyor (yazım hatası); arayüzden kaydetmeden önce elle düzeltilmeli."""


def _ornek_ayarlar() -> dict:
    return _toml_oku(ORNEK_DOSYA)


def deger_al(ayarlar: dict, anahtar: str):
    if anahtar in TABLO:
        return ayarlar.get(anahtar, {})
    bolum, ad = anahtar.split(".", 1)
    return ayarlar.get(bolum, {}).get(ad)


def alanlar_ve_degerler(ayarlar: dict) -> list[dict]:
    """Arayüz için: gruplara ayrılmış alanlar ve şu anki değerleri."""
    gruplar: dict[str, list] = {}
    for alan in ALANLAR:
        kopya = {k: v for k, v in alan.items() if k != "grup"}
        if "secenekler" in kopya:
            kopya["secenekler"] = [{"deger": d, "ad": ad} for d, ad in kopya["secenekler"]]
        kopya["deger"] = deger_al(ayarlar, alan["anahtar"])
        gruplar.setdefault(alan["grup"], []).append(kopya)
    return [{"ad": ad, "sekme": sekme, "alanlar": gruplar[ad]} for sekme, adlar in SEKMELER.items() for ad in adlar]


def tablolar_ve_degerler(ayarlar: dict, ornek: dict | None = None) -> list[dict]:
    """Arayüz için: [adlar], [siteler], [kategoriler] tabloları ve kilitli varsayılan anahtarlar."""
    if ornek is None:
        ornek = _ornek_ayarlar()
    sonuc = []
    for tablo in TABLOLAR:
        anahtar = tablo["anahtar"]
        varsayilan_bolum = ornek.get(anahtar, {})
        mevcut = ayarlar.get(anahtar, {})
        sonuc.append({
            **tablo,
            "varsayilan_anahtarlar": list(varsayilan_bolum.keys()),
            "deger": {k: (list(v) if isinstance(v, list) else v) for k, v in mevcut.items()},
        })
    return sonuc


def _tek_degeri_dogrula(alan: dict, deger):
    """(temiz değer, hata mesajı) döndürür; hata yoksa mesaj None."""
    tur = alan["tur"]
    if tur == "tamsayi":
        if isinstance(deger, bool) or not isinstance(deger, (int, float)) or int(deger) != deger:
            return None, "Tam sayı olmalı."
        deger = int(deger)
        if not alan["en_az"] <= deger <= alan["en_cok"]:
            return None, f"{alan['en_az']} ile {alan['en_cok']} arasında olmalı."
        return deger, None
    if tur == "evet_hayir":
        return (deger, None) if isinstance(deger, bool) else (None, "Açık ya da kapalı olmalı.")
    if tur == "secim":
        gecerli = [d for d, _ in alan["secenekler"]]
        return (deger, None) if deger in gecerli else (None, "Listedeki seçeneklerden biri olmalı.")
    if tur == "metin":
        if not isinstance(deger, str):
            return None, "Metin olmalı."
        deger = deger.strip()
        if not deger and not alan.get("bos_olabilir", False):
            return None, "Boş olamaz."
        if len(deger) > alan["en_uzun"]:
            return None, f"En fazla {alan['en_uzun']} karakter."
        return deger, None
    if tur == "saat":
        if not isinstance(deger, str):
            return None, "SS:DD biçiminde saat olmalı (örn. 04:00)."
        try:
            return gun_baslangici_metni(gun_baslangici_coz(deger)), None   # "4:00" -> "04:00"
        except ValueError as hata:
            return None, str(hata)
    if tur == "tarih":
        if not isinstance(deger, str):
            return None, "YYYY-AA-GG biçiminde tarih olmalı (boş = kapalı)."
        try:
            tarih = tasma_tarihi_coz(deger)
        except ValueError as hata:
            return None, str(hata)
        return (tarih.isoformat() if tarih else ""), None
    if tur == "liste":
        if not isinstance(deger, list) or not all(isinstance(o, str) for o in deger):
            return None, "Metin listesi olmalı."
        temiz, gorulen = [], set()
        for oge in (o.strip() for o in deger):
            if not oge or oge.lower() in gorulen:  # Boş satırları ve tekrarları at
                continue
            if len(oge) > OGE_EN_UZUN:
                return None, f"Bir öğe en fazla {OGE_EN_UZUN} karakter olabilir."
            if len(oge) < alan.get("oge_en_kisa", 1):
                return None, f"'{oge}' çok kısa: en az {alan['oge_en_kisa']} harf olmalı."
            gorulen.add(oge.lower())
            temiz.append(oge)
        if len(temiz) > LISTE_EN_FAZLA:
            return None, f"En fazla {LISTE_EN_FAZLA} öğe."
        return temiz, None
    return None, "Bilinmeyen alan türü."


def _tablo_dogrula(tablo_tanimi: dict, deger, varsayilan_bolum: dict) -> tuple[dict | None, str | None]:
    """[adlar], [siteler] veya [kategoriler] sözlüğünü doğrular."""
    if not isinstance(deger, dict):
        return None, "Anahtar-değer tablosu olmalı."
    if len(deger) > LISTE_EN_FAZLA:
        return None, f"En fazla {LISTE_EN_FAZLA} satır olabilir."

    temiz: dict = {}
    gorulen_kucuk: set[str] = set()
    for ham_anahtar, ham_deger in deger.items():
        if not isinstance(ham_anahtar, str):
            return None, "Satır anahtarları metin olmalı."
        anahtar = ham_anahtar.strip()
        if not anahtar:
            return None, "Satır anahtarı boş olamaz."
        if len(anahtar) > OGE_EN_UZUN:
            return None, f"'{anahtar}' en fazla {OGE_EN_UZUN} karakter olabilir."
        if anahtar.lower() in gorulen_kucuk:
            return None, f"'{anahtar}' satırı birden fazla kez eklenmiş."
        gorulen_kucuk.add(anahtar.lower())

        if tablo_tanimi["tur"] == "metin_tablo":
            if not isinstance(ham_deger, str):
                return None, f"'{anahtar}' için görünen ad metin olmalı."
            temiz_deger = ham_deger.strip()
            if not temiz_deger:
                return None, f"'{anahtar}' için görünen ad boş olamaz."
            if len(temiz_deger) > OGE_EN_UZUN:
                return None, f"'{anahtar}' değeri en fazla {OGE_EN_UZUN} karakter olabilir."
        else:
            temiz_deger, hata = _tek_degeri_dogrula({"tur": "liste"}, ham_deger)
            if hata:
                return None, f"'{anahtar}': {hata}"
            if not temiz_deger:
                return None, f"'{anahtar}' için en az bir öğe girilmeli."
        temiz[anahtar] = temiz_deger

    for vk in varsayilan_bolum:
        if vk not in temiz:
            return None, f"Varsayılan '{vk}' satırı silinemez (değerini değiştirebilirsin)."
    return temiz, None


def dogrula(degisiklikler: dict, ornek: dict | None = None) -> tuple[dict, dict]:
    """(temiz değişiklikler, hatalar) döndürür. Hatalar: {anahtar: mesaj}."""
    temiz, hatalar = {}, {}
    ornek_yuklu = ornek
    for anahtar, deger in degisiklikler.items():
        if anahtar in TABLO:
            if ornek_yuklu is None:
                ornek_yuklu = _ornek_ayarlar()
            sonuc, hata = _tablo_dogrula(TABLO[anahtar], deger, ornek_yuklu.get(anahtar, {}))
            if hata:
                hatalar[anahtar] = hata
            else:
                temiz[anahtar] = sonuc
            continue
        alan = ALAN.get(anahtar)
        if alan is None:
            hatalar[anahtar] = "Bu ayar arayüzden değiştirilemez."
            continue
        sonuc, hata = _tek_degeri_dogrula(alan, deger)
        if hata:
            hatalar[anahtar] = hata
        else:
            temiz[anahtar] = sonuc
    return temiz, hatalar


def _listeyi_guncelle(dizi, yeni: list[str]) -> None:
    """tomlkit dizisini yerinde günceller: çıkanları sil, yenileri sona ekle (yorumlar korunur)."""
    yeni_kucuk = {o.lower() for o in yeni}
    for i in reversed(range(len(dizi))):
        if str(dizi[i]).lower() not in yeni_kucuk:
            del dizi[i]
    mevcut = {str(o).lower() for o in dizi}
    for oge in yeni:
        if oge.lower() not in mevcut:
            dizi.append(oge)


def _tomlkit():
    """tomlkit'i yalnızca gerektiğinde yükler: paket kurulu değilse program yine açılır,
    sadece arayüzden kaydetme açıklayıcı bir hata verir."""
    try:
        import tomlkit
    except ImportError as hata:
        raise AyarDosyasiHatasi("Ayarları kaydetmek için 'tomlkit' paketi gerekli; "
                                "baslat.bat'ı çalıştırınca kendiliğinden kurulur.") from hata
    return tomlkit


def _yeni_dizi(degerler: list[str]):
    tomlkit = _tomlkit()
    dizi = tomlkit.array()
    dizi.extend(degerler)
    if len(degerler) > 3:
        dizi.multiline(True)  # Uzun listeler her öğe ayrı satırda yazılsın
    return dizi


def _tablo_guncelle(belge_tablo, yeni: dict, varsayilan_bolum: dict) -> None:
    """[adlar], [siteler] veya [kategoriler] tablosunu yorumları koruyarak yerinde günceller."""
    for eski in list(belge_tablo.keys()):
        if eski not in yeni:
            del belge_tablo[eski]
    for ad, deger in yeni.items():
        if ad in belge_tablo:
            if isinstance(deger, list):
                if isinstance(belge_tablo[ad], list):
                    mevcut = [str(x) for x in belge_tablo[ad]]
                    if [x.lower() for x in mevcut] != [x.lower() for x in deger]:
                        _listeyi_guncelle(belge_tablo[ad], deger)
                else:
                    belge_tablo[ad] = _yeni_dizi(deger)
            elif str(belge_tablo[ad]) != deger:
                belge_tablo[ad] = deger
        elif ad not in varsayilan_bolum or varsayilan_bolum[ad] != deger:
            belge_tablo[ad] = _yeni_dizi(deger) if isinstance(deger, list) else deger


def dosyaya_yaz(dosya: Path, degisiklikler: dict, yedek_klasoru: Path | None = None,
                ornek: dict | None = None) -> None:
    """Doğrulanmış değişiklikleri config.toml'a yorumları koruyarak yazar.

    Dosya okunamıyorsa (yazım hatası) AyarDosyasiHatasi verir ve HİÇBİR ŞEY yazmaz.
    """
    tomlkit = _tomlkit()
    dosya = Path(dosya)
    metin = dosya.read_text(encoding="utf-8") if dosya.exists() else ""
    try:
        belge = tomlkit.parse(metin)
    except tomlkit.exceptions.ParseError as hata:
        raise AyarDosyasiHatasi(f"{dosya.name} okunamıyor ({hata}); önce dosyadaki yazım hatasını düzelt.") from hata

    ornek_yuklu = ornek
    for anahtar, deger in degisiklikler.items():
        if anahtar in TABLO:
            if ornek_yuklu is None:
                ornek_yuklu = _ornek_ayarlar()
            if anahtar not in belge:
                belge.add(tomlkit.nl())
                belge.add(anahtar, tomlkit.table())
            _tablo_guncelle(belge[anahtar], deger, ornek_yuklu.get(anahtar, {}))
            continue
        bolum, ad = anahtar.split(".", 1)
        if bolum not in belge:
            belge.add(tomlkit.nl())
            belge.add(bolum, tomlkit.table())
        tablo = belge[bolum]
        if isinstance(deger, list):
            if ad in tablo and isinstance(tablo[ad], list):
                _listeyi_guncelle(tablo[ad], deger)
            else:
                tablo[ad] = _yeni_dizi(deger)
        else:
            tablo[ad] = deger  # tomlkit satırın yanındaki yorumu korur

    if yedek_klasoru is not None and dosya.exists():
        _yedekle(dosya, Path(yedek_klasoru))
    gecici = dosya.with_suffix(".toml.yaziliyor")
    gecici.write_text(tomlkit.dumps(belge), encoding="utf-8", newline="\n")
    gecici.replace(dosya)  # Yarıda kesilirse eski dosya bozulmadan kalır


def _yedekle(dosya: Path, yedek_klasoru: Path) -> Path:
    yedek_klasoru.mkdir(parents=True, exist_ok=True)
    hedef = yedek_klasoru / f"config-{datetime.now():%Y%m%d-%H%M%S}.toml"
    shutil.copyfile(dosya, hedef)
    # En yeni SAKLANACAK_AYAR_YEDEGI dışındakileri sil (yalnızca config-*.toml dosyaları)
    for eski in sorted(yedek_klasoru.glob("config-*.toml"), reverse=True)[SAKLANACAK_AYAR_YEDEGI:]:
        eski.unlink(missing_ok=True)
    return hedef


def degisenleri_bul(ayarlar: dict, temiz: dict) -> dict:
    """Yalnızca şu anki değerden FARKLI olanları döndürür (dosyaya gereksiz satır yazılmasın)."""
    return {k: v for k, v in temiz.items() if deger_al(ayarlar, k) != v}


# ======================================================================
#  Görsel Kural & Kategori Editörü yardımcıları (config.toml açmadan)
# ======================================================================
EDITOR_KURAL_LISTELERI: dict[str, tuple[str, str]] = {
    "ders_surecleri": ("pencere.ders_surecleri", "Çalışma uygulamaları"),
    "ders_degil_surecleri": ("pencere.ders_degil_surecleri", "Çalışma dışı uygulamalar"),
    "ders_kelimeleri": ("baslik.ders_kelimeleri", "Çalışma başlık kelimeleri"),
    "ders_degil_kelimeleri": ("baslik.ders_degil_kelimeleri", "Çalışma dışı başlık kelimeleri"),
    "ders_alanlari": ("baslik.ders_alanlari", "Çalışma siteleri"),
    "ders_degil_alanlari": ("baslik.ders_degil_alanlari", "Çalışma dışı siteler"),
}


def editor_kurallari_getir(ayarlar: dict) -> dict:
    """Görsel Kural & Kategori Editörü için güncel adlar, kategoriler ve kural listeleri."""
    adlar = {k: str(v) for k, v in ayarlar.get("adlar", {}).items()}
    kategoriler = {k: list(v) for k, v in ayarlar.get("kategoriler", {}).items()}
    kurallar = {}
    for kisa, (tam_anahtar, etiket) in EDITOR_KURAL_LISTELERI.items():
        deger = deger_al(ayarlar, tam_anahtar) or []
        kurallar[kisa] = {
            "anahtar": tam_anahtar,
            "etiket": etiket,
            "degerler": list(deger),
        }
    return {
        "adlar": adlar,
        "kategoriler": kategoriler,
        "kurallar": kurallar,
    }


def editor_ad_degisikligi(ayarlar: dict, surec: str, gorunen_ad: str) -> tuple[dict | None, str | None]:
    """[adlar] tablosuna yeni süreç -> görünen ad eşlemesi hazırlar ve doğrular."""
    temiz_surec = (surec or "").strip()
    temiz_ad = (gorunen_ad or "").strip()
    if not temiz_surec:
        return None, "Süreç adı boş olamaz."
    if not temiz_ad:
        return None, "Görünen ad boş olamaz."
    mevcut = dict(ayarlar.get("adlar", {}))
    # Büyük/küçük harf aynıysa mevcut anahtarın değerini güncelle
    hedef_anahtar = next((k for k in mevcut if k.lower() == temiz_surec.lower()), temiz_surec)
    mevcut[hedef_anahtar] = temiz_ad
    temiz, hatalar = dogrula({"adlar": mevcut})
    if hatalar:
        return None, next(iter(hatalar.values()))
    return temiz, None


def editor_kategori_degisikligi(
    ayarlar: dict,
    kategori: str,
    uygulama: str,
    islem: str = "ekle",
    ornek: dict | None = None,
) -> tuple[dict | None, str | None]:
    """[kategoriler] tablosunda bir kategoriye uygulama/site etiketi ekler veya çıkarır."""
    temiz_kat = (kategori or "").strip()
    temiz_uyg = (uygulama or "").strip()
    if not temiz_kat:
        return None, "Kategori adı boş olamaz."
    if not temiz_uyg:
        return None, "Uygulama veya site adı boş olamaz."
    if islem not in ("ekle", "cikar"):
        return None, "İşlem 'ekle' veya 'cikar' olmalı."

    mevcut = {k: list(v) for k, v in ayarlar.get("kategoriler", {}).items()}
    hedef_kat = next((k for k in mevcut if k.lower() == temiz_kat.lower()), temiz_kat)

    if islem == "ekle":
        liste = list(mevcut.get(hedef_kat, []))
        if not any(x.lower() == temiz_uyg.lower() for x in liste):
            liste.append(temiz_uyg)
        mevcut[hedef_kat] = liste
    else:
        if hedef_kat not in mevcut:
            return None, f"'{temiz_kat}' kategorisi bulunamadı."
        yeni_liste = [x for x in mevcut[hedef_kat] if x.lower() != temiz_uyg.lower()]
        if len(yeni_liste) == len(mevcut[hedef_kat]):
            return None, f"'{temiz_uyg}' bu kategoride bulunamadı."
        if yeni_liste:
            mevcut[hedef_kat] = yeni_liste
        else:
            varsayilan_katlar = (ornek if ornek is not None else _ornek_ayarlar()).get("kategoriler", {})
            if hedef_kat in varsayilan_katlar:
                return None, f"Varsayılan '{hedef_kat}' kategorisinde en az bir öğe kalmalı."
            del mevcut[hedef_kat]

    temiz, hatalar = dogrula({"kategoriler": mevcut}, ornek=ornek)
    if hatalar:
        return None, next(iter(hatalar.values()))
    return temiz, None


def editor_kural_degisikligi(
    ayarlar: dict,
    liste_kodu: str,
    deger: str,
    islem: str = "ekle",
) -> tuple[dict | None, str | None]:
    """Çalışma / çalışma dışı uygulama, başlık kelimesi veya site listesine öğe ekler/siler."""
    tanim = EDITOR_KURAL_LISTELERI.get((liste_kodu or "").strip())
    if tanim is None:
        return None, "Geçersiz kural listesi."
    tam_anahtar, _etiket = tanim
    temiz_deger = (deger or "").strip()
    if not temiz_deger:
        return None, "Kural değeri boş olamaz."
    if islem not in ("ekle", "sil"):
        return None, "İşlem 'ekle' veya 'sil' olmalı."

    mevcut = list(deger_al(ayarlar, tam_anahtar) or [])
    if islem == "ekle":
        if not any(x.lower() == temiz_deger.lower() for x in mevcut):
            mevcut.append(temiz_deger)
    else:
        yeni_liste = [x for x in mevcut if x.lower() != temiz_deger.lower()]
        if len(yeni_liste) == len(mevcut):
            return None, f"'{temiz_deger}' bu listede bulunamadı."
        mevcut = yeni_liste

    temiz, hatalar = dogrula({tam_anahtar: mevcut})
    if hatalar:
        return None, next(iter(hatalar.values()))
    return temiz, None
