# Heatmap Mobil: tasarım

Durum: **onaylandı (2026-12-19).** Aşama 1 (birleşik süre), Aşama 2 (bulut tablosu + çekici) ve Aşama 3 (arayüz) ✅; sıradaki Aşama 4 (Android uygulaması). Bkz. Bölüm 8.

Amaç: Samsung tablette (sonra istersen telefonda) ders için kullandığın uygulamalardaki süreyi
(önce Samsung Notes) otomatik ölçmek ve bilgisayardaki Heatmap süresine **çift saymadan** eklemek.
Ana süre hesabı Heatmap'te (bilgisayarda) kalır; telefon uygulaması yalnızca "hangi ders uygulaması,
ne zaman başladı, ne zaman bitti" bilgisini buluta bırakır.

```
Tablet (Heatmap Mobil)                Supabase (aynı proje)              Bilgisayar (Heatmap)
UsageStats olayları  ──►  oturumlar ──►  public.cihaz_oturumlari  ──►  oturumlar (kaynak="tablet")
(paket + zaman)           (15 dk'da bir)   (yalnızca sahibi okur)        (5 dk'da bir çekilir)
                                                                          │
                                                       süre = zaman aralıklarının BİRLEŞİMİ
                                                       (seri, zincir, hedef, yarış, bulut özeti)
```

---

## 1. Uygulama nerede, adı ne, CheckPaper'dan ne alınacak

- **Yer:** Heatmap reposunda `android/` klasörü. Python kodundan tamamen ayrı bir Gradle projesi;
  Python testleri ve `.exe` paketlemesi ondan etkilenmez.
- **Paket adı (applicationId):** önerim `io.github.mswindlermert.heatmap`. Kurulduktan sonra
  değiştirilemez (değişirse ayrı bir uygulama sayılır), Play Store'da da benzersiz olması gerekir;
  GitHub kullanıcı adından türetilen bu ad başkasıyla çakışmaz. Görünen ad: **Heatmap Mobil**.
- **Teknik:** Kotlin, `minSdk 28`, `targetSdk 35`, ek arayüz/HTTP kütüphanesi yok (yalnızca
  `androidx.work`). Sürümler CheckPaper ile aynı (AGP 8.9.1, Kotlin 2.1.0, Gradle 8.12.1, JDK 17).
- **CheckPaper'a bağımlılık yok.** Aşağıdaki dosyalar **kopyalanıp uyarlanacak**; her dosyanın başına
  "CheckPaper'dan uyarlandı" notu düşülecek. CheckPaper reposunda hiçbir şey değişmeyecek.

| CheckPaper dosyası | Heatmap Mobil'de | Değişiklik |
|---|---|---|
| `UsageOlayKaynagi.kt` | aynı ad | Sabit liste yerine kullanıcının seçtiği ders uygulamalarını süzer |
| `OturumToplayici.kt` | aynı ad | Mantık aynı (ekran kapanınca oturum biter, 5 sn'lik boşluklar birleşir, tek oturum en çok 6 saat); kategori hep `ders` |
| `Uygulamalar.kt` | `DersUygulamalari.kt` | Varsayılan liste + kullanıcı listesi + **yasaklı liste** (YouTube) |
| `Esitleyici.kt` | aynı ad | Tarama penceresi mantığı aynı (ilk sefer 36 saat, sonra son başarılı eşitlemeden 2 saat öncesi, en çok 3 gün); gönderim Edge Function yerine PostgREST'e |
| `Payload.kt` | aynı ad | Oturum kimliği `sha256("hm-v1|cihaz_id|paket|başlangıç_ms")` |
| `AnahtarSifreleyici.kt` | aynı ad | Aynı (Android Keystore, AES-256-GCM); cihaz anahtarı yerine **yenileme jetonu** saklar |
| `Sistem.kt` (bir kısmı) | aynı ad | Yalnızca `KullanimIzni`, `PilKisitlamasi`, HTTP istemcisi ve WorkManager işçisi |
| `CihazAcilisAlicisi.kt` | aynı ad | Aynı (açılışta eşitleme planını kurar) |
| `.github/workflows/android.yml` | aynı ad | Yalnızca `android/` değişince çalışır; birim testi + lint + APK |

Alınmayacaklar: Health Connect, widget, duvar kâğıdı, limit bildirimleri, hedef ekranı, cihaz anahtarı
ile eşleştirme. Bunlar CheckPaper'ın işi.

## 2. Hangi uygulamalar "ders" sayılır

- **Varsayılan liste:** yalnızca Samsung Notes (`com.samsung.android.app.notes`; tahmin, cihazda
  doğrulanacak, bkz. Bölüm 9).
- **Kullanıcı listeyi düzenleyebilir: evet.** Uygulamada "Ders uygulamaları" ekranı, tablette kurulu
  (başlatıcıda görünen) uygulamaları ad + **paket adı** ile listeler; işaretlediklerin ders sayılır.
  Paket adı göründüğü için Samsung Notes'un gerçek adını da bu ekrandan doğrularız.
  Liste **yalnızca tablette** durur, buluta gitmez.
- **YouTube hiçbir zaman ders sayılmaz.** Üç katmanda engellenir:
  1. Uygulama: yasaklı paketler (`com.google.android.youtube`, `com.google.android.apps.youtube.*`,
     YouTube Kids/Music) listede işaretlenemez.
  2. Bulut: tablo kuralı (`CHECK`) bu paketleri reddeder.
  3. Bilgisayar: içe aktarıcı bu paketleri sessizce atlar.
- **Tarayıcılar** (Samsung Internet, Chrome) listede seçilebilir ama uyarıyla: tarayıcı içinde hangi
  sitenin açık olduğunu bilmiyoruz (URL okumuyoruz), yani tarayıcıdaki her şey ders sayılır.
- Liste ayrıca bilgisayarda düzeltilebilir: bir tablet oturumunu Heatmap'te "çalışma değil" diye
  düzeltirsen o oturum süreden düşer (mevcut düzeltme sistemi).

## 3. Bulut: yeni tablo `public.cihaz_oturumlari`

`supabase/schema.sql` sonuna yeni bölüm; betik tekrar çalıştırılabilir kalır
(`CREATE TABLE IF NOT EXISTS`, `ADD COLUMN IF NOT EXISTS`, `DROP POLICY IF EXISTS` + `CREATE POLICY`).

```sql
CREATE TABLE IF NOT EXISTS public.cihaz_oturumlari (
    user_id     uuid NOT NULL DEFAULT auth.uid() REFERENCES public.profiles(id) ON DELETE CASCADE,
    id          text NOT NULL CHECK (id ~ '^[0-9a-f]{64}$'),      -- tabletin ürettiği SHA-256 kimlik
    cihaz_id    uuid NOT NULL,                                    -- kurulumda rastgele üretilir
    cihaz_adi   text NOT NULL CHECK (char_length(cihaz_adi) BETWEEN 1 AND 60),   -- "Galaxy Tab S9"
    cihaz_turu  text NOT NULL CHECK (cihaz_turu IN ('tablet', 'telefon')),
    kategori    text NOT NULL DEFAULT 'ders' CHECK (kategori = 'ders'),
    uygulama    text NOT NULL CHECK (char_length(uygulama) <= 150
                    AND uygulama ~ '^[A-Za-z][A-Za-z0-9_]*(\.[A-Za-z0-9_]+)+$'
                    AND uygulama !~ '^com\.google\.android\.(youtube|apps\.youtube)'),
    baslangic   timestamptz NOT NULL,
    bitis       timestamptz NOT NULL,
    updated_at  timestamptz NOT NULL DEFAULT now(),               -- mevcut updated_at_yenile() tetikleyicisi
    PRIMARY KEY (user_id, id),
    CHECK (bitis > baslangic AND bitis - baslangic <= interval '6 hours')
);
CREATE INDEX IF NOT EXISTS idx_cihaz_oturumlari_guncelleme ON public.cihaz_oturumlari (user_id, updated_at);
```

- **RLS:** okuma, ekleme, güncelleme, silme → yalnızca `user_id = auth.uid()`. Admin, arkadaş ya da
  yarış rakibi okuyamaz (`arkadas_mi()` / `admin_mi()` bu tabloda hiç geçmez). `anon` rolüne hiçbir yetki
  yok (`REVOKE ALL ... FROM anon`).
- **Neden `kategori` yalnızca `ders`?** Tablet yalnızca ders oturumu gönderir (en az veri ilkesi).
  Sütun ileride başka kategori gerekirse diye duruyor; o gün kural koşullu `ALTER` ile genişletilir.
- **Tekrar gönderim zararsız:** kimlik (cihaz + paket + başlangıç) sabit olduğu için süren bir oturum
  her eşitlemede aynı satırı günceller (`on_conflict=user_id,id`, `merge-duplicates`); kopya oluşmaz.
- **Giriş:** Heatmap bulut hesabıyla aynı e-posta + şifre (Supabase Auth,
  `/auth/v1/token?grant_type=password`). **Şifre saklanmaz**; yalnızca yenileme jetonu Keystore ile
  şifrelenip saklanır, her eşitlemede yenilenir. "Çıkış yap" jetonu siler.
- **Supabase adresi ve anon anahtarı:** APK derlenirken GitHub Actions değişkenlerinden
  (`HEATMAP_SUPABASE_URL`, `HEATMAP_SUPABASE_ANON_KEY`) gömülür; anon anahtarı zaten herkese açık
  bir anahtardır (güvenliği RLS sağlar). Tablette uzun anahtarı elle yazmamak için. Uygulamada
  "Gelişmiş" altında elle değiştirme alanı da olur.
- Saklama süresi: ilk sürümde satırlar bulutta kalır; tablette "Buluttaki tablet verimi sil" düğmesi
  (yalnızca kendi satırların) olur.

## 4. Bilgisayar tarafı

### 4.1 Çekme
- Yeni modül `heatmap/mobil.py` (`MobilCekici`), `checkpaper.py` düzeninde: zaman parametre,
  durum `data/mobil_senkron.json` (kullanıcı bazlı, atomik), hata takip döngüsünü durdurmaz.
- `BulutSenkronlayici` her turda (5 dk) çağırır; `updated_at`'e göre son çekişten (10 dk pay ile)
  sonra değişen satırları ister. İlk açılışta son 14 gün.
- Yeni ayar: `[bulut] mobil_oturumlari_cek = false` (varsayılan kapalı, `config.ornek.toml`'a da
  eklenir, Ayarlar sayfasından açılır).
- Doğrulama (buluttan gelen veriye güvenmeyiz): paket adı biçimi, YouTube yasağı, 0 < süre ≤ 6 saat,
  bitiş ≤ şimdi + 15 dk; uymayan satır atlanır ve günlüğe yazılır.

### 4.2 Yerel kayıt
- `oturumlar` tablosuna yazılır: `kaynak = "tablet"` (ya da `"telefon"`), `hukum = "ders"`,
  `uygulama = paket adı`, `aciklama = cihaz adı`, `baslik = NULL` (tablet başlık göndermez).
- **Şema taşıması v9** (`GOCLER` sonuna): `oturumlar.dis_kimlik TEXT` sütunu ve
  `dis_kimlik IS NOT NULL` için benzersiz dizin. Aynı tablet oturumu ikinci kez gelirse yalnızca
  `bitis` güncellenir; senin düzeltmen (`duzeltme`) ve proje etiketin korunur.

### 4.3 Çift saymama: süre = aralıkların birleşimi
Bugün bütün süre hesapları `depo.py`'deki birkaç fonksiyondan geçiyor ve süreleri düz topluyor.
Bilgisayar oturumları kendi aralarında çakışmadığı için bu şimdiye kadar doğruydu; tablet gelince
değil. Çözüm tek yerde:

- `depo.py`'ye `_ders_parcalari(baslangic, bitis)` yardımcısı: aralıktaki çalışma oturumlarını
  öncelik sırasıyla (1. bilgisayar, 2. manuel kayıt, 3. tablet/telefon) dolaşır, her oturumdan
  **daha önce sayılmış dakikaları kesip** yalnızca yeni kısmı döndürür.
- Örnek: bilgisayar 14:00-15:00 + tablet 14:40-15:20 → tablet parçası 15:00-15:20 → **80 dk**.
  Tablet 13:00-16:00 + bilgisayar 14:00-15:00 → tablet 13:00-14:00 ve 15:00-16:00 olarak sayılır → 180 dk.
- Bu yardımcıyı kullanacak fonksiyonlar: `aralik_ders_ozeti` / `ders_suresi`, `gunluk_sureler`,
  `gunluk_proje_sureleri`, `uygulama_dokumu`, `proje_dokumu`, `en_uzun_ders_blogu`,
  `_saatlik_matris_ham`. Seri, zincir, günlük/haftalık hedef, bulut günlük özeti ve yarış skoru bu
  fonksiyonlardan beslendiği için **kendiliğinden** birleşik süreyi kullanır.
- Çakışan dakikalar döküm tablosunda bilgisayardaki uygulamaya yazılır (öncelik ondadır).
- Algoritma O(n log n) (sıralama + ikili arama); 1 yıllık ısı haritasında da hızlı kalır.
- Yan etki (bilerek): saatini elle seçtiğin bir **manuel** kayıt bilgisayar oturumuyla çakışıyorsa
  bugün iki kez sayılıyor; bundan sonra sayılmaz.

### 4.4 Diğer yerler
- **CheckPaper eşitlemesi:** tablet oturumları CheckPaper'a "PC kullanımı" diye **gönderilmez**
  (`checkpaper._AKTIF_OLMAYAN_KAYNAKLAR`'a eklenir).
- **Uzun odak bildirimi** yalnızca bilgisayar bloklarına bakar (manuel gibi tablet de hariç).
- **Arayüz:** Oturumlar listesinde "Tablet" rozeti (Manuel rozeti gibi), zaman şeridinde tablet
  oturumları ayrı ince bir alt şeritte, dökümde paket adı yerine okunabilir ad (`[adlar]` tablosuna
  `"com.samsung.android.app.notes" = "Samsung Notes"` örneği), Ayarlar'da aç/kapat + son çekim durumu.
  Metinler `textContent` ile basılır.
- Paylaşım kartı ve dashboard değişmez (zaten yalnızca `Adlandirici.etiket()` kullanıyorlar; tablet
  oturumunda başlık hiç yok).
- Takipçinin henüz veritabanına yazılmamış son birkaç saniyesi (canlı sayaç) birleşime girmez;
  en fazla birkaç saniyelik geçici fark, oturum yazılınca düzelir.

## 5. Boşta kalma

Kod yok. Tabletin **ekran zaman aşımını 2-3 dakikaya** ayarlarsın; ekran kapanınca (`SCREEN_NON_INTERACTIVE`)
açık oturum o anda biter (CheckPaper mantığı). Samsung'da "Akıllı bekleme / bakarken ekranı açık tut"
gibi bir ayar açıksa kapatman gerekir, yoksa bakmadan duran ekran da sayılabilir.
Bilinen sınır: 2 dk dokunmadan PDF okursan ekran kararır ve oturum orada biter; ekranı açınca yenisi başlar.

## 6. Gizlilik

- Buluta giden **tek şey**: paket adı, başlangıç/bitiş zamanı, cihaz adı/türü, rastgele cihaz kimliği.
- Uygulama içeriği, not metni, dosya adı, pencere başlığı, URL, konum, kişiler **okunmaz**.
- **Erişilebilirlik izni kullanılmaz**; ekran okunmaz. Tek özel izin "Kullanım erişimi"
  (`PACKAGE_USAGE_STATS`): yalnızca "hangi uygulama ön planda, ne zaman" bilgisini verir.
- Ders listesinde olmayan uygulamaların olayları tablette okunur ama **hiç kaydedilmez ve gönderilmez**.
- Veri yalnızca senin hesabına yazılır; arkadaşların ve admin göremez (arkadaşlar yalnızca bugünkü gibi
  günlük toplamı görür, tablet ayrıntısını değil).
- `android/README.md` ve Heatmap `README.md`'deki bulut gizlilik tablosunda açıkça yazılacak;
  uygulama içinde de "Ne gönderiliyor?" ekranı olacak.

## 7. Uygulamanın ekranları (tek etkinlik, sade)

1. **Giriş:** e-posta + şifre → Giriş yap. (Hesap açma yok; hesap Heatmap'ten açılır.)
2. **Ana ekran:** kullanım erişimi durumu + "Ayarları aç" kısayolu; pil kısıtlaması durumu + kısayol;
   ders uygulamaları özeti; son başarılı eşitleme ve son hata; **Şimdi eşitle**; bugün tablette
   ölçülen ders süresi (yerel, bilgi amaçlı); Çıkış yap.
3. **Ders uygulamaları:** kurulu uygulamalar (ad + paket adı) ve onay kutuları; YouTube kilitli.
4. **Ne gönderiliyor?:** gizlilik metni.

Eşitleme: WorkManager ile 15 dakikada bir (ağ varken), açılışta, uygulama açılınca ve düğmeyle.
Kalıcı bildirim yok.

## 8. İş planı (her aşama ayrı commit'ler; Actions yeşil olmadan sonrakine geçilmez)

| Aşama | Ne yapılır | Nasıl test edilir | Senin yapacağın |
|---|---|---|---|
| **1. Birleşik süre (PC)** | Şema v9 (`dis_kimlik`), `_ders_parcalari`, depo fonksiyonlarının buna geçmesi, `depo.mobil_oturum_yaz`, CheckPaper/bildirim hariç tutmaları | Birim testleri: 80 dk örneği, iç içe, tablet-tablet çakışması, düzeltilmiş tablet oturumu, tekrar içe aktarma, eski veritabanından v9'a taşıma; mevcut bütün testler aynen geçmeli | Yok |
| **2. Bulut tablo + çekici** | `schema.sql` bölümü, `heatmap/mobil.py`, `BulutSenkronlayici` bağlantısı, `[bulut] mobil_oturumlari_cek` ayarı | Sahte HTTP ile testler (doğrulama, YouTube atlama, sayfalama, hata), şemayı iki kez çalıştırma kontrolü | Supabase SQL Editor'de `schema.sql`'i bir kez çalıştırmak |
| **3. Arayüz** | Tablet rozeti, alt şerit, Ayarlar alanı, okunabilir adlar, CHANGELOG + sürüm | Geçici veritabanıyla 8766 portunda önizleme ve ekran görüntüsü | Heatmap'i yeniden başlatmak |
| **4. Android uygulaması** | `android/` projesi, Kotlin kodu, birim testleri, `android.yml` iş akışı, `android/README.md` | JVM birim testleri (oturum toplama, kimlik, YouTube yasağı, eşitleyici sahte istemciyle), lint, Actions'ta APK | GitHub'a `HEATMAP_SUPABASE_URL` / `HEATMAP_SUPABASE_ANON_KEY` değişkenlerini eklemek (isteğe bağlı: imza anahtarı secret'ları) |
| **5. Cihazda deneme** | Gerçek kullanımla ayar | Bir gün tablet + PC; Heatmap'teki toplam elle hesapla karşılaştırılır | Aşağıdaki liste |

**Tablette yapman gerekenler (Aşama 5):**
1. Actions'tan APK'yı indirip tablete kur ("Bilinmeyen kaynaklardan yüklemeye izin ver").
2. Heatmap bulut hesabınla giriş yap.
3. "Kullanım erişimi" iznini ver (uygulamadaki kısayol Ayarlar'da doğru sayfayı açar).
4. Pil: Ayarlar › Uygulamalar › Heatmap Mobil › Pil › **Kısıtlanmamış**; Samsung'un "uyku moduna
   alınan uygulamalar" listesinde olmadığından emin ol. (Kısıtlı kalırsa veri kaybolmaz, uygulamayı
   açınca son 3 gün gönderilir; yalnızca gecikir.)
5. Ekran zaman aşımı: Ayarlar › Ekran › **2 dakika**.
6. Ders uygulamaları ekranında Samsung Notes'un paket adını kontrol et, başka ders uygulaman varsa işaretle.
7. Bilgisayarda Heatmap Ayarlar › Bulut › "Tablet oturumlarını çek"i aç.

## 9. Doğrulanmamış varsayımlar (❓)

- ❓ Samsung Notes paket adı `com.samsung.android.app.notes` (uygulamanın listesinden doğrulanacak).
- ❓ Samsung One UI, WorkManager'ın 15 dakikalık işini "Kısıtlanmamış" pil ayarında düzenli çalıştırıyor
  mu (CheckPaper'da aynı yapı var; onun deneyimi bakılacak).
- ❓ Samsung Notes'ta kalemle yazarken ekranın kararmaması (dokunma etkileşim sayılır; beklenen bu).
- ❓ Bilgisayarda Supabase PostgREST'in `updated_at` süzgecinin, tetikleyici ile güncellenen satırları
  kaçırmaması (10 dk pay bu yüzden).
- ❓ Android SDK bu bilgisayarda kurulu değil; APK yalnızca GitHub Actions'ta derlenecek.
