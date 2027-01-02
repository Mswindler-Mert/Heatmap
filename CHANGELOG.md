# Değişiklik günlüğü

Sürüm numarası `heatmap/__init__.py` içindeki `__version__` değeridir ve arayüzün en altında görünür.

## Yayınlanmamış

- **Gizli liste açıkları kapandı (`takipci.py`):** `www.` ile ya da adres biçiminde yazılan siteler ve alt alan adları artık gizleniyor. Yok sayılan pencerelerde de canlı durum yanıtı gizli pencerenin adını ve başlığını taşımıyor.
- **Süre doğru güne yazılıyor:** "Defterden mi çalıştın?" cevabı aranın kendi gününe ve saatine ekleniyor. Geçmiş'teki ders çubukları güne kırpılmış ve çakışması düşülmüş süreyi gösteriyor.
- **Kayıp ve takılma düzeltmeleri (arayüz):** "Hızlı ekle" sonrası "Ayarları kaydet" eklemeyi silmiyor. "Geri al" bağlantı hatasında kaybolmuyor. Kurallar ve liste az kayıtta da açılıyor. Paylaşım kutusu sayfa değişince kapanıyor, kart her açılışta yenileniyor. Bağlantı kopukken düğmeler takılı kalmıyor.
- **Odak, mola ve tahmin:** Gizli pencerede geçen süre odak karnesinde "başında değil" yerine dağılma sayılıyor, kısa moladan sonra mola hatırlatması yeniden geliyor, tahminle işaretlemede Türkçe harf farkı kayıt atlatmıyor, süren ders bloğu bitmiş sayılmıyor.
- **Heatmap Mobil veri düzeltmeleri (`android/`):** Kullanım izni verilmeden geçmiş taranmış sayılmıyor. Silinen bulut verisi ve temizlenen kuyruk geri yüklenmiyor. İnternet yokken oturumlar cihazda birikiyor. Çıkış yaparken süren eşitleme oturum anahtarını geri yazmıyor. Yatay widget kesilmiyor, ekran döndürünce sayfa sıfırlanmıyor.
- **Yedekten geri yükleme (`geri_yukleme.py`, Ayarlar > Genel):** Yedekler tarih ve boyutla listeleniyor. Birini seçince yedekteki son kayıt ve kaç günlük kaydın kaybolacağı görünüyor; ayrı onay vermeden bir şey olmuyor. Geri yükleme Heatmap yeniden açılınca uygulanıyor, o zamana kadar iptal edilebiliyor. Önce şimdiki verinin "geri yükleme öncesi" yedeği alınıyor ve bu yedek otomatik silinmiyor. Bozuk, tanınmayan ya da daha yeni bir sürümle alınmış yedek reddediliyor; eski sürümün yedeği güncellenerek açılıyor.
- **Ayarlar beş başlık (`ayarlar.js`, `ayar_duzenleyici.py`):** Genel, Hedefler, Uygulamalar, Bulut, Gelişmiş. Uzun listeler kapalı geliyor, teknik ayarlar Gelişmiş'te. Hiçbir ayar silinmedi; kaydetme hepsini birden kaydediyor, hatalı alan başka başlıktaysa o başlık açılıyor.
- **Gizli liste (`takipci.py`, Ayarlar > Gizlilik):** Yazdığın uygulama, site ya da kelimelerin adı ve başlığı kayda geçmiyor; yalnızca "Gizli" ve süresi kalıyor. Çalışma sayılmıyor, karar listesine düşmüyor, buluta gitmiyor. Uygulamanın görünen adı da yazılabilir; site adresi için tarayıcı eklentisi gerekir. Önceki kayıtlar değişmiyor.
- **Mola hatırlatması (`bildirim.py`):** 90 dakika ara vermeden çalışınca bir kez bildirim geliyor. 3 dakikadan kısa aralar sayılmıyor, odak oturumu açıkken susuyor. `bildirim.mola_hatirlatma_dk = 0` kapatıyor.
- **Uzun aradan dönünce soru (`bugun.js`, `/api/ekransiz-araliklar`):** 15 dakikadan uzun ayrılıp dönünce Bugün ekranı "defterden mi çalıştın?" diye soruyor. Evet deyince süre ekleniyor, "Geri al" ile kalkıyor. `bosta.donuste_sor = false` kapatıyor.
- **Heatmap Mobil 0.2.0: Gece şehri ve tek ana ekran (`android/`):** Açılışta yalnızca bugünkü süre, günlük hedef, şehir ve sürenin hangi uygulamalardan geldiği görünür. Her bina bir uygulama, her yanan pencere 5 dakika. İzin eksikse ya da eşitleme takıldıysa tek satır uyarı ve çözen düğme çıkar; sorun yoksa çıkmaz. İzinler, pil, gün başlangıcı, gizlilik, günlük ve hesap yeni Ayarlar ekranında. Giriş ekranı yalnızca e-posta ve şifre sorar.
- **Heatmap Mobil'de günlük hedef:** Ayarlar'dan seçilir (başlangıçta 1 saat), yalnızca cihazda durur. Widget süreyi ve hedefin durumunu gösterir, hedef tutunca ay dolunay olur.
- **Gece şehri teması (`temalar.css`, `sehir.css`, `sehir.js`):** Yeni varsayılan görünüm; lacivert gök, sarı pencereler, yuvarlak yazı. Yazı tipi uygulamayla gelir, internetten yüklenmez. Eski 5 tema Ayarlar'ın başında duruyor; paylaşım kartında da yeni tema var.
- **Bugün tek ekran (`bugun.js`):** Süre, günlük hedef, seri ve "Buradasın" baloncuğu; altında son 12 ayın sokağı. Her bina bir ay, her pencere bir gün; pencereye tıklayınca o gün açılır. Ay, günlük hedef doldukça dolunay olur. Haftanın günleri trende durur. Ekrandaki yazı 703 kelimeden 56'ya indi.
- **Odak başlatma kutusu ve odak sahnesi:** Ders ve süre seçip başlatılır; son seçim hatırlanır. Oturum sürerken sayfa, ışığı yanan pencereye döner. `/#odak=<ders>&dk=<dakika>` bağlantısı kutuyu dolu açar ama oturumu kendiliğinden başlatmaz.
- **Hedef tutunca kutlama:** Işıklar bugünün penceresinden bütün şehre yayılır. Günde bir kez olur, Ayarlar'daki "Şehir tepkileri" ile kapanır; Windows'ta animasyonlar kapalıysa hiç oynamaz.
- **Hızlı paylaşım:** Bugün ekranındaki paylaş simgesi günlük, haftalık ya da yıllık kartı hazırlar.
- **Geçmiş iki görünüm (`gecmis.js`):** "Gün" günün sokağını ve sade bir listeyi gösterir: çalışma sarı bina, mola park, karar bekleyen soluk bina. Kısa geçişler tek satırda toplanır, satıra tıklayınca düzeltme açılır. "Genel" son 12 ayı tek apartmanda, verimli saatleri ve haftanın derslerini gösterir.
- **Haftalık kıyas adil oldu:** Bu hafta, geçen haftanın tamamıyla değil aynı güne kadarki kısmıyla karşılaştırılır. "Haftalık Kıyaslama" kartı da aynı hesabı kullanır.
- **Karar bekleyen süre ayrı renkte:** Günlük akışta "Belirsiz" ile "Çalışma" Gece şehri temasında aynı sarıydı; artık gri mavi.
- **Okunmayan kesikler kalktı:** Kararlar ve Geçmiş listelerinde adın yanındaki küçük yazı ("YouTub...") satıra sığmıyorsa artık hiç görünmüyor; üzerine gelince tamamı çıkıyor. Dar ekranda Geçmiş'teki karar düğmeleri saatin üstüne binmiyor.
- **Eski özet kartları duruyor:** Odak puanı, ısı haritası, ders hedefleri, zincirler ve kıyaslama Geçmiş sayfasındaki "Genel" bölümüne taşındı. Algılama ayrıntısı Ayarlar'da.
- **Güncellemeden sonra bozuk sayfa düzeltildi (`api.py`):** Tarayıcı eski `uygulama.js` dosyasını önbellekten açıp yeni sayfayla karıştırabiliyordu. Arayüz dosyaları artık her açılışta tazeleniyor.
- **Menü üçe indi:** Bugün, Geçmiş, Kararlar. Arkadaşlar ve Ayarlar sağ üstte simge. Sol menüdeki duraklatma, mini sayaç, açılışta başlatma ve CSV bağlantıları Ayarlar'ın başına taşındı.
- **Kararlar tek ekran (`kararlar.js`):** Önce emin olunan pencereler tek düğmeyle işaretlenir, sonra en uzun 20 kayıt tek tek sorulur (C: çalışmaydı, D: değildi, boşluk: geç). Kalan küçük kayıtlar "Yine de göster" ile açılır.
- **Kararlarda "Geri al" (`POST /api/karar-bekleyenler/geri-al`):** Hem toplu hem tek karar geri alınabilir (Z tuşu da olur); o kararla eklenen kalıcı kural da silinir. Uygulama yeniden başlayınca eski kararlar geri alınamaz.
- **Bekleyenlerin gerçek sayısı (`GET /api/karar-bekleyenler/sayi`):** Sayı 300'de takılıyordu. Toplu işaretleme de artık ilk 300 kaydı değil hepsini kapsar.
- **Mini sayaca tıklayınca donma düzeldi (`heatmap/windows_api.py`):** Sayaç öndeyken takip döngüsü ile sayaç penceresi birbirini bekleyip kilitlenebiliyor, "Python yanıt vermiyor" uyarısı çıkıyor ve takip duruyordu.
- **Tepsi ikonu geçici hatada durmuyor (`heatmap/tepsi.py`):** Veritabanı bir an meşgul olunca ikonun rengi ve bildirimler yeniden başlatana kadar duruyordu; artık sonraki saniyede devam ediyor.
- **Yeni hesaplarda en kısa şifre 8 karakter (`heatmap/bulut.py`):** Var olan hesaplar eski şifreleriyle girmeye devam eder.
- **Heatmap Mobil kalıcı imzayla derlenebiliyor (`.github/workflows/android.yml`, `android/`):** Dört `HEATMAP_*` secret'ı girilince her APK aynı anahtarla imzalanır ve yeni sürüm eskisinin üzerine kurulur. Eski (debug imzalı) kopya bir kez kaldırılmalı.
- **Heatmap Mobil'in paket adı `app.heatmap.android` oldu (`android/`):** Android bunu ayrı bir uygulama sayar; eski kopya kaldırılıp yenisi kurulmalı ve hesaba yeniden bağlanmalı.
- **Düzeltme sonrası çift kayıt engellendi (`heatmap/checkpaper.py`):** Bir oturumu düzeltip çalışmaya devam edince aynı süre CheckPaper'a ikinci kez yazılabiliyordu; artık tek satır uzuyor. Gece süren çalışmaya "çalışma değildi" denince buluttaki geçici satır siliniyor, son 14 günün tek kaydı kamera olsa da düzeltme yansıyor. "Yeniden bağla" süren eşitlemeyle çakışınca geri alınmıyor.
- **Elle eklenen süre doğru güne yazılıyor (`heatmap/depo.py`):** Gece taşması olan günün sabahında eklenen kayıt bir önceki güne düşebiliyordu.
- **Kaçan günler buluta sonradan gidiyor (`heatmap/bulut.py`):** Gece yarısı devrinde ağ hatası olursa ya da bilgisayar birkaç gün çevrimdışı kalırsa, eksik günlük özetler sonraki eşitlemede gönderilir (en çok 30 gün geriye). Geçmiş yüklemesinde temizlik yarım kalırsa yeniden denenir.
- **Uyku ve saat değişikliği süreyi bozmuyor (`heatmap/takipci.py`, `heatmap/odak_oturumu.py`):** Uykudan uyanır uyanmaz çıkınca ya da takibi duraklatınca uyku süresi çalışma sayılmaz, yarış skoruna da eklenmez. Bilgisayar saati geri alınınca günlük süre eksiye düşmez, sayaç takılı kalmaz.
- **Küçük düzeltmeler:** Çakışan molalar karnede iki kez sayılmıyor. Günlük hedef kapalıyken Esnek Zincir bronz gün ve seri üretmiyor. Aynı anda kaydedilen iki ayar birbirini ezmiyor.
- **Windows'un "kapan" mesajı artık çalışıyor (`heatmap/tepsi.py`):** Uygulama dışarıdan kapatılmak istenince (örn. `/F` olmadan `taskkill`) mesaj yok sayılıyor, uygulama açık kalıyor ve sağ tık menüsü bir daha açılmayabiliyordu. Artık "Çıkış" gibi davranır: açık oturum kaydedilir, süreç biter.
- **Oturumlar ve canlı durum pencere başlığı göstermiyor (`GET /api/durum`, `GET /api/oturumlar`):** Bu uçlar artık yalnızca okunabilir uygulama/site adını döndürür. Özet'teki "şu an" kutusunda ve Oturumlar listesinde sekme başlığı görünmez, Oturumlar'daki arama da başlıklarda aramaz. Belirsiz başlıklar Karar Bekleyenler sayfasında görünmeye devam eder; kayıtlar ve öğrenme değişmez.
- **Düzeltmeler CheckPaper'a da yansıyor (`heatmap/checkpaper.py`):** Bir oturumun kararını sonradan değiştirince CheckPaper'daki eski kayıt olduğu gibi kalıyordu; artık son 14 günün düzeltmeleri sonraki eşitlemede oraya da geçer. İlk eşitlemede eski düzeltmeler de işlenir, bu yüzden geçmiş birkaç gün biraz değişebilir. Yalnızca bu bilgisayarın kayıtları değişir; bu bilgisayarda izi olmayan kayıtlar silinmez. Düzeltme yoksa ek istek atılmaz.
- **Heatmap Mobil 0.1.1: uzun oturum düzeltmesi (`android/`):** İki saati aşan bir ders oturumu buluta eksik gidebiliyor, oturum içindeki ekran değişimi de üst üste binen ikinci bir satır üretebiliyordu; artık oturum tek satırda sonuna kadar uzuyor (6 saati aşarsa eskisi gibi 6 saatlik parçalara bölünür). Buluttaki eski satırlar değişmez.
- **Özet'in üst kutusu artık hep Esnek Zincir'i gösteriyor (`uygulama.js`, `index.html`):** Önceden üç ayrı hesap aynı kutuya yazdığı için sayı değişebiliyordu. Diğer seriler kendi kartlarında duruyor, hesaplar değişmedi.

## 0.10.0 (2026-12-25)

- **Kapanışta asılı kalan süreç düzeltildi (`heatmap/tepsi.py`):** Tepsi ikonu "Çıkış" menüsü dışında bir kapanış mesajıyla kapanınca kayıtlar yapılıp port boşalıyor ama Python süreci arka planda açık kalıyordu; artık süreç de bitiyor.
- **Odak Oturumu ve Distraction Karnesi (`heatmap/odak_oturumu.py`, şema v10):** Odak Zamanlayıcısının yerini alır. Özet sayfasından hedefli (25 dk, 50 dk, 2 sa, 4 sa, özel) ya da açık uçlu bir oturum başlatılır; istenirse 25/5 veya 50/10 mola ritmi eklenir. Oturum sürerken net odak, distraction, mola ve bilgisayar başında olunmayan süre canlı görünür; bitince karne çıkar: süre dağılımı, dikkati en çok dağıtan 5 uygulama/site ve oturuma özel Odak Puanı.
  - **Nasıl sayılır:** Ayrı kayıt tutulmaz, karne takip kayıtlarından hesaplanır; sonradan yapılan düzeltmeler karneye de yansır. Hedefi yalnızca net odak doldurur. Tanınmayan pencereler "Kararsız" kalır, ne odak ne distraction sayılır. Başlangıçtaki ve mola dönüşündeki ilk 60 saniye ile 15 saniyeden kısa bakışlar distraction değildir.
  - **Kesintiler:** Uyku, çökme ya da kapanmada 90 dakikadan kısa ara mola sayılır ve oturum sürer; daha uzunsa oturum ara başında biter. 90 dakika bilgisayar başında olmamak ve 90 dakikayı geçen mola da oturumu bitirir. "Takibi duraklat" oturumu molaya alır.
  - **Gece taşması:** 04:00'ü geçen oturumun karnesi bölünmez, başladığı çalışma gününe yazılır. Günlük toplamlar değişmez.
  - **Geçmiş:** Oturumlar sayfasında son 30 günün karneleri; silmek takip kayıtlarına dokunmaz.
  - **Bildirimler:** Hedef dolunca, mola ritminde ve kesintisiz 2 dakika dağılınca (en çok 10 dakikada bir). Ayarlar > Diğer'den kapatılabilir (`[odak] distraction_bildirim`, `distraction_bildirim_dk`).
  - **Mini sayaç ve masaüstü paneli** süren oturumun net odağını ve dağılma süresini gösterir. Mini sayaçta ⏱ başlatır / mola verir, ■ bitirir, sağ tık seçenekleri açar.
  - **API:** `GET/POST /api/odak-oturumu`, `GET /api/odak-oturumlari`, `DELETE /api/odak-oturumlari/{id}`. Eski `/api/odak` aynı alan adlarıyla çalışmaya devam eder. Karnelerde pencere başlığı yer almaz.
  - **Şema v10:** `odak_oturumlari` ve `odak_molalari` tabloları; `oturumlar` tablosu değişmez, taşımadan önce otomatik yedek alınır. Taşınmış veritabanı daha eski bir Heatmap.exe ile açılmaz.
- **Arayüz hataları düzeltildi (`stil.css`, `index.html`):**
  - Özet ve Oturumlar sayfaları dar pencerelerde ve telefon genişliğinde sağa taşmıyor; yıllık ısı haritası ve zincir şeridi kendi kartlarının içinde kayıyor.
  - Yıllık ısı haritasının gün etiketleri (arkadaş haritası dahil) bir satır kaymıştı; Pzt, Çar ve Cum artık doğru satırlarda.
  - "En verimli saatlerin" grafiğinde bütün çubuklar aynı tabandan başlıyor.
- **Günlük Odak Puanı düzeltmesi (`heatmap/odak.py`):** Tablet ya da elle eklenen kayıt bilgisayar oturumuyla çakışınca o dakikalar puanda iki kez sayılıyordu; artık günlük süreyle aynı birleşim kuralı kullanılıyor.
- **Gece taşması (`[hedef] gece_tasmasi_baslangic`, `heatmap/gun.py`):** Varsayılan kapalı. Ayarlar > Hedef ve süreler > "Gece taşması başlangıcı" alanına bir tarih yazılınca, o günden sonra 04:00'ü kesintisiz geçen çalışma bloğu başladığı güne yazılır. Çalışmalar arasında en çok 45 dk boşluk bloğu koparmaz; en geç 07:00'de yeni güne geçilir. Blok sürerken "bugün" dün olarak kalır, bu yüzden zincir ve kalkan erken işlenmez. Kural CheckPaper ile aynıdır (ortak vaka dosyası `tests/tasma_vakalari.json`).
  - **Neler değişmez:** Seçilen tarihten önceki günler, ham oturumlar ve buluta giden özetler (arkadaş kıyası, yarışlar, `daily_summaries`; hep takvim gece yarısı). Satranç siteleri ve elle eklenen kayıtlar bloğu uzatmaz.
  - **Zaman şeridi:** Taşan günün şeridi 24 saati aşıp 07:00'ye kadar uzayabilir.
  - **CheckPaper'a gece gönderimi:** Eşitleme ve kural açıkken 03:45-07:15 arasında süren çalışma bloğu kapanması beklenmeden, en geç 5 dakikada bir geçici bitişle gönderilir; blok kapanınca kesin bitiş aynı kaydın üzerine yazılır.
- **Odak Puanı & Derin Çalışma Analitiği (`heatmap/odak.py`, `GET /api/odak`, `GET /api/odak/analitik`, `GET /api/ozet`):** Günlük oturumları `gun_baslangici` sınırına uyumlu analiz ederek 25+ dk derin çalışma bloklarını (<=2 dk mikro geçiş toleransıyla), saatlik bağlam değişimini, parçalanma oranını, zirve saat dilimini ve 0–100 bileşik Odak Puanını (seviye etiketi + tek cümle geri bildirim) Özet ekranında gösterir.
- **Esnek Zincir (`heatmap/esnek_zincir.py`, `GET /api/esnek-zincir`):** Tam Gün, Bronz kurtarma günü ve Gümüş Kalkan (her 7 kesintisiz tam günde 1 kalkan, tavan 2) durumunu tek kartta yönetir.
- **TOML'suz Görsel Kural & Kategori Editörü (`heatmap/ayar_duzenleyici.py`, `GET /api/editor/kurallar`, `POST /api/editor/ad`, `POST /api/editor/kategori`, `POST/DELETE /api/editor/kural`):** Ayarlar sekmesinde `config.toml` yorumlarını koruyarak uygulama görünen adı eşleme, kategoriye etiket ekleme/çıkarma ve çalışma/hariç kural ekleme/silme imkânı eklendi.
- **Şablon varsayılan gün sınırı `04:00` (`config/config.ornek.toml`):** Yeni kurulumlar için `[hedef] gun_baslangici` varsayılanı CheckPaper ile ortak mantıksal gün sınırı olan `"04:00"` yapıldı (bulut özetleri ve yarışlar takvim gece yarısında kalır).
- **Heatmap Mobil arayüzü (Aşama 3, `heatmap/ozet.py`, `config/config.ornek.toml`, `index.html`, `uygulama.js`, `stil.css`):**
  - **Oturumlar listesinde Tablet / Telefon rozeti:** Mobil kaynaklı oturumlar mavi `Tablet` / `Telefon` rozetiyle (üzerine gelince cihaz adı) gösterilir; mevcut "Çalışmaydı" / "Çalışma değildi" düzeltme düğmeleriyle tablet oturumu süreden düşürülebilir.
  - **Zaman şeridinde ince mobil alt şerit ve birleşik toplam:** Günlük akış şeridinin altında, ana şeritle birebir hizalı ince bir `Tablet / Telefon` alt şeridi (yalnızca o gün mobil oturum varsa görünür); `/api/zaman-cizelgesi` artık her parçada `kaynak` (ve yalnızca mobil parçalarda `cihaz`) döndürür, `toplam_sn.ders` değerini aralık birleşimiyle hesaplar (çakışan dakikalar tek sayılır).
  - **Okunabilir Android ders uygulaması adları:** `config.ornek.toml` içindeki `[adlar]` tablosuna Samsung Notes, Adobe Reader, OneNote, Obsidian, Notion, Goodnotes, AnkiDroid ve Google Docs paket adları, `[kategoriler]` → `"Belge ve not"` altına ilgili adlar eklendi.
  - **Ayarlar'da son çekim durumu:** Bulut hesabı bağlıyken Ayarlar > Bulut Hesabı kartında mobil çekimin açık/kapalı durumu, son çekim zamanı, çekilen/atlanan oturum sayısı veya varsa son hata gösterilir.
- **Tablet/telefon oturumlarını buluttan çekme (Heatmap Mobil Aşama 2, `[bulut] mobil_oturumlari_cek`, `heatmap/mobil.py`):** Varsayılan kapalı. Ayarlar > Bulut ve güncelleme > "Tablet / telefon oturumlarını çek" açıldığında, Heatmap Mobil'in buluta bıraktığı ders oturumları her eşitlemede (günlük özetten önce) çekilir ve `kaynak = "tablet"` / `"telefon"` olarak yerel veritabanına yazılır; süre bilgisayarla birleşik hesaplanır. Buluttan gelen her satır yeniden doğrulanır (paket adı biçimi, 0 < süre ≤ 6 saat, gelecekte bitmeyen); **YouTube paketleri hiçbir zaman ders sayılmaz** ve atlanır.
  - **Yeni Supabase tablosu `public.cihaz_oturumlari`:** yalnızca paket adı, başlangıç/bitiş, cihaz adı/türü; satırları **yalnızca sahibi** okuyup yazabilir (admin ve arkadaşlar okuyamaz). Betik tekrar çalıştırılabilir. **Kurulum notu:** Supabase SQL Editor'de `supabase/schema.sql` yeniden çalıştırılmalı.
  - `/api/bulut/durum` artık `mobil` alanında son çekim zamanını, çekilen/atlanan satır sayısını ve son hatayı döndürür.
- **Çift saymayan çalışma süresi (Heatmap Mobil hazırlığı, `heatmap/depo.py`, şema v9):** Çalışma süresi artık çalışma sayılan zaman aralıklarının **birleşimi**; aynı dakika iki kaynakta birden görünse de bir kez sayılır (örn. bilgisayar 14:00-15:00 + tablet 14:40-15:20 = 80 dk). Günlük süre, hedef, seri, zincir, ısı haritası, saat dağılımı, dökümler, bulut günlük özeti ve yarış skoru bu kuralı kullanır. Çakışan dakikalar öncelikli kaynağa yazılır: bilgisayar > manuel kayıt > tablet/telefon.
  - **Görünür etki:** Saatini elle seçtiğin bir manuel çalışma kaydı aynı saatteki bilgisayar oturumuyla çakışıyorsa, çakışan kısım artık iki kez sayılmıyor (önceden sayılıyordu). Bilgisayarın kendi oturumları hiç çakışmadığı için diğer her şey aynı kalır.
  - **Şema v9:** `oturumlar.dis_kimlik` sütunu (tablet/telefondan gelecek oturumların buluttaki kimliği; aynı oturum ikinci kez gelince kopya açılmaz). Taşımadan önce otomatik yedek alınır.
  - Tablet/telefon oturumları CheckPaper'a "PC kullanımı" olarak gönderilmez ve uzun odak bildirimini tetiklemez. (Tablet oturumlarını buluttan çekme sonraki adımda.)

- **Bulut gizlilik sıkılaştırması (`supabase/schema.sql`, `heatmap/bulut.py`, `heatmap/web/api.py`, `heatmap/ayar_duzenleyici.py`, `uygulama.js`):**
  - **Admin günlük özet erişimi kaldırıldı:** `daily_summaries_okuma` RLS politikasından `admin_mi()` dalı çıkarıldı; günlük özetleri artık yalnızca hesabın sahibi ve kabul edilmiş arkadaşları okuyabilir.
  - **Yarış üzerinden profil okuma kaldırıldı:** `profiles_okuma` politikasından `ortak_yaris_var_mi(id)` dalı çıkarıldı; yarış ekranındaki katılımcı adları yalnızca `yaris_katilimci_adlari` sunucu fonksiyonundan (`competition_id`, `user_id`, `username`, `display_name`) gelir, arkadaş olmayan yarış katılımcıları canlı durum/son görülme/arkadaş kodu alanlarını göremez.
  - **Geçmiş gün yüklemesi varsayılan kapalı (açıksa son 30 gün):** Yeni `[bulut] gecmis_yukle` ayarı varsayılan `false` olarak eklendi (Ayarlar > Bulut ve güncelleme > "Geçmiş 30 günü buluta yükle"). Kapalıyken girişte ve "Şimdi eşitle"de geçmiş günler gönderilmez, yalnızca bugünden itibaren günlük toplamlar (doğru yerel seriyle) eşitlenir; açıldığında son 30 gün aktarılır. Arkadaş profilindeki 53 haftalık ısı haritası okuma aralığı değişmedi.
  - **Ders/proje adları paylaşımı kapatılınca buluttaki geçmişi temizleme seçeneği:** Bulut hesabına giriş yapılmışken "Ders/proje adlarını buluta gönder" kapatılıp kaydedildiğinde, daha önce buluta gönderilmiş ders/proje adlarının da silinip silinmeyeceği sorulur (`POST /api/bulut/proje-adlarini-temizle` ile kullanıcının kendi `daily_summaries` satırlarında `project_breakdown_json = {}` yapılır).
  - **Kullanıcı adı artık e-postadan türetilmiyor:** Varsayılan kullanıcı adı üretimi hem Python istemcisinde (`_varsayilan_kullanici_adi`) hem Supabase `yeni_kullanici_profili_olustur` tetikleyicisinde e-posta adresini kullanmadan rastgele `kullanici_xxxxxx` biçiminde üretiliyor.
  - **Admin profil okuması daraltıldı:** `profiles_okuma` politikasında admin artık yalnızca geri bildirim göndermiş kullanıcıların profilini görebiliyor (geri bildirim panelinde gönderenin adı için); diğer kullanıcıların profillerini göremiyor. Artık kullanılmayan `ortak_yaris_var_mi` fonksiyonu şemadan silindi (eski kurulumlarda `DROP FUNCTION IF EXISTS` ile kaldırılır).
  - **Şema yeniden çalıştırılabilir:** `competitions.starts_at/ends_at` tür dönüşümü yalnızca sütun henüz `timestamptz` değilse yapılıyor; önceden betik ikinci kez çalıştırılınca politika bağımlılığı yüzünden hata veriyordu.
  - **Kurulum notu:** Bu değişikliklerin veritabanında geçerli olması için Supabase SQL Editor'de `supabase/schema.sql` dosyasının yeniden çalıştırılması gerekir.
- **CheckPaper isteğe bağlı bulut oturum eşitlemesi (`[bulut] checkpaper_senkron`, `heatmap/checkpaper.py`):** Varsayılan kapalı başlar. Ayarlar > Bulut ve güncelleme altından açıldığında, kapanmış PC oturum blokları (yalnızca `ders`, `satranc`, `sosyal`, `diger` kategorisi ve izinli 9 site adı; ham pencere başlığı, uygulama veya proje adı asla gönderilmez) `checkpaper` şemasına 200'lük gruplarla eşitlenir. Sunucu cihazı iptal ederse (PostgreSQL `23514`) gönderim otomatik durdurulur, arayüzde uyarı gösterilir ve yalnızca kullanıcının açık onayıyla (`/api/bulut/checkpaper/yeniden-bagla`) yeniden bağlanır.
- **Bulut gizlilik ve izin sıkılaştırması (`supabase/schema.sql`, `heatmap/bulut.py`):** Canlı durum paylaşımı kapalıyken "son görülme" zamanı artık buluta gönderilmiyor (sunucu da bu durumda alanı boşaltıyor). Bekleyen arkadaşlık isteklerinde karşı tarafın yalnızca kullanıcı adı ve görünen adı görünüyor (arkadaş kodu görünmez). Yarış ekranındaki katılımcı adları ayrı bir sunucu fonksiyonundan geliyor. Sosyal tablolarda okuma ve yazma izinleri daraltıldı. **Bu sürüme geçmeden önce Supabase SQL Editor'de `supabase/schema.sql` yeniden çalıştırılmalı.**
- **Öğrenen tahmin modeli iyileştirmesi (`heatmap/tahmin.py`, `heatmap/web/api.py`, `uygulama.js`):**
  - **Olasılık kalibrasyonu ve dürüst ölçüm:** Çapraz doğrulama artık aynı dizinin bölümlerini (örn. "Ders 1" / "Ders 10") aynı katmana toplayan gruplu doğrulamayla yapılıyor. Aşırı özgüveni törpülemek için katman-dışı veride sıcaklık ölçekleme (temperature scaling) uygulanıyor; model artık kalibre olasılık döndürüyor. Karar Bekleyenler üst şeridinde doğrulukla birlikte kapsam oranı ve varsa %90+ güvenli tahminlerin gerçek doğruluğu da gösteriliyor.
  - **Daha zengin özellikler ve "yalnızca siteyi tanıyorsa sus" kuralı:** Tam kelimelere ek olarak ardışık kelime ikilileri ve Türkçe eklerde ortak kökü yakalayan karakter 3/4-gramları (düşük ağırlıkla) öğreniliyor; başlığın kendi kelimelerinin en az %30'u tanıdık değilse yalnızca site adıyla tahmin yapılmıyor. Uzun kelimeler parçalarının çoğu biliniyorsa tanıdık sayılıyor ("algoritmalar" öğrenilince "algoritmaları" da tahmin edilebiliyor).
  - **Akıllı soru sırası (aktif öğrenme):** Karar Bekleyenler listesi varsayılan olarak hem uzun hem modelin kararsız kaldığı satırları üste çıkarıyor (`öncelik = süre × (0.5 + belirsizlik)`). Listede "Önce kararsızlar (önerilen)" / "Süreye göre" sıralama seçici (tercih tarayıcıda hatırlanır) ve kararsız tahminlerde "kararsız" rozeti eklendi.
- **Gün başlangıcı ayarı (`[hedef] gun_baslangici`, `heatmap/gun.py`):** Gece geç saate kadar çalışanlar için "gün" artık istenen saatte başlayıp bitebiliyor (Ayarlar > Hedef ve süreler > "Günün başladığı saat", 00:00-12:00, varsayılan `00:00` = eski davranış). `04:00` seçilirse gece 02:30'daki çalışma önceki günün sayılır; günlük süre, hedef, seri, zincir, ısı haritası, saat × gün matrisi, haftalık özetler, kart, dışa aktarma, mini sayaç/dashboard, bildirimler ve Oturumlar zaman şeridi (eksen saatleri duvar saatiyle) aynı tek tanımı kullanır. Ayar kaydedilince yeniden başlatma gerekmez. Arayüzün "bugün"ü tarayıcı saatine değil sunucuya (`/api/durum` → `bugun`, `gun_baslangici_dk`) bakar.
  - **Geçmiş yeniden hesaplanır, ham oturumlara dokunulmaz:** `00:00`'a dönmek eski görünümü birebir geri getirir. Gün sınırı yeni değerle değişince bazı günlerin süresi kayar; hedef tutan bir gün hedefin altına inebilir, kayıtlı bir **bronz kurtarma halkası** günün süresi eşiğin altına düşerse artık sayılmaz (`heatmap/zincir.py`).
  - **Saat matrisi:** satır mantıksal günden, sütun duvar saatinden gelir (04:00 sınırında Cuma 01:00 çalışması "Perşembe" satırının "01" sütununa yazılır).
  - **Manuel çalışma:** gün sınırından önceki başlangıç saati (örn. 04:00 sınırında 02:30) seçilen günün ertesi takvim gününe yazılır; saat boş bırakılınca varsayılan 09:00 duvar saatidir.
  - **Bulut herkes için takvim gece yarısını kullanır:** Arkadaşların ayarı farklı olabileceğinden buluta giden günlük özetler, arkadaş listesi/profili, "Sen vs. Arkadaşın" kıyası ve yarış "Bugün"/"Bu hafta" pencereleri `gun_baslangici`'ndan bağımsız takvim gününe göre hesaplanır (yerel ekranlar kendi sınırını kullanır; bu yüzden buluttaki günlük toplam yerelden farklı çıkabilir).
  - **Buluttaki eski satırlar düzeltilir:** Geçmiş yüklemesi (girişte / "Şimdi eşitle") artık yalnızca KENDİ satırlarında, yerelde süresi 0'a düşmüş (silinen ya da "çalışma değil" düzeltilen) günleri bulutta da 0'a çeker (`gecmis_ozetleri_esitle(aralik=)`; silme izni olmadığı için satır silinmez, sıfırlanır).
  - Hatırlatma saati (`bildirim.hatirlatma_saati`) duvar saati olarak kalır; hedef/hatırlatma "günde bir kez" kuralı mantıksal güne göre işler.
  - **Geliştirici notu:** `heatmap.depo.gun_araligi` modül işlevi kalktı; `Depo.gun_araligi(gun)` / `Depo.bugun()` kullanılır. `Depo(saat=...)` ve `BulutSenkronlayici(saat=...)` testlere sabit saat verir; `tests/test_gun.py` içindeki bekçi test `heatmap/` ve `tests/` içinde `date.today()`, `datetime.now().date()` ve elle gün başı hesabını yasaklar.
- **"Süre nereden geldi?" listesinde aynı adlı uygulama ve site ayırt ediliyor:** Bir ad hem masaüstü uygulaması hem web sitesi olarak geçiyorsa (örn. `Gemini.exe` ve `gemini.google.com`) site satırı artık "Gemini (web)" diye görünüyor; önceden iki ayrı "Gemini" satırı hangisinin hangisi olduğu belli olmadan yan yana duruyordu. Yalnızca görünüm değişti: süreler, kategoriler, paylaşım kartı ve dışa aktarma aynı kalır.
- **Zinciri Kırma kalkan hakkı düzeltmesi (`heatmap/zincir.py`):** Kalkan hakkı artık günler kronolojik sırayla gezilerek hesaplanıyor; hak hiçbir zaman 2'yi aşmıyor ve hak 2 iken kazanılan kalkan boşa gidiyor. Önceden kazanılan kalkanlar sınırsız sayılıp yalnızca gösterilen hak 2'ye kırpıldığı için, örneğin 28 gün üst üste tam halkadan sonra bir kalkan kullanınca hak 1'e düşmüyor, 2 olarak kalıyordu.

## 0.9.0 (2026-12-07)

- **Sosyal Sekmesi, Arkadaş Kodu & Canlı Çalışma Durumu:**
  - Her kullanıcı için tek tıkla kopyalanabilen benzersiz arkadaş kodu (`MERT-4821` biçiminde), kodla arkadaşlık isteği gönderme, gelen istekleri kabul/reddetme ve kenar menüsünde bekleyen istek rozeti (`GET/POST/DELETE /api/sosyal/arkadaslar*`, `public.arkadas_istegi_gonder`).
  - Arkadaş listesinde gizlilik ayarı açıksa canlı çalışma durumu (`🟢 Şu an çalışıyor · Ders/Proje` veya `Son görülme X dk önce`) ve bugünkü çalışma süresi; gizlilik kapalıysa tam gizleme.
- **Arkadaş Profili, Yıllık Isı Haritası & Haftalık Kıyaslama:**
  - Arkadaşa tıklandığında açılan profil kartında son 12 ay (53 hafta) çalışma ısı haritası, mevcut seri, en uzun seri, bu haftaki toplam süre ve **Sen vs. Arkadaşın** haftalık yan yana kıyaslama çubukları (`GET /api/sosyal/arkadaslar/{id}/profil`).
  - Bulut hesabına girişte ve elle eşitlemede son 1 yıllık aktif gün özetlerinin pencere başlığı veya URL olmadan tek seferde aktarımı.
- **Süreli Odak Yarışları (Düello / Oda):**
  - `1 Saat`, `2 Saat`, `Bugün` veya `Bu Hafta` süre seçenekleriyle yeni yarış kurma, davet kodu (`ODAK-XXXXX`) paylaşma ve davet koduyla katılma (`GET/POST /api/sosyal/yarislar*`, `public.yarisa_katil`, `public.yarisi_sonuclandir`).
  - Yarış süresince katılımcıların yalnızca o zaman aralığındaki odak dakikalarının 1–2 dakikada bir (arka planda 75 sn) eşitlenmesi, canlı geri sayım ve skor tablosu; süre dolduğunda kazanan ve grup toplamını içeren kalıcı özet sonuç kartı.
- **Bulut İzin & Hata Raporlama Düzeltmesi (`supabase/schema.sql`, `heatmap/bulut.py`):**
  - `authenticated` rolü için 6 Supabase tablosuna, sequence'lara ve yardımcı RLS fonksiyonlarına eksik `GRANT` izinleri ile `competitions_okuma` için `creator_id = auth.uid()` kontrolü eklendi.
  - `sb_publishable_...` anahtarıyla oturumsuz Auth isteklerinde `Authorization: Bearer` başlığı gönderimi düzeltildi, 401/403 yanıtlarındaki PostgREST `code`/`message`/`details`/`hint` ayrıntılarının gizlenmeden gösterilmesi ve eşitleme sırasında eksik profilin otomatik kurtarılması sağlandı.

## 0.8.0 (2026-12-07)

- **Veri Güvenli GitHub Otomatik Güncelleyici (`heatmap/guncelleyici.py`):**
  - Uygulama açılışında (ve Ayarlar sekmesinden manuel) GitHub Releases API (`Mswindler-Mert/Heatmap/releases/latest`) üzerinden yeni sürüm kontrolü; yeni sürüm çıktığında üst barda sade bildirim şeridi ve tek tıkla güncelleme / indirme akışı.
  - Güncelleme öncesi `data/heatmap.db` ve `config/config.toml` dosyalarının `data/yedek/` altına otomatik yedeği, `MZ` başlığı + boyut + SHA-256 doğrulaması ve hata durumunda eski `.exe`'ye otomatik geri dönüş; `.github/workflows/surum.yml` iş akışına etiket-sürüm doğrulaması ve `Heatmap.exe.sha256` üretimi eklendi.
- **Yerel-Öncelikli Bulut Katmanı & Hesap Yönetimi (`heatmap/bulut.py`, `supabase/`):**
  - Ek paket gerektirmeden standart `urllib` ile çalışan Supabase Auth (kayıt, giriş, otomatik token yenileme, çıkış) ve REST istemcisi; `supabase_url` veya giriş yapılmış hesap yoksa %100 eskisi gibi çevrimdışı/yerel çalışma.
  - Giriş yapıldığında arka planda periyodik olarak (varsayılan 5 dakikada bir), oturum bitimlerinde ve kapanışta **yalnızca günlük özet süresi**, ders/proje süre dağılımı ve isteğe bağlı kısa canlı çalışma durumu eşitlenir (pencere başlığı veya URL asla gönderilmez).
  - Faz 1 (`profiles`, `daily_summaries`, `feedback_items`) ve Faz 2 (`friendships`, `competitions`, `competition_participants`) için tam Row Level Security (RLS) korumalı PostgreSQL şeması (`supabase/schema.sql`) ve tek tıkla kurulum rehberi (`supabase/KURULUM.md`).
- **Yetkili Geri Bildirim Paneli (`tester` ve `admin` rolleri):**
  - Rolü `tester` veya `admin` olan kullanıcılara arayüzde açılan **🐞 Geri Bildirim** paneli; kategori + açıklama ile yeni bildirim gönderirken aktif sekme, seçili tema ve uygulama sürümü otomatik eklenir, `tester` kendi bildirimlerinin durumunu ve admin notunu takip edebilir.
  - `admin` rolü için tüm bildirimleri kapsayan Gelen Kutusu, durum/admin notu güncelleme ve sorunu tüm bağlamıyla Antigravity'ye yapıştırılabilir temiz metin olarak panoya kopyalayan **📋 Prompt Kopyala** düğmesi.

## 0.7.0 (2026-12-05)

- **Çalışma Serisi (Streak) & Uzun Odak Bildirimi:**
  - Kesintisiz uzun odak bloğu (varsayılan 60 dk) bitirildiğinde tek seferlik nazik Windows bildirimi (`[bildirim] uzun_odak_bildirim`, `uzun_odak_dk`; Ayarlar'dan açılıp kapatılabilir ve süresi düzenlenebilir).
  - Özet sekmesinde **Mevcut Seri**, **En Uzun Seri** ve **Bu Ay Hedef Oranı** (`tamamlanan / hedeflenen gün`) kartları (`ozet.seri_ozeti`, `GET /api/seri`).
- **Oturum Birleştirme & Manuel Çalışma Ekleme:**
  - Oturumlar sekmesinde bilgisayar dışında çalışılan süreler (kütüphane, defter, fiziksel kitap) için **Manuel Çalışma Ekle** formu (tarih, süre, isteğe bağlı başlangıç saati, ders/proje etiketi, not).
  - Veritabanına mevcut oturumlarla çakışmayacak şekilde `manuel` kaynağıyla işlenir (`POST /api/oturumlar/manuel`, `DELETE /api/oturumlar/{id}`); tüm özet, ısı haritası, seri, ders/proje hedefleri ve dışa aktarma hesaplarına otomatik dahil olur.
- **Hızlı Arama & Filtreleme (Oturumlar):**
  - Oturumlar sekmesinde ders/proje, kategori, durum veya uygulama/site/not metnine göre anlık istemci taraflı arama ve filtreleme; `/api/oturumlar` yanıtına `gorunen_ad` ve `kategori` alanları eklendi.

## 0.6.0 (2026-12-05)

- **Saat × Gün Verimlilik Isı Haritası:** Özet sekmesinde haftanın günleri (Pzt–Paz) × 2'şer
  saatlik dilimler (00:00–24:00) odak yoğunluğu matrisi ve "En verimli çalışma aralığın" özeti
  (`GET /api/saat-gun-matrisi`, `ozet.saat_gun_matrisi`, `Depo.gun_saat_matrisi`).
- **Otomatik Ders / Proje Eşleştirme Kuralları (`[proje_kurallari]`):** Ayarlar sekmesindeki
  tablo düzenleyiciye eklenen "Ders / Proje Kuralları" ile pencere başlığında, sekme adında veya
  IDE klasöründe geçen anahtar kelimeler manuel etiket kapalıyken oturumu otomatik olarak ilgili
  derse/projeye atar (`tomlkit` ile yorumları koruyarak kaydedilir ve yeniden başlatmadan uygulanır).
- **Masaüstü `/dashboard` Güncellemesi:** Aktif Odak Zamanlayıcısı (Pomodoro) geri sayımı,
  haftalık toplam hedef ilerleme çubuğu ve tanımlı ders/proje haftalık hedef ilerleme çubukları
  eklendi (5 temanın CSS değişkenleriyle uyumlu).
- **Tarih Aralıklı Veri Dışa Aktarma:** Ayarlar sekmesinde tarih aralığı seçici + hızlı
  aralık düğmeleriyle Günlük CSV, Oturumlar CSV ve Markdown özet (`.md`) tek tıkla indirme;
  Oturumlar sekmesinde seçili gün için hızlı CSV / MD indirme (`GET /api/disa-aktar/ozet.md`).

## 0.5.0 (2026-12-05)

- **Ders / Proje haftalık hedefleri & geri sayım (şema v7):** Kayıtlı her ders/proje
  etiketi için isteğe bağlı haftalık saat hedefi ve yaklaşan sınav/teslim tarihi
  tanımlanabilir (`POST /api/proje/hedef`, `GET /api/proje/hedefler`); Özet sekmesinde
  haftalık ilerleme çubukları ve kalan gün geri sayım rozetleri gösterilir.
- **Odak Zamanlayıcısı (Pomodoro / Derin Çalışma):** Web arayüzü ve kayan Mini Sayaç
  arasında ortak çalışan, aktif ders/proje etiketiyle bağlantılı başlat/duraklat/devam/sıfırla/atla
  destekli zamanlayıcı (`heatmap/odak.py`, `GET/POST /api/odak`; 25/5, 50/10 ve özel süre);
  odak ve mola bitiminde sessiz Windows bildirimi gösterir.
- **Haftalık Kıyaslama Özeti:** Özet sekmesinde geçen hafta ile bu haftanın toplam çalışma
  süresi değişimini (%), en uzun kesintisiz odak bloğunu ve en aktif ders/projeyi gösteren
  kıyaslama kartı (`GET /api/ozet/kiyaslama`).

## 0.4.0 (2026-12-05)

- **Beş göz yormayan tema ve tam görsel bütünlük:** Gece Mürekkebi, Sıcak Kâğıt, Orman & Yosun,
  Karbon & Ateş ve Retro Amber (Gruvbox) temaları; ana arayüz, masaüstü duvar kâğıdı paneli
  (`/dashboard`) ve 1080×1920 paylaşım kartlarında tam uyumlu çalışır.
- **Yenilenen masaüstü paneli (`/dashboard`):** 5 tema seçici (`?tema=` adresi ve ana arayüzle
  canlı eşitleme), aktif ders/proje rozeti ve günlük ders & proje dağılımı.
- **Paylaşım kartı temaları ve proje dökümü:** Hikâye boyutundaki paylaşım kartlarında 5 temadan
  seçim yapılabilir ve alt listede "Ders ve projeler" (`liste=proje`) gösterilebilir.
- **Lisans:** Proje MIT lisansı (`LICENSE`) ile lisanslandı.
- **Ders / Proje bazlı takip (şema v6):**
  - VS Code, Antigravity, Cursor, Windsurf, JetBrains ve Visual Studio başlıklarından açık
    proje/klasör adını kendiliğinden yakalama (`heatmap/proje.py`).
  - Web arayüzünün üstünde ve kayan mini sayaçta (`🏷`) tek tıkla aktif ders/proje seçici;
    manuel etiket açıkken `bosta` dışındaki tüm oturumlara (deftere çalışma/kamera dahil)
    yazılır, kapalıyken otomatik IDE projesi kullanılır.
  - Oturumlar sekmesinden geçmiş oturumların etiketini sonradan düzenleyebilme ve Özet
    sekmesinde gün/hafta/ay bazında Ders & Proje dağılımı.
- **Karar Bekleyenler hızlı temizlik:** `↑`/`↓` ile satır seçip `C` (Çalışmaydı) ve `D` (Çalışma değildi)
  tuşlarıyla hızlı karar verme; seçilebilir güven eşiğiyle (%70–%95) tahminleri önizlemeli ve onaylı
  olarak tek seferlik toplu uygulama (kalıcı kural eklemez).
- **Ayarlar tablo düzenleyicisi:** `[adlar]`, `[siteler]` ve `[kategoriler]` tabloları artık
  Ayarlar sekmesinden aranabilir, eklenebilir ve düzenlenebilir; değişiklikler `config.toml`'daki
  diğer ayar ve yorumları bozmadan kaydedilir ve yeniden başlatmadan uygulanır.
- **Kayan mini masaüstü sayacı:** İstediğin zaman sistem tepsisinden veya arayüzün sol
  menüsünden açıp kapatabileceğin, her zaman üstte duran, sürüklenebilir, yarı saydam küçük
  sayaç penceresi (günlük hedef çubuğu ve dahili odak kronometresiyle; pencere başlığı içermez).
- **Masaüstü bildirimleri:** Günlük hedefine ulaştığında ve zincirin sürüyorsa akşam (varsayılan
  22:00) hedefe kalan süreyi hatırlatan sessiz Windows bildirimleri (`[bildirim]`).
- **Zinciri Kırma:** Günlük hedefine ulaştığında sürükle-bırak (veya tıkla-tak) ile zincire yeni
  halka takma, isteğe bağlı "Otomatik tak", yoğun günler için bronz kurtarma halkası, 7 ardışık
  tam halkada kazanılan gümüş kalkan halkası ve kilometre taşı renkleri (şema sürümü 5).
- **En verimli saatlerin:** Son 7/30/90 günde çalışma süresinin 24 saate dağılımı ve en güçlü
  odak dilimi.
- **Tıklanabilir grafikler:** Isı haritası, haftalık grafik veya zincirde bir güne tıklayınca
  doğrudan Oturumlar sekmesi o günle açılır.
- **Kâğıt & Mürekkep arayüz tasarımı (+ Gece modu):** Sıcak noktalı defter zemini, keskin
  mürekkep çerçeveler, dolgun renkli günlük hedef/zincir bloğu, gerçek iç içe geçen SVG zincir
  halkaları ve tek tıkla Gece Mürekkebi teması; 5 net sekme (Özet, Oturumlar, Karar Bekleyenler,
  Paylaşım Kartı, Ayarlar).
- Veritabanı şeması artık numaralı sürümlerle güncelleniyor; eski bir veritabanı açılınca eksik
  adımlar sırayla ve önce yedek alınarak uygulanıyor (`data/yedek/heatmap-gocmeden-once-*.db`).
- Tarih aralığı sorguları için yeni dizin.
- **Ayarlar sayfası:** günlük hedef, süreler, uygulama ve site listeleri, kart yazısı gibi ayarlar
  arayüzden değiştirilebiliyor; `config.toml`'daki yorumlar korunuyor, eski hâli yedekleniyor ve
  değişiklik yeniden başlatmadan uygulanıyor.
- `baslat.bat`, `requirements.txt` değiştiğinde paketleri kendiliğinden kuruyor.
- **Öğrenen tahmin:** düzelttiğin tarayıcı başlıklarındaki kelimelerden öğrenen yerel model; karar
  bekleyen başlıklar için "Tahmin: çalışma %87" önerisi gösterir. İstersen ayarlardan, yeterince emin
  olduğu başlıklarda kendisi karar vermesi de açılabilir (varsayılan kapalı).
- **Karar bekleyenler:** bütün günlerde hâlâ belirsiz olan başlıklar ve uygulamalar tek listede, en
  çok zaman alandan başlayarak; bir tıkla o başlığın bütün oturumlarına karar verilir.
- **Python kurmadan kullanım:** `paketle.py` ile tek dosya `Heatmap.exe`; ayar ve veriler `.exe`'nin
  yanındaki `config/` ve `data/` klasörlerinde tutulur. `v*` etiketiyle GitHub'da otomatik derlenip
  Sürüm'e eklenir.
- **Günlük zaman çizelgesi:** "Oturumlar" kartının üstünde seçili günün saat saat renkli şeridi
  (çalışma / belirsiz / çalışma değil / başında değil); üzerine gelince uygulama ve süre görünür.

## 0.3.0 (2026-11-21)

**Yeni**

- **Kamera modülü (deneysel, varsayılan kapalı):** ayrı süreçte çalışan kamera işçisi; masadaysan
  klavyeye dokunmasan da sayaç durmaz, kalkınca durur ve kalkış anına geri çekilir; uzun süre aşağı
  bakınca süre "belirsiz" olur. Arayüzde ve tepside aç/kapat, 6 saniyelik kalibrasyon. Görüntü
  kaydedilmez ve gönderilmez. Gerçek kamerayla henüz denenmedi.
- **Sağlık verisi:** adım, egzersiz ve uyku elle girilebilir; haftalık grafikte görünür,
  `/api/gunluk` çalışma süresiyle birlikte döndürür.
- **Kategoriler:** dökümde ve paylaşım kartında süre Kod, Yapay zekâ, Belge ve not, Video ve kurs,
  İletişim gibi gruplara göre gösterilebilir (`[kategoriler]`).
- **Paylaşım kartı:** panoya kopyala, alttaki listeyi uygulama/kategori/hiç seçme, sol üstteki
  yazıyı değiştirme (`[kart] ust_metin`).
- **CSV dışa aktarma:** günlük özet ve oturumlar, Türkçe Excel'de doğrudan açılır.
- **Günlük otomatik yedek:** `data/yedek/` altında son 7 gün.
- **Düzeltme ekranı:** düzeltmeyi geri alma, 1 dakikadan kısa oturumları gizleme.

**İyileştirme**

- Microsoft Store uygulamaları (Ayarlar, Hesap Makinesi...) gerçek adlarıyla tanınır.
- Ayar dosyasında yazım hatası ya da yanlış türde değer varsa program yine açılır, sorunu
  arayüzün üstünde gösterir.
- Açılışta ya da çalışırken çökme olursa hata günlüğe yazılır ve bir uyarı penceresi çıkar.
- Kod taraması (`ruff`) ve API testleri; GitHub'da her push'ta Windows üzerinde çalışır.

## 0.2.0 (2026-11-21)

**Yeni**

- Proje adı **Heatmap** oldu (paket `heatmap`); eski `ders_takip.db` ilk açılışta taşınır.
- **Son 12 ay ısı haritası** (GitHub katkı grafiği gibi) ve seri istatistikleri.
- **Paylaşım kartı:** Instagram güvenli alanı, geçmiş tarih, aylık (takvim) ve yıllık kartlar.
- **Windows açılışında otomatik başlatma** (arayüz ve tepsi menüsünden aç/kapat).
- **Brave/Chrome eklentisi:** site adı ve sekmenin ses durumu; duraklatılmış video artık
  izleniyor sayılmaz; siteye göre kurallar ve "bu siteyi hep böyle say".
- **Masaüstü dashboard'u** (`/dashboard`): duvar kâğıdı araçları için sade panel.

**Güvenlik**

- Veri değiştiren istekler `X-Heatmap` başlığı ister; başka web siteleri tarayıcın üzerinden
  Heatmap'e gizlice istek gönderemez.

## 0.1.0 (2026-11-16)

İlk sürüm ("Ders Takip" adıyla).

- Aktif pencere, sekme başlığı ve klavye/fare boşta kalma dedektörleri; tolerans süreli karar motoru.
- SQLite kaydı, düzeltme ekranı ve düzeltmelerden öğrenme.
- Okunabilir uygulama adları, siteye göre döküm, günlük hedef ve seri.
- 1080×1920 günlük/haftalık paylaşım kartı.
- Koyu temalı web arayüzü, sistem tepsisi, JSON API, `baslat.bat`.
