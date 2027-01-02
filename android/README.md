# Heatmap Mobil (Android ve Tablet Eşlikçisi)

`Heatmap Mobil`, Android tablet ve telefonlarda **yalnızca kullanıcının seçtiği ders uygulamalarında** (varsayılan: *Samsung Notes*) ekran açıkken geçen çalışma süresini ölçüp masaüstü Heatmap'in Supabase bulut hesabına (`public.cihaz_oturumlari`) eşitleyen yalın, gizlilik öncelikli yardımcı uygulamadır.

Python masaüstü uygulamasından tamamen bağımsız bir Gradle projesidir (`android/`).

---

## 1. Mimari Özet

| Dosya | Görev |
|---|---|
| `DersUygulamalari.kt` | Seçilebilir paket doğrulaması (`<= 150` karakter), varsayılan Samsung Notes, tarayıcı uyarısı ve **kesin YouTube engeli** (`com.google.android.youtube*`, `com.google.android.apps.youtube*`). |
| `OturumToplayici.kt` | `UsageEvents` akışından ders oturumlarını çıkarır; ekran kapanınca/başka uygulamaya geçilince oturumu hemen bitirir, `<= 5 sn` iç geçiş boşluklarını birleştirir, `> 6 saat` blokları veri kaybetmeden 6 saatlik parçalara böler. |
| `Payload.kt` | Deterministik satır kimliği (`sha256("hm-v1\|cihazId\|paket\|baslangicMs")`), kontrol karaktersiz cihaz adı (`<= 60`), UTC ISO-8601 zaman damgası ve şema doğrulayıcısı. |
| `Esitleyici.kt` | İlk eşitlemede son `36 saat`, sonrakilerde `sonBasarili - 2 saat` (en çok `3 gün`) penceresini tarar; bu an bir oturumun ortasına düşerse oturumun başından başlar (uzun oturum bölünmez); satırları `100`'lük gruplar halinde gönderir; ağ hatasında ve kullanım izni yokken imleci ilerletmez. Bulut silme, kuyruk temizleme ve hesap değişiminden öncesini yeniden taramaz. |
| `UsageOlayKaynagi.kt` | `UsageStatsManager.queryEvents` okuyucusu. Ders listesinde olmayan uygulamaların paket adını sınıf dışına bile çıkarmaz (`paket = null`). |
| `AnahtarSifreleyici.kt` | `refresh_token` değerini donanım destekli **Android Keystore (`AES-256-GCM`)** ile şifreler. Kullanıcı şifresi hiçbir zaman saklanmaz. |
| `SupabaseIstemci.kt` | Ek kütüphanesiz (`HttpURLConnection`, yalnızca `HTTPS`, `15 sn` zaman aşımı) Supabase Auth + PostgREST istemcisi (`sb_publishable_...` anahtar uyumlu). |
| `Sistem.kt` / `CihazAcilisAlicisi.kt` | Kullanım erişimi kontrolü, pil kısıtlaması kontrolü, `smallestScreenWidthDp >= 600` ile `tablet` / `telefon` tespiti ve `WorkManager` ile 15 dakikada bir arka plan eşitlemesi (ağ yoksa oturumlar yalnızca cihazdaki kuyruğa alınır). |
| `MainActivity.kt` | Tek etkinlikte 7 görünüm: *Giriş*, *Ana ekran* (bugünkü süre, hedef, şehir, uygulamalar), *Ayarlar*, *Ders uygulamaları*, *Ne gönderiliyor?*, *Bugün ölçülenler* ve *Eşitleme günlüğü*. Tablette (`sw600dp`) içerik 680 dp ile sınırlanıp ortalanır. |
| `SehirGorunumu.kt` | Ana ekrandaki şehir çizimi: her bina bir uygulama, her yanan pencere 5 dakika, ay günlük hedefle dolar. Hesap kısmı (`SehirHesabi`) saf JVM, birim testli. |
| `CevrimdisiKuyruk.kt` | Aşama 4.5. Oturumları ağ isteğinden **önce** yerel JSON kuyruğuna alır (en çok 500 satır, 14 gün); ağ yokken ya da `UsageStatsManager` eski olayları budasa bile veri kaybolmaz. Aynı oturum uzarsa güncellenir, kısalırsa ezilmez; yalnızca başarıyla giden paket kuyruktan düşer. |
| `GunlukOzetHesabi.kt` | Aşama 4.5. Mantıksal gün (varsayılan `04:00`, Heatmap/CheckPaper ile aynı) penceresi, örtüşmeyen toplam süre, `>= 25 dk` derin odak blokları ve uygulama başına döküm. Yalnızca cihazda gösterilir. |
| `DersSuresiWidget.kt` | Ana ekran widget'ı: bugünkü süre, günlük hedefin durumu (tutunca dolunay), son eşitleme/bekleyen. Ağdan veri çekmez; 30 dk'da bir, her arka plan eşitlemesinde ve uygulama açılınca yenilenir. |
| `EsitlemeGunlugu.kt` | Aşama 4.5. Son 30 eşitleme denemesinin (başarılı/hata/atlandı, gönderilen ve bekleyen sayısı) yalnızca cihazda tutulan günlüğü; jeton ve şifre içermez, çıkışta silinir. |
| `OzetMetni.kt` | Aşama 4.5. Süre/odak/widget/filtre metinleri için saf JVM bicimleyiciler (birim testli). |

---

## 2. Gizlilik Sözleşmesi (Ne Gider / Ne Gitmez?)

| Buluta Gönderilenler (`public.cihaz_oturumlari`) | ASLA Okunmayan ve Gönderilmeyenler |
|---|---|
| `user_id` (kendi Supabase hesap UUID'n) | Ders listesinde **olmayan** uygulamaların adı veya süresi |
| `id` (`sha256("hm-v1\|cihazId\|paket\|baslangicMs")`) | **YouTube**, YouTube Music, YouTube Kids (kilitlidir ve çift katmanlı reddedilir) |
| `cihaz_id` (kurulumda rastgele üretilen UUID) | Not içerikleri, PDF/belge adları, dosya yolları |
| `cihaz_adi` (örn. `Samsung SM-X710`, en çok 60 karakter) | Tarayıcı geçmişi, sekme başlıkları veya URL'ler |
| `cihaz_turu` (`tablet` veya `telefon`) | Bildirimler, klavye girdileri, ekran görüntüsü (`AccessibilityService` yoktur) |
| `kategori` (her zaman `"ders"`) | Konum, kamera, mikrofon, kişiler |
| `uygulama` (yalnızca seçili ders paket adı, örn. `com.samsung.android.app.notes`) | hesap şifresi (`allowBackup="false"`, yalnızca Keystore şifreli yenileme anahtarı tutulur) |
| `baslangic`, `bitis` (UTC ISO-8601, `0 < süre <= 6 saat`) | |

İstediğin an uygulama içindeki **"Buluttaki tablet verimi sil"** düğmesiyle buluttaki tüm mobil oturumlarını tek dokunuşla silebilirsin.

### Aşama 4.5 ekranları

- **Yerel gizlilik ve uygulama filtresi** (Ayarlar › Bugün ölçülenler ve bekleyenler): yalnızca seçili ders uygulamalarının bugünkü süresini cihazda listeler, filtre kurallarını (listede olmayan uygulama okunmaz, YouTube kilitli) özetler ve bekleyen çevrimdışı kuyruğu görüntüleme/temizleme sağlar.
- **Son eşitleme günlüğü**: son 30 denemeyi (zaman, sonuç, gönderilen, bekleyen) gösterir ve temizlenebilir.
- **Mantıksal gün başlangıcı** Ayarlar'da `00:00 / 03:00 / 04:00 / 05:00 / 06:00` arasından seçilir (varsayılan `04:00`).
- **Tablet düzeni**: `values-sw600dp/dimens.xml` ile daha geniş boşluklar ve 680 dp azami içerik genişliği.

---

## 3. Samsung Tablet (One UI) Kurulum ve Önerilen Ayarlar

1. **APK Kurulumu:** GitHub Actions `Android (APK)` çalışmasının *Artifacts* bölümünden `HeatmapMobil-apk` paketini indirip tablete yükle.
   - Eski (debug imzalı) sürüm kuruluysa önce onu kaldır: imza farklı olduğu için üzerine kurulmaz. Sonraki sürümler doğrudan üzerine kurulur.
   - Çıktının adı `HeatmapMobil-gecici-imzali-apk` ise kalıcı anahtar tanımlı değildir.
2. **Bulut Girişi:** Masaüstü Heatmap'te kullandığın aynı bulut e-posta ve şifresiyle giriş yap.
   - APK kendi derlemende gömülü anahtar olmadan üretildiyse *Giriş* ekranındaki **Sunucu ayarları** kutusunu açıp masaüstü `config/config.toml` içindeki `supabase_url` ve `supabase_anon_key` değerlerini yapıştır.
3. **Kullanım Erişimi (Zorunlu):**
   - Ana ekrandaki uyarıda **İzin ver** düğmesine dokun (sonradan: **Ayarlar > Kullanım erişimi**) ve **Heatmap Mobil**'e izin ver.
4. **Pil Ayarı (Samsung One UI için önemli):**
   - **Ayarlar > Pil kısıtlaması > Ayarları aç** düğmesine dokun → açılan uygulama bilgisinde **Pil > Kısıtlanmamış** seçeneğini işaretle. Böylece Samsung One UI arka plandaki 15 dakikalık WorkManager eşitlemesini uyutmaz.
5. **Ekran Zaman Aşımı (Doğru Ölçüm İçin Önerilen):**
   - Tablet ekranı açık bırakılıp masadan kalkıldığında fazladan ders süresi yazılmaması için tabletin **Ayarlar > Ekran > Ekran zaman aşımı** süresini **2 dakika** (veya en fazla 5 dakika) olarak tut. Ekran kapandığı anda (`SCREEN_NON_INTERACTIVE`) açık ders oturumu otomatik kapanır.
6. **Ders Uygulamaları Seçimi:**
   - Varsayılan olarak yalnızca **Samsung Notes** (`com.samsung.android.app.notes`) seçilidir. Goodnotes, Xodo, Concepts, ReadEra gibi ders çalıştığın diğer uygulamaları **Düzenle** ekranından işaretleyebilirsin.

---

## 4. GitHub Actions ve Yerel Derleme

### GitHub Actions (`Android (APK)`)

`.github/workflows/android.yml` iş akışı `android/**` değiştiğinde veya *Actions* sekmesinden elle tetiklendiğinde otomatik olarak:
1. `gradle testDebugUnitTest` (JVM birim testleri)
2. `gradle lintDebug` (Android Lint statik denetimi)
3. `gradle assembleRelease` (APK üretimi) ve imza doğrulaması

adımlarını çalıştırır ve APK'yı `HeatmapMobil-apk` çıktısı olarak yükler.

Kalıcı imza için dört secret gerekir: `HEATMAP_KEYSTORE_BASE64`, `HEATMAP_KEYSTORE_PASSWORD`, `HEATMAP_KEY_ALIAS`, `HEATMAP_KEY_PASSWORD`. Anahtar dosyası repoya asla girmez.

APK içine varsayılan Supabase bağlantı bilgisini gömmek istersen GitHub deposunda **Settings > Secrets and variables > Actions > Variables** altına şu iki depo değişkenini (`Repository variables`) ekleyebilirsin (boş bırakılırsa derleme yine yeşil geçer, kullanıcı uygulama içindeki *Gelişmiş* kutusundan girebilir):

- `HEATMAP_SUPABASE_URL` (örn. `https://xxxx.supabase.co`)
- `HEATMAP_SUPABASE_ANON_KEY` (örn. `sb_publishable_...`)

### Yerelde Derleme ve Test (JDK 17 + Android SDK + Gradle 8.12.1)

Depoda ikili (binary) `gradle-wrapper.jar` tutulmaz; sistemde kurulu `gradle` (`8.12.1`) veya Android Studio kullanılır:

```bash
cd android

# JVM birim testleri
gradle testDebugUnitTest

# Android Lint kontrolü
gradle lintDebug

# Debug APK derleme (isteğe bağlı gömülü Supabase değişkenleriyle)
gradle assembleDebug \
  -PheatmapSupabaseUrl="https://proje.supabase.co" \
  -PheatmapSupabaseAnonKey="sb_publishable_..."
```

Üretilen APK yolu: `android/app/build/outputs/apk/debug/app-debug.apk`.
