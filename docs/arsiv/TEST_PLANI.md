# Eksik Unit / Kenar Durumu Testleri: Öncelikli Plan

> **Arşiv notu (2026-12-17):** Bu rapordaki K1, Y1, Y2 ve O1–O8 bulguları sonraki commit'lerde düzeltildi (commit mesajlarında aynı kimliklerle anılıyorlar, örn. `3803389`, `fd372c5`, `c62edec`, `7a2e9f2`, `c3d6077`, `3f0557a`). Belge, o kimliklerin neyi kastettiğini görmek için saklanıyor; satır numaraları artık güncel değil. D1–D9 düşük öncelikli maddeleri ayrıca kontrol edilmedi.

**Tarih:** 2026-12-12 · Bulguların ayrıntısı: [MIMARI_RAPORU.md](MIMARI_RAPORU.md) (kimlikler K1, Y1... oradan).

## Kurallar (bütün testler için)

- Yalnızca `unittest` (`.venv\Scripts\python -m unittest`); `pytest` ekleme.
- Gerçek `data/`, `config/config.toml`, kalibrasyon dosyası ve `Run` kayıt defteri anahtarına **dokunma**:
  `tempfile.TemporaryDirectory()` + geçici `Depo`.
- Zaman parametre: `Depo(saat=sabit_saat())` (`tests/yardimci.py`), `BulutIstemci(saat_kaynagi=...)`,
  `BulutSenkronlayici(saat=...)`, `Guncelleyici.kontrol_et(simdi=...)`. Testte `time.sleep` yerine
  `threading.Event` kullan.
- Ağ: `http_acici=` ile sahte açıcı. Var olan sahteleri yeniden kullan: `tests/test_bulut.py::_SahteSupabase`,
  `tests/test_sosyal.py::_SahteSosyalSupabase`, `tests/test_guncelleyici.py::_SahteYanit`.
- Düzeltmesi henüz yapılmamış bir hatayı gösteren test önce `@unittest.expectedFailure` ile eklenebilir;
  düzeltmeyle birlikte işaret kaldırılır (CI yeşil kalır, hata belgelenmiş olur).
- Kilitlenme (deadlock) testlerinde ana thread **asla** sonsuza kadar beklememeli: işi `daemon=True` bir
  thread'de çalıştır, `thread.join(timeout=2)` sonra `assertFalse(thread.is_alive())`.

Öncelik: **P0** hemen (veri kaybı / donma) · **P1** sıradaki sürümden önce · **P2** fırsat buldukça

---

## P0

### T-G1 · `kontrol_et` eşzamanlı çağrıda kilitlenmemeli (K1)
**Dosya:** `tests/test_guncelleyici.py`
**Kurulum:** Sahte `http_acici` ilk çağrıda bir `threading.Event` bekler (yanıt "asılı" kalır).
1. Thread A: `g.kontrol_et()` çağır; açıcıya girdiğini ikinci bir Event ile doğrula.
2. Thread B (daemon): `g.kontrol_et()` çağır → `join(timeout=2)`.
3. **Beklenen:** B 2 sn içinde biter ve `kontrol_suruyor=True` içeren bir durum döner.
4. Event'i bırak; A biter; ardından `g.durum()` 2 sn içinde döner ve `kontrol_suruyor=False` olur.
**Ek varyant:** B olarak `indir_ve_uygula()` (henüz `kontrol_edildi=False` iken).
**Not:** Bugünkü kodla bu test kilitlenir (B hiç bitmez), bu yüzden mutlaka timeout'lu join kullan.

### T-S1 · Boş yerel veritabanı buluttaki geçmişi sıfırlamamalı (Y1)
**Dosya:** `tests/test_sosyal.py` (ya da yeni `tests/test_bulut_senkron.py`)
**Kurulum:** Sahte Supabase'de bu kullanıcı için son 30 günde 20 dolu `daily_summaries` satırı; yerel `Depo` **boş**.
1. `BulutSenkronlayici(...).simdi_esitle()` (ilk çağrı, `ilk_kez=True`).
2. **Beklenen (hedef davranış):** Sahte sunucuya giden toplu POST'ta `total_seconds=0` olan satır sayısı 0.
3. **Bugünkü davranış:** 20 satır sıfırlanıyor → önce `expectedFailure`.
**Ek varyantlar:**
- Yerelde yalnızca son 3 gün var, bulutta 30 gün → yalnızca yerelde *kaydı olan ama 0'a inen* günler sıfırlanmalı.
- `tests/test_gun.py:365` (`test_yeni_tanimda_sifira_dusen_gunler_bulutta_sifirlanir`) hâlâ geçmeli: meşru sıfırlama korunmalı.

### T-S2 · Her süreç açılışında geçmiş yüklemesi tekrarlanıyor mu (Y1 tetikleyicisi)
**Dosya:** aynı
1. Aynı istemci + depo ile iki ayrı `BulutSenkronlayici` örneği oluştur (iki açılışı taklit eder), her birinde `simdi_esitle()`.
2. Sahte sunucuda `_bulutta_kalan_dolu_gunler` sorgusunun (GET `daily_summaries?...total_seconds=gt.0`) kaç kez geldiğini say.
3. Davranışı belgele (bugün 2). Tasarım "girişte bir kez" olacaksa beklenen 1.

### T-G2 · Değiştirici betik hata dallarında uygulamayı yeniden başlatmalı (Y2)
**Dosya:** `tests/test_guncelleyici.py` (metin testi; `.bat` çalıştırılmaz)
1. `degistirici_betik_metni(...)` metnini satırlara böl.
2. `exit /b 1`'e giden **her** dalın öncesinde `start "" "%HEDEF%"` (ya da eski exe'yi başlatan bir satır) olduğunu doğrula.
3. Satırların hepsi ASCII ve `\r\n` ile ayrılmış (bugün de doğru; korunmalı).
4. Yolda `%` olan bir `hedef_exe` ile üretilen metinde `%` kaçışlı (`%%`) olmalı.
**Bugün:** 2. ve 4. adım başarısız → `expectedFailure`.

### T-G3 · Açılış temizliği `Heatmap.yeni.exe` dosyasını da silmeli (Y2)
**Dosya:** `tests/test_guncelleyici.py` (mevcut `test_eski_guncelleme_artiklari_temizlenir` genişletilir)
1. Geçici klasöre `Heatmap.yeni.exe` koy → `eski_guncelleme_artiklarini_temizle(...)`.
2. **Beklenen:** silinir. **Bugün:** kalır.

---

## P1

### T-S3 · Gece yarısı devrinde dünün son hâli gönderilmeli (O1)
**Dosya:** `tests/test_bulut_senkron.py`
**Kurulum:** Değiştirilebilir sahte saat; yerel depoda 23:00–23:58 arası DERS oturumu.
1. Saat 23:55 → `simdi_esitle()` (dün için ~55 dk gider).
2. Oturumu 23:58'e uzat; saat 00:03 → `simdi_esitle()`.
3. **Beklenen:** Sunucudaki dünkü satır 58 dk. **Bugün:** 55 dk'da kalıyor.
**Ek varyant:** 23:30–00:30 arası açık oturum (`takipci.aralik_ders_ozeti` canlı saniyelerle); dün = 30 dk, bugün = 30 dk.

### T-S4 · Eşzamanlı `simdi_esitle` eski değeri yazmamalı (O4)
1. Sahte sunucu ilk POST'u bir Event ile bekletir.
2. Thread A (eski canlı süre 100 sn) ile `simdi_esitle`; ardından canlı süreyi 200 sn yap, thread B ile `simdi_esitle`.
3. B'nin POST'u önce bitsin, sonra A'yı bırak.
4. **Beklenen (hedef):** Sunucudaki son değer 200. **Bugün:** 100 (geri gider) → davranışı belgele.

### T-S5 · `durdur()` toplam süre sınırı (Y2 ile bağlantılı)
1. Sahte açıcı her istekte `timeout` kadar bekleyip `TimeoutError` atsın (`sure` parametresini kaydet, gerçekten bekleme yok: açıcı süreyi toplayıp hemen hata atar).
2. `durdur()` çağrısında açıcıya istenen toplam zaman aşımı süresini topla.
3. **Beklenen (hedef):** ≤ ~10 sn (betiğin 25 sn bekleme penceresinin altında). Bugünkü toplamı test çıktısında belgele.

### T-Y1 · Yarış sonuçlandırma toleransı (O2)
**Dosya:** `tests/test_sosyal.py`
1. Aktif yarış, `ends_at = an - 5 sn`. `yarislari_listele_ve_guncelle(simdi=an)`.
2. **Beklenen (hedef):** `ends_at + tolerans` dolmadan `rpc/yarisi_sonuclandir` çağrılmaz. **Bugün:** hemen çağrılıyor.
3. `ends_at = an - 10 dk` → çağrılır, `status=completed`.
**Ek:** Açılıştan hemen sonra (`_aktif_yaris_var=False`) aktif yarış listede varsa ilk eşitlemeden sonra `_aralik_sn() ≤ 75` olmalı (bugün geçer; koru).

### T-H1 · Yarım kalmış giriş (O3)
**Dosya:** `tests/test_bulut.py`
1. Sahte Supabase: `/auth/v1/token?grant_type=password` başarılı, `GET /rest/v1/profiles` → 500.
2. `istemci.giris_yap(...)` → `BulutHatasi` bekle.
3. **Beklenen (hedef):** `giris_yapildi_mi() == False` ve `bulut_oturum.json` (geçici klasörde) yok, **ya da**
   giriş başarılı sayılıp `son_hata` dolu. İkisinden biri seçilmeli; bugün ikisi de değil (hata + girişli).
4. API düzeyi: `POST /api/bulut/giris` yanıt kodu ile `GET /api/bulut/durum`'daki `giris_yapildi` tutarlı olmalı.

### T-H2 · Jeton yenileme kenar durumları
1. Yenileme yanıtında `refresh_token` **yok** → eski `refresh_token` korunmalı (bugün `""` olur).
2. Yenileme 400 → oturum temizlenir (bugün geçer; koru).
3. Yenileme `URLError` (ağ yok) → oturum **temizlenmez**, `BulutHatasi` (bugün geçer; koru).
4. `_yetkili_istek` 401 → bir kez yenile, ikinci 401'de `BulutYetkiHatasi`, sonsuz döngü yok (istek sayısı = 3).
5. Süresi `TOKEN_YENILEME_PAYI_SN` içinde dolacak jeton → istekten önce yenilenir (sabit saatle).

### T-H3 · Sunucudan gelen bozuk sayılar
**Dosya:** `tests/test_sosyal.py`
- Arkadaş özetinde `total_seconds: "abc"`, `null`, `-5`, `999999`; katılımcıda `focused_seconds: "x"`.
- **Beklenen (hedef):** `arkadas_listesi_getir`, `arkadas_profil_detayi`, `yarislari_listele_ve_guncelle` çökmez;
  değerler 0–86 400 aralığına kırpılır. Bugün `ValueError` → API 400.

### T-G4 · Güncelleyici bütünlük kenar durumları
**Dosya:** `tests/test_guncelleyici.py`
1. `.sha256` varlığı yok → güncelleme yine yapılıyor mu? Sonuçta / durumda "özet doğrulanamadı" bilgisi var mı? (Davranışı belgele.)
2. `.sha256` indirmesi `URLError` → aynı.
3. `SHA256SUMS.txt` içinde önce başka dosyanın özeti, sonra `Heatmap.exe`'ninki → doğru satır seçilmeli (bugün ilk 64 haneli değer alınıyor).
4. `size` alanı `"abc"` → hata mesajı "İnternet bağlantısı yok" **olmamalı**.
5. `size=0` ve sonsuz akış (sahte yanıt hep veri döndürür) → üst sınırda durmalı (hedef davranış).
6. İndirme ortasında `OSError` → `.indiriliyor` silinir, `_indiriliyor=False` olur (bugün geçer; koru).
7. 404 sonrası `durum()["indir_url"]` boş olmalı.

### T-B1 · DOM güvenlik bekçilerini genişlet
**Dosya:** `tests/test_api.py`
1. `dashboard.html` satır içi `<script>` içeriğinde (yorumlar çıkarılmış) `innerHTML|outerHTML|insertAdjacentHTML|document.write|eval(|new Function` yok.
2. `uygulama.js`'de `.href =` ve `window.open(` satırlarının yalnızca bilinen güvenli kaynaklarla (`/api/` ön ekli metinler ya da `sayfaUrl`/`hedef_url`) beslendiğini kontrol eden basit bir düzenli ifade (izin listesi).
3. Sunucu tarafı: `kontrol_et` yanıtında `html_url = "javascript:alert(1)"` ve `browser_download_url = "https://evil.example/Heatmap.exe"` → durumda ikisi de görünmez (bugün geçer; koru).

### T-C1 · Tema paleti tutarlılığı (O7)
**Dosya:** yeni `tests/test_tema.py`
1. `stil.css` ve `dashboard.html`'deki her `body[data-tema="X"]` bloğunu düzenli ifadeyle ayrıştır.
2. Her temada iki dosyadaki ortak değişkenlerin değerleri **aynı** olmalı. **Bugün:** gruvbox `--yesil` farklı → başarısız.
3. Her temada aynı değişken kümesi tanımlı olmalı (eksik değişken = o temada `:root` değeri sızar).
4. `kart.KART_TEMALARI` ile CSS'teki tema adları aynı küme olmalı.

### T-C2 · Tema dışı sabit renk bekçisi (O8)
**Dosya:** `tests/test_tema.py`
1. `stil.css`'te tema blokları **dışında** kalan `#hex` / `rgb(a)` kullanımlarını say; izin listesi:
   `.tema-nokta[data-tema=...]` önizlemeleri ve (karar verilirse) madalya renkleri.
2. Liste dışı yeni bir sabit renk eklenirse test başarısız olur (yeni ihlal girmesin diye; mevcutlar
   izin listesinde bir "borç" etiketiyle başlar ve düzeltildikçe çıkarılır).
3. Her tema için `--turuncu` ve `--yesil` zemini ile üzerindeki yazı rengi arasında WCAG kontrastı ≥ 3:1
   (saf Python göreli parlaklık hesabı, ek paket yok). **Bugün:** orman/karbon/gruvbox başarısız.

---

## P2

### T-Y2 · Yarış aralığı ve yaz saati (DST)
**Dosya:** `tests/test_sosyal.py`
- `TZ`'yi değiştirmek Windows'ta güvenilir değil; bunun yerine `yaris_araligi_hesapla`'ya saat dilimi
  enjekte edilebilir hâle gelince test et. Şimdilik: Türkiye (UTC+3, DST yok) için "today" bitişi = ertesi
  gün 00:00 yerel; gece 23:59:30'da "today" → bitiş `simdi + 15 dk` (mevcut kural).
- "week": Pazar 23:59:30 → `simdi + 15 dk`; Pazartesi 00:00:00 → tam 7 gün.

### T-Y3 · `yaris_kur` ikinci adım başarısız
- Sahte sunucu `POST competitions` başarılı, `POST competition_participants` → 500.
- Davranışı belgele (bugün: `BulutHatasi`, sahipsiz yarış kalır). Hedef: RPC ya da geri alma.

### T-S6 · Seri tutarlılığı (T2)
**Dosya:** `tests/test_ozet.py` + `tests/test_sosyal.py`
- Aynı sabit veriyle (örn. 400 günlük kesintisiz seri, ara verilmiş seri, hedef=0, bugün hedefin altında):
  `ozet.seri_hesapla`, `ozet.seri_ozeti()["mevcut_seri"]`, `gecmis_gunluk_ozetleri_hazirla(...)[-1]["streak_days"]`,
  `gunluk_ozet_verisi_hazirla(...)["streak_days"]` aynı sonucu vermeli.
- **Bugün beklenen fark:** 365 günü aşan seride geçmiş yüklemesi (371 günlük pencere) farklı.

### T-S7 · `ayarlari_guncelle` proje değişiminde jeton temizliği
1. Oturum dosyasında `supabase_url=https://a.supabase.co`; `ayarlari_guncelle("https://b.supabase.co", ...)` → oturum silinir (bugün geçer; koru).
2. URL boşaltılır sonra **aynı** URL geri yazılır → oturum korunur.
3. Oturum dosyası bozuk JSON → çökmeden boş oturum (bugün geçer; koru).
4. `_oturumu_kaydet` sırasında `OSError` → `.json.yaziliyor` artığı kalmamalı (bugün kalabilir).

### T-S8 · `BulutSenkronlayici._dongu` hata yutma (T4)
- `simdi_esitle` içinde `KeyError` fırlatan sahte takipçi → döngü ölmez **ve** hata `heatmap.bulut` günlüğüne yazılır
  (`self.assertLogs("heatmap.bulut")`). Bugün günlüğe yazılmıyor.
- `oturum_kapandi_bildir` 20 sn içinde iki kez → ikinci eşitleme atlanır ama **kaybolmaz** (bir sonraki
  periyodik eşitlemede gider). Davranışı belgele.

### T-G5 · Sürüm karşılaştırma kenarları
- `yeni_surum_var_mi("0.9.0", "v0.10.0") == True` (sözlük değil sayı sıralaması).
- `("0.9.0", "0.9")` → `False`; `("0.9.0-rc1", "0.9.0")` → bugün `False` (belgele).
- `("0.9.0", "")`, `(None gibi boş, "abc")` → `False`, istisna yok.

### T-A1 · API saat tutarlılığı (T5)
- `/api/proje` ve `/api/odak` uçlarının `depo.simdi()` (sabit saat) yerine gerçek saati kullandığını gösteren test:
  sabit saati 2020'ye ayarla, `POST /api/proje` sonrası oluşan oturum/etiket zamanı 2020 olmalı. Bugün değil.

### T-D1 · Ölü kod bekçisi (bölüm 8)
- `api._hemen_esitle`'nin `bulut_senkron is None` dalı kaldırılınca `test_bulut.py::BulutVeGuncelleyiciApiTesti`
  senkronlayıcıyla kurulmalı; önce bu testi senkronlayıcılı hâle getir ki iki yol da aynı davranışı doğrulasın.

---

## Kapsam özeti

| Modül | Bugün test var | Bu planla eklenen |
|---|---|---|
| `guncelleyici.py` | 8 test (mutlu yol, bozuk SHA, çevrimdışı, betik metni) | Eşzamanlılık, betik hata dalları, artık temizliği, bütünlük kenarları |
| `bulut.py` (istemci) | 12 test | Yarım giriş, jeton yenileme kenarları, bozuk sunucu verisi |
| `bulut.py` (senkronlayıcı) | Yalnızca kanca tetiklenmesi + `test_gun.py` takvim testleri | Boş DB koruması, gece yarısı devri, eşzamanlılık, kapanış süresi, hata günlüğü |
| Yarışlar | 2 test | Sonuçlandırma toleransı, iki adımlı kurulum, DST |
| Arayüz güvenliği | `innerHTML` metin bekçileri | `dashboard.html` script, `href`/`window.open` izin listesi |
| Temalar | Yok | Palet tutarlılığı, sabit renk bekçisi, kontrast |

> Not: Bu plan hazırlanırken testler bu oturumda çalıştırılamadı (komut izni yok). Mevcut test sayıları
> `def test_` taramasından alındı. İlk adım: `.venv\Scripts\python -m unittest` ile bugünkü durumun yeşil
> olduğunu doğrula, sonra P0 testlerini ekle.
