# Yol haritası: ağır işler

Bu dosya, büyük ve uzun sürecek işlerin sırasını ve durumunu tutar. Her adım bitince bu dosya
güncellenir, commit'lenir ve GitHub'a gönderilir; bir oturum yarıda kesilirse sıradaki adımdan
devam edilir. Ayrıntılı tasarım notları ve tuzaklar için [SONRAKI_ADIMLAR.md](SONRAKI_ADIMLAR.md).

Durum işaretleri: ✅ bitti · 🟡 sürüyor · 🔲 sırada

Kurallar (her adım için):

- Kod yorumlu ve Türkçe; mevcut kod adlarına (`DERS`, `ders_sn`...) dokunulmaz.
- Kullanıcının gerçek verisine (`data/`) ve gerçek ayarına (`config/config.toml`) testlerde dokunulmaz.
- Adım bitmeden önce: `ruff check .` temiz, bütün testler geçiyor, gerekiyorsa önizlemede denendi.
- Her adım ayrı commit(ler); GitHub Actions yeşil olmadan sonraki adıma geçilmez.

---

## 1. Veritabanı şema sürümleme ✅

**Neden:** Şu an yeni sütunlar `ALTER TABLE` ile tek tek, elle ekleniyor. İleride her değişiklik
kullanıcının gerçek verisini riske atar. Numaralı taşıma (migration) düzeni olursa her değişiklik
bir kez, sırayla ve öncesinde yedek alınarak uygulanır.

**Yapılacak:** `PRAGMA user_version` ile sürüm; `depo.py` içinde sıralı taşıma listesi (mevcut
şema = sürüm 1, `alan_adi` sütunu = sürüm 2, sağlık tablosu = sürüm 3); taşıma öncesi otomatik
yedek (`data/yedek/heatmap-gocmeden-once-vN.db`); bugüne kadarki her şema durumundan (en eski
"Ders Takip" veritabanı dahil) güncel şemaya geçişi deneyen testler.

**Bitti sayılır:** Eski şemalı veritabanları veri kaybı olmadan güncelleniyor, aynı veritabanı
ikinci kez açıldığında hiçbir taşıma çalışmıyor, testler geçiyor.

**Sonuç:** `heatmap/sema.py` (taşımalar 1–4; 4 = yeni `oturumlar(bitis)` dizini), `Depo(yol,
yedek_klasoru=)`, `tests/test_sema.py`. Kullanıcının gerçek veritabanının salt okunur kopyasında
denendi: aşama 1 olarak tanındı, 2-3-4 uygulandı, 350 oturum ve 2 kural korundu, önce yedek alındı.

## 2. Ayarlar sayfası ✅

**Neden:** Bugün her ayar değişikliği Not Defteri'nde TOML düzenlemek ve programı yeniden
başlatmak demek. Yeni başlayan biri için en büyük sürtünme bu.

**Yapılacak:** Arayüzde "Ayarlar" bölümü: günlük hedef, tolerans süreleri, boşta eşikleri,
çalışma / çalışma dışı uygulama listeleri, site listeleri, kart üst metni... Kaydetme `tomlkit`
ile yapılır; böylece `config.toml`'daki yorumlar ve düzen korunur. Kaydedince ayarlar yeniden
başlatmadan uygulanır (karar motoru, dedektörler, adlandırıcı yeniden kurulur). Kaydetmeden önce
eski dosya yedeklenir.

**Bitti sayılır:** Arayüzden yapılan değişiklik dosyada yorumları bozmadan görünüyor, program
yeniden başlatılmadan yeni ayarla çalışıyor, yanlış değer (örn. eksi süre) kaydedilmiyor.

**Sonuç:** `heatmap/ayar_duzenleyici.py` (alanlar, doğrulama, `tomlkit` ile yazma), `/api/ayarlar`,
`api.Ortam` (ayara bağlı nesneler canlı yenilenir), `Takipci.ayarlari_uygula`, `main.ayarlari_yeniden_yukle`,
arayüzde "Ayarlar" bölümü. Kullanıcının gerçek `config.toml`'unun kopyasında denendi: fark yalnızca
değişen satırlar, yorumlar yerinde, önce yedek. `baslat.bat` artık `requirements.txt` değişince paket kurar.
Kalan (ileride): okunabilir adlar / siteler / kategoriler tablolarını da arayüzden düzenlemek.

## 3. Günlük zaman çizelgesi ✅

**Neden:** Döküm "ne kadar" sorusunu cevaplıyor, "ne zaman" sorusunu değil. Günün saat saat
renkli bir şeridi, odağın nerede bölündüğünü tek bakışta gösterir.

**Yapılacak:** `/api/zaman-cizelgesi?tarih=` (oturumların başlangıç-bitiş ve hükmü, okunabilir
adlarla); arayüzde 00:00–24:00 şerit, renk = çalışma / çalışma değil / belirsiz, üzerine gelince
uygulama ve süre; dokunmatik ve dar ekranda da çalışır.

**Bitti sayılır:** Seçilen günün şeridi doğru, dar ekranda taşma yok, pencere başlığı yalnızca
gerektiğinde ve yalnızca yerel arayüzde görünüyor.

**Sonuç:** `ozet.zaman_cizelgesi` (günle kırpma, okunabilir adlar, başlık YOK), `/api/zaman-cizelgesi`,
"Oturumlar" kartının üstünde şerit (görünen aralık kullanılan saatlere göre, en az 6 saat;
üzerine gelince/dokununca ayrıntı). Pencere başlığı hiç döndürülmediği için gizlilik kuralı daha da sıkı.

## 4. Düzeltmelerden öğrenen yerel sınıflandırıcı ✅

**Neden:** Bugün öğrenme yalnızca "aynı başlık" ya da "elle girilen anahtar kelime". Kullanıcı
yüzlerce oturumu düzelttikçe, benzer başlıklar da kendiliğinden tanınabilir.

**Yapılacak:** Ek paket olmadan, saf Python ile küçük bir Naive Bayes sınıflandırıcı: düzeltilmiş
tarayıcı oturumlarının başlıklarından öğrenir. Önce yalnızca **öneri** olarak düzeltme ekranında
görünür ("%87 çalışma olabilir"); `[tahmin]` ayarıyla, güven eşiğini geçen tahminlerin otomatik
karar vermesi açılabilir (varsayılan kapalı). Model her açılışta yeniden eğitilir, ayrı dosya yok.

**Bitti sayılır:** Ayrı tutulan test verisinde doğruluk ölçülüyor, öneriler arayüzde görünüyor,
otomatik karar kapalıyken davranış değişmiyor.

**Sonuç:** `heatmap/tahmin.py` (çok terimli Naive Bayes, 5 katlı çapraz doğrulama: doğruluk + kapsam),
`Tahminci` her düzeltmeden sonra yeniden eğitilir; `[tahmin]` ayarı (öneriler açık, otomatik karar
kapalı, eşik %90); düzeltme listesinde öneri rozeti; yeni "Karar bekleyenler" bölümü (bütün günler,
toplam süreye göre, tek tıkla toplu karar: `GET/POST /api/karar-bekleyenler`). Kullanıcının gerçek
verisinin kopyasında: 9 etiketli başlıkla model hazır, çapraz doğrulama %78, bekleyen 61 başlığın 8'ine
öneri. Kurallar her zaman tahminden önce gelir.

## 5. Tek dosya .exe ve GitHub Releases ✅

**Neden:** Şu an kullanmak için Python kurmak, sanal ortam oluşturmak gerekiyor. GitHub'dan bir
`.exe` indirip çift tıklamak, projeyi başkaları için gerçekten kullanılabilir kılar.

**Yapılacak:** PyInstaller ile paketleme; paketlenmiş hâlde `config/` ve `data/` klasörlerinin
`.exe`'nin yanında oluşması; otomatik başlatmanın `.exe`'yi göstermesi; GitHub Actions'ta
`v*` etiketiyle tetiklenen derleme ve Releases'e yükleme iş akışı. (Etiketi kullanıcı atar.)

**Bitti sayılır:** Yerelde derlenen `.exe` temiz bir klasörde açılıyor, arayüz çalışıyor,
iş akışı dosyası hazır ve belgelenmiş.

**Sonuç:** `paketle.py` (PyInstaller 6.22, tek dosya, konsolsuz, ikon), `requirements-build.txt`,
`ayarlar.kok_klasorleri` (paketliyken kaynaklar `sys._MEIPASS`, ayar/veri `.exe`'nin yanında),
otomatik başlatma `.exe`'yi gösterir, kamera işçisi `.exe`'yi yeniden çalıştırmaz.
`.github/workflows/surum.yml`: `v*` etiketiyle test + derleme + GitHub Sürümü; elle tetiklenirse
yalnızca derleme. Yerelde derlenen 23,5 MB'lık `.exe` boş bir klasörde 3 sn'de açıldı; arayüz,
dashboard, kart, ayarlar, takip döngüsü çalıştı. ❓ Sürüm iş akışı GitHub'da henüz hiç çalışmadı
(ilk etiketle çalışacak). `.exe` imzasız: Windows SmartScreen ilk açılışta uyarı gösterebilir.

---

## Faz 2: Arayüz, Motivasyon ve Kullanım Kolaylığı

1. ✅ **Yenilenen sol menülü arayüz:** 5 net sekme (Özet, Oturumlar, Karar Bekleyenler, Paylaşım Kartı, Ayarlar), dairesel günlük hedef halkası, 4'lü KPI özet kartları, haftalık hedef çizgisi, renk kodlu döküm.
2. ✅ **Zinciri Kırma + Tıklanabilir Grafikler + En Verimli Saatler:**
   - Barış Özcan'ın *Zinciri Kırma* yaklaşımıyla görsel zincir: hedefe ulaşınca sürükle-tak veya otomatik takılan halkalar, hak edilen kalkan halkası (7 ardışık halkada 1), bronz kurtarma halkası, kilometre taşı renkleri (`heatmap/zincir.py`, şema v5).
   - Tıklanabilir ısı haritası, haftalık çubuklar ve zincir halkaları (tıklanan günün Oturumlar ekranını açar).
   - 24 saatlik "En verimli saatlerin" grafiği (`/api/verimli-saatler`).
3. ✅ **İsteğe Bağlı Kayan Mini Masaüstü Sayacı + Hedef Bildirimleri:**
   - Her zaman üstte duran, sürüklenebilir, yarı saydam mini sayaç penceresi (`heatmap/mini_sayac.py`, tepsi menüsü ve arayüz sol menüsünden istenilen zaman aç/kapat; dahili odak kronometresi; tıklamak sayacı kesmez).
   - Günlük hedefe ulaşınca ve akşam zinciri kurtarmaya az kalınca sessiz Windows bildirimi (`heatmap/bildirim.py`).
4. ✅ **Karar Bekleyenler Hızlı Temizlik & Ayarlar Tablo Düzenleyici:**
   - Tahminleri tek seferlik toplu uygulama (seçilebilir eşik, önizleme + satır içi onay, çakışma kontrolü) ve klavye kısayolları (`↑`/`↓`, `C`/`D`).
   - `[adlar]`, `[siteler]`, `[kategoriler]` tablolarını da Ayarlar sayfasından düzenlemek (yorumları koruyarak ve yeniden başlatmadan).
5. ✅ **Ders / Proje Bazlı Takip:** VS Code, Antigravity ve diğer editörlerden otomatik proje yakalama (`heatmap/proje.py`), web arayüzü ve mini sayaçtan hızlı manuel etiket seçici (yalnızca `bosta` hariç, kamera dahil; şema v6), geçmiş oturum etiketleme ve Özet sekmesinde gün/hafta/ay bazında dağılım.
6. 🔲 **Brave/Chrome eklentisi:** Gerçek tarayıcıda kurulum ve doğrulama (kullanıcının katılımıyla).
7. 🔲 **Kamera modülü:** Güvenlik/gizlilik doğrulamasıyla gerçek kamerayla ilk çalıştırma ve açı doğrulaması (kullanıcının katılımıyla).
8. ✅ **Görsel bütünlük ve ilk sürüm (`v0.4.0`):** `/dashboard` yenilemesi (5 tema + Ders/Proje), 1080×1920 paylaşım kartı temaları, MIT `LICENSE`, güncel `Heatmap.exe` derlemesi ve `0.4.0` sürüm hazırlığı tamamlandı (GitHub Release etiketi canlı testlerin ardından yayınlanacak).
9. ✅ **Odak, Hedef ve Kıyaslama Paketi (`v0.5.0`):** Ders/proje haftalık saat hedefleri ve sınav/teslim geri sayımı (şema v7), web + Mini Sayaç ortak odak zamanlayıcısı (25/5, 50/10, özel süre, Windows bildirimi) ve geçen hafta vs. bu hafta kıyaslama özeti kartı eklendi.
10. ✅ **Verimlilik Matrisi, Proje Kuralları, Dashboard & Dışa Aktarma (`v0.6.0`):** Özet sekmesine Saat × Gün (2'şer saatlik) verimlilik ısı haritası ve en verimli çalışma aralığı özeti, Ayarlar sekmesine `[proje_kurallari]` otomatik anahtar kelime → ders/proje eşleştirme kuralları, `/dashboard` paneline aktif Odak Zamanlayıcısı geri sayımı ve günlük/haftalık/ders hedefi ilerleme çubukları, Ayarlar ve Oturumlar sekmelerine tarih aralıklı tek tıkla CSV / Markdown özet indirme ve güncel `Heatmap.exe` derlemesi eklendi.
11. ✅ **Seri, Uzun Odak Bildirimi, Manuel Çalışma & Hızlı Filtre (`v0.7.0`):** Kesintisiz uzun odak bloğu bitiminde tek seferlik Windows bildirimi (Ayarlar'dan yönetilebilir), Özet sekmesinde mevcut seri / en uzun seri / bu ay hedef oranı kartları, Oturumlar sekmesinde bilgisayar dışı çalışmalar için çakışmasız **Manuel Çalışma Ekle** formu ve ders/proje, kategori veya uygulama adına göre anlık arama & filtreleme eklendi.
12. ✅ **Odak Oturumu ve Distraction Karnesi (Faz B.2, yayınlanmamış):** Hedefli / açık uçlu oturum, canlı net odak ve dağılma süresi, bitince karne (süre dağılımı, dikkat dağıtanlar, oturum puanı), 30 günlük geçmiş, uyku/çökme kurtarması, dağılma bildirimi (`heatmap/odak_oturumu.py`, şema v10). Eski Odak Zamanlayıcısının yerini aldı.
13. 🔲 **İleride:** Health Connect dışa aktarım içe aktarıcısı (gerçek dosya gelince) ve tahmin modeline ses/alan adı ağırlığı ekleme.

---

## Faz 3: Yerel-Öncelikli Bulut, Arkadaşlarla Çalışma & Geri Bildirim

1. ✅ **Otomatik Güncelleyici, Supabase Bulut Altyapısı & Yetkili Geri Bildirim (`v0.8.0`):**
   - Veri güvenli GitHub Releases otomatik güncelleyicisi (`heatmap/guncelleyici.py`, güncelleme öncesi otomatik SQLite + TOML yedeği, SHA-256 doğrulaması, üst bar bildirim şeridi ve `.github/workflows/surum.yml` güçlendirmesi).
   - Faz 1 + Faz 2 tablolarını ve yetki yükseltme korumalı RLS politikalarını içeren PostgreSQL şeması (`supabase/schema.sql`, `supabase/KURULUM.md`).
   - Ek bağımlılık gerektirmeyen, çevrimdışı/hesapsız %100 uyumlu Supabase Auth + günlük özet eşitleyicisi (`heatmap/bulut.py` — kesinlikle pencere başlığı veya URL gönderilmez).
   - `tester` ve `admin` rollerine özel **🐞 Geri Bildirim** paneli (otomatik aktif sekme/tema/sürüm bağlamı, durum & admin notu takibi ve `admin` için tek tıkla **📋 Prompt Kopyala**).
2. ✅ **Arkadaş Sistemi, Profil Isı Haritası & Süreli Odak Yarışları (Faz 2 / `v0.9.0`):**
   - Tek tıkla kopyalanabilen benzersiz arkadaş kodu (`MERT-4821`), kodla arkadaşlık isteği gönderme, gelen istekleri kabul/reddetme ve gizlilik kontrollü canlı çalışma durumu / son görülme (`Sosyal` sekmesi).
   - Arkadaş profili görünümü: son 12 ay (53 hafta) çalışma ısı haritası, mevcut/en uzun seri, bu haftaki toplam süre ve **Sen vs. Arkadaşın** haftalık yan yana kıyaslama çubukları.
   - Süreli Odak Yarışları (`1 Saat` / `2 Saat` / `Bugün` / `Bu Hafta`): davet kodlu (`ODAK-XXXXX`) düello odaları, yarış aktifken 1–2 dakikada bir canlı skor eşitleme, saniyelik geri sayım ve süre bitiminde kazanan + özet sonuç kartı saklama; güncel `dist/Heatmap.exe` (`v0.9.0`) derlemesi tamamlandı.
3. ✅ **Gün başlangıcı (`[hedef] gun_baslangici`, yayınlanmamış):** "Gün" tek tanımla (`heatmap/gun.py`, `Depo.gun_araligi/bugun`) istenen saatte (00:00-12:00) başlıyor; bütün hesaplar, arayüzün "bugün"ü ve zaman şeridi buna göre; bulut herkes için takvim gece yarısında kalıyor, geçmiş yüklemesi buluttaki eski dolu günleri sıfırlıyor. Bekçi test elle gün hesabını yasaklıyor; testler sabit saatle çalışıyor. Ayarlar alanı ve zaman şeridi gerçek uygulamada kullanıcı tarafından denendi.

---

## Faz 4: Heatmap Mobil (tablet / telefon)

Tasarım ve ayrıntılar: [docs/heatmap-mobil-tasarim.md](docs/heatmap-mobil-tasarim.md). Ayrı bir Android uygulaması
(`android/`) ders uygulamalarındaki ön plan süresini (yalnızca paket adı + zaman) buluta bırakır; Heatmap çekip
yerel süreye **çift saymadan** ekler. Tabletten YouTube hiçbir zaman ders sayılmaz.

1. ✅ **Birleşik süre (PC):** şema v9 (`oturumlar.dis_kimlik`), `depo.ders_parcalari` (süre = aralıkların birleşimi;
   öncelik bilgisayar > manuel > tablet/telefon), bütün süre fonksiyonları buna geçti, `depo.mobil_oturum_yaz`,
   CheckPaper ve uzun odak bildirimi tablet oturumlarını saymaz. `tests/test_birlesim.py`.
2. ✅ **Bulut tablosu + çekici:** `public.cihaz_oturumlari` (yalnızca sahibi; YouTube sunucuda da reddedilir),
   `heatmap/mobil.py` (`MobilCekici`: `updated_at` işaretiyle 10 dk örtüşmeli, sayfalı çekme; her satır yeniden
   doğrulanır), `BulutSenkronlayici` günlük özetten ÖNCE çeker, `[bulut] mobil_oturumlari_cek` (varsayılan kapalı).
   `tests/test_mobil.py`. ❓ Şema gerçek Supabase'de henüz çalıştırılmadı.
3. ✅ **Arayüz:** Oturumlar listesinde `Tablet` / `Telefon` rozeti, zaman şeridinde hizalı ince mobil alt şeridi ve
   birleşik `toplam_sn.ders` hesabı (`ozet.zaman_cizelgesi`), `config.ornek.toml` Android ders uygulaması okunabilir
   adları/kategorileri, Ayarlar > Bulut kartında son mobil çekim durumu (`#mobil-senkron-kutu`).
4. 🔲 **Android uygulaması:** `android/`, birim testleri, `android.yml` ile APK.
5. 🔲 **Cihazda deneme** (kullanıcının katılımıyla).

---

## Faz 5: Gece şehri ve sadeleşme

Her madde ayrı PR, üst üste zincir. Arayüz kodu `heatmap/web/static/` altında.

1. 🟡 **Tema ve Kararlar:** `temalar.css`, `sehir.css`, `sehir.js`, `kararlar.js`. Menü üç ekran, iki simge.
2. 🟡 **Bugün ve odak sahnesi:** `bugun.js`. `/#odak=<ad>&dk=<dakika>` bağlantısı kutuyu doldurur, başlatmaz.
3. 🟡 **Geçmiş:** `gecmis.js`, Gün ve Genel görünümü.
4. 🟡 **Heatmap Mobil 0.2.0:** tek ana ekran, ayarlar ekranı, günlük hedef, widget.
5. 🟡 **Gizli liste, mola hatırlatması, uzun aradan dönünce soru.**
6. 🟡 **Ayarlar beş başlık:** `ayarlar.js`, `ayar_duzenleyici.SEKMELER`.

Örnek verili önizleme: `demo/ornek_demo.py` (port 8766, geçici klasör).

7. 🟡 **Yedekten geri yükleme:** `geri_yukleme.py`, Ayarlar > Genel; açılışta uygulanır.

Sırada 🔲: gizli listeye eklenen adları eski kayıtlardan temizleme
(veritabanı, WAL ve yedekler birlikte düşünülmeli); Geçmiş'teki eski kartların azaltılması.
