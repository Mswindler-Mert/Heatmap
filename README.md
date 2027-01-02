# Heatmap

[![Testler](https://github.com/Mswindler-Mert/Heatmap/actions/workflows/testler.yml/badge.svg)](https://github.com/Mswindler-Mert/Heatmap/actions/workflows/testler.yml)

Windows'ta arka planda çalışıp **bilgisayar başında aktif geçen çalışma sürenizi kendiliğinden ölçen**,
bu sürenin hangi uygulama ve sitelerden geldiğini gösteren ve paylaşılabilir bir özet kartına çeviren yerel bir uygulama.
Kronometre değildir: başlat/durdur düğmesine basmazsınız. Uygulama öndeki pencereye, tarayıcı
sekmesinin başlığına ve klavye/fare hareketine bakar; sayacı kendisi başlatır ve durdurur.

![Günlük, haftalık, aylık ve yıllık paylaşım kartları (örnek veriyle)](docs/ornek-kartlar.png)

<sub>Paylaşım kartları (1080×1920, Instagram hikâyesi boyutu). Görseldeki veriler örnektir;
`docs/ornek_gorsel_uret.py` ile yeniden üretilebilir.</sub>

- **Varsayılan olarak tamamen yerel:** hesap ya da internet gerekmez. Arkadaşlarla kıyaslama ve
  odak yarışları isteğe bağlıdır; açılırsa bile yalnızca günlük toplam süre paylaşılır
  ([Gizlilik](#gizlilik)).
- **Takılıp çıkarılabilir modüller:** her tespit kaynağı ayrı bir dosyadır ve ayardan kapatılabilir.
- **Öğrenir:** karar veremediği oturumları siz işaretlersiniz; ek paket kullanmayan küçük bir
  makine öğrenmesi modeli benzer başlıkları tanımayı öğrenir ve ne kadar emin olduğunu dürüstçe
  söyler ([Öğrenen tahmin modeli](#öğrenen-tahmin-modeli)).
- **Paylaşım kartı:** günlük/haftalık özeti hikâye boyutunda bir görsele çevirir; kartta pencere
  başlıkları yer almaz, yalnızca uygulama ve site adları görünür.
- **JSON API:** veriyi başka araçlardan (masaüstü dashboard'u, sağlık verisi birleştirme) okuyabilirsiniz.

## Nasıl çalışır?

```
 Dedektörler (saniyede bir okunur)
 ┌──────────────┐ ┌──────────────┐ ┌──────────┐ ┌──────────────────┐
 │ Aktif pencere│ │ Sekme başlığı│ │ Boşta    │ │ Kamera           │
 │ / süreç      │ │ / YouTube    │ │ kalma    │ │ (iskelet, kapalı)│
 └──────┬───────┘ └──────┬───────┘ └────┬─────┘ └────────┬─────────┘
        └────────────────┴── sinyaller ─┴────────────────┘
                              ▼
                      ┌───────────────┐
                      │  Karar motoru │  birleştir + tolerans süreleri
                      └───────┬───────┘
                              ▼
                      ┌───────────────┐      ┌─────────────────────────┐
                      │ SQLite        │◄────►│ FastAPI: JSON API +     │
                      │ (oturumlar)   │      │ koyu temalı web arayüzü │
                      └───────────────┘      └─────────────────────────┘
```

Her dedektör `ders`, `ders_degil`, `belirsiz` ya da `fikrim_yok` diyen bir sinyal üretir.
Karar motoru bunları şu kurallarla birleştirir:

| Durum | Sonuç |
|---|---|
| Önde ders uygulaması var (VS Code, PDF okuyucu…) | Sayaç çalışır |
| Önde ders dışı uygulama var (Steam, Discord…) | Sayaç durur |
| Önde tarayıcı var | Karar sekme başlığındaki anahtar kelimelere göre verilir |
| Başlıkta tanıdık kelime yok ya da çelişki var | **Belirsiz**: sayılmaz, sonradan düzeltilebilir |
| Klavye/fare uzun süredir kullanılmıyor | Sayaç durur |
| …ama video izleniyor | Durmaz (video için ayrı, daha uzun bir eşik vardır) |

**Tolerans:** anlık değişiklikler sayacı hemen etkilemez. Varsayılan ayarlarla dersten 15 saniyeden
kısa ayrılmalar yok sayılır; sayacın başlaması için 5 saniye kesintisiz ders durumu gerekir.

## Öğrenen tahmin modeli

Kurallar yalnızca bildikleri şeyi tanır: listedeki uygulamayı, daha önce görülmüş başlığı ya da
anahtar kelimeyi. Hiç görülmemiş bir sekme başlığı **belirsiz** kalır. Siz bu başlıklara "çalışma"
ya da "çalışma değil" dedikçe, ek paket kullanmayan (saf Python) küçük bir model kararlarınızdan
öğrenir ve benzer başlıklar için tahmin önerir.

```mermaid
flowchart LR
    A["Sekme başlığı<br/>+ site adı"] --> B{"Kurallar<br/>tanıyor mu?"}
    B -- Evet --> K["Kuralın kararı"]
    B -- Hayır --> C["Özellikleri çıkar<br/>kelime, kelime ikilisi,<br/>kelime parçası, site"]
    C --> D{"Başlık kelimeleri<br/>yeterince tanıdık mı?"}
    D -- Hayır --> E["Tahmin yok<br/>(belirsiz kalır)"]
    D -- Evet --> F["Naive Bayes<br/>ham skor"]
    F --> G["Kalibrasyon<br/>skor → gerçek olasılık"]
    G --> H["%60+ öneri göster"]
    G --> I["%90+ toplu uygula /<br/>otomatik karar (isteğe bağlı)"]
```

### Model bir başlığa nasıl bakar?

Her başlık birkaç tür **özelliğe** ayrılır. Model, hangi özelliğin hangi kararla birlikte ne sıklıkla
görüldüğünü sayar (çok terimli Naive Bayes):

| Özellik türü | `Veri Yapıları Algoritmaları - YouTube` için örnek | Neden? |
|---|---|---|
| Kelime | `veri`, `yapıları`, `algoritmaları` | Temel sinyal |
| Kelime ikilisi | `veri yapıları`, `yapıları algoritmaları` | "veri yapıları", tek başına "veri"den çok daha anlamlıdır |
| Kelime parçası (3-4 harf) | `<alg`, `algo`, `ritm`, `ları>`… | Türkçe ekler: "algoritmalar" öğrenildiyse "algoritmaları" da tanınır |
| Site | `@youtube.com` | Aynı sitenin genel eğilimi |

Hiç görmediği ekli bir kelimeyi bile tanıyabilir:

| Kararlarınız (eğitim) | Yeni başlık | Model |
|---|---|---|
| "Graf Teorisi Algoritmalar" → çalışma<br/>"Komik Kedi Videoları" → çalışma değil | `algoritmaları` | **çalışma (%75)**: kelimenin kendisi yeni ama parçalarının çoğu tanıdık |

**"Yalnızca siteyi tanıyorsa sus" kuralı:** başlıkta tanıdık tek şey `youtube.com` ise model tahmin
yapmaz. Aksi hâlde her YouTube videosu, sitenin genel eğilimine göre yargılanırdı.

### "%90 eminim" gerçekten %90 mı? (kalibrasyon)

Naive Bayes birbiriyle ilişkili kelimeleri bağımsız kanıtlar gibi sayar. Aynı haberi okumuş beş
arkadaşın onayını beş ayrı görüş saymak gibidir; bu yüzden model **olduğundan fazla emin** konuşur.
Heatmap bunu iki adımda düzeltir:

1. **Dürüst sınav (gruplu çapraz doğrulama):** Kararlarınızın beşte biri saklanır, model kalanlarla
   eğitilip saklananlarda sınanır ve bu beş kez tekrarlanır. "Ders 1" ile "Ders 10" gibi aynı dizinin
   bölümleri hep aynı parçaya konur; böylece model kopya çekemez.
2. **Sıcaklık ölçekleme:** Sınav sonuçlarına bakılarak modelin "emin olma" ayarı (`T`) seçilir.
   `T` büyüdükçe model daha temkinli konuşur.

Gürültülü sentetik bir veride (kararların %10'u tutarsız) 300 örnekle eğitip, hiç görülmemiş
2000 başlıkta "%90+ eminim" denen tahminleri ölçtük:

```mermaid
xychart-beta
    title "%90+ güvenli tahminler: söylenen güven ve gerçek doğruluk"
    x-axis ["Eski model (T=1)", "Kalibre model (T=4)"]
    y-axis "Yüzde" 75 --> 100
    bar [86.1, 91.7]
    line [98.9, 94.7]
```

<sub>Çubuk: gerçek doğruluk. Çizgi: modelin söylediği ortalama güven. İkisi ne kadar yakınsa model o kadar dürüst.</sub>

| Eğitim örneği | Eski model: söylenen → gerçek | Kalibre model: söylenen → gerçek |
|---|---|---|
| 60 | %97.9 → **%80.1** | %91.5 → %100 (yalnızca 10 tahmin, çok temkinli) |
| 150 | %98.4 → **%86.4** | %93.1 → %90.0 |
| 300 | %98.9 → **%86.1** | %94.7 → %91.7 |

Az veriyle model bilerek temkinli davranır: emin olmadığı başlıkları toplu uygulamaya sokmaz.
Siz karar verdikçe açılır. Arayüz, kendi verinizdeki sonucu da gösterir: doğruluk, kapsam (kaç
başlığa tahmin yapılabildiği) ve %90+ güvenli tahminlerin gerçek doğruluğu.

### Akıllı soru sırası (aktif öğrenme)

"Karar bekleyenler" listesi varsayılan olarak modeli **en çok geliştirecek** başlıkları üste koyar:

```
öncelik = süre × (0.5 + belirsizlik)        belirsizlik = 1 − |p − 0.5| × 2
```

| Başlık | Süre | Model (p: çalışma olasılığı) | Belirsizlik | Öncelik |
|---|---|---|---|---|
| A | 40 dk | %52 (kararsız) | 0.96 | **58** |
| B | 60 dk | %97 (emin) | 0.06 | 34 |
| C | 20 dk | tahmin yok | 1.00 | 30 |

Kararsız kaldığı 10 başlık için vereceğiniz karar, rastgele 50 karardan daha çok şey öğretir.
İsterseniz listeyi eskisi gibi yalnızca süreye göre de sıralayabilirsiniz.

## Kurulum

Gerekenler: Windows 10/11 ve [Python](https://www.python.org/downloads/) 3.11 veya üstü.

```bat
git clone https://github.com/Mswindler-Mert/Heatmap.git
cd Heatmap
baslat.bat
```

`baslat.bat` dosyasına çift tıklamak da yeterlidir. İlk çalıştırmada sanal ortamı (`.venv`) kurar
ve paketleri yükler; sonraki açılışlarda doğrudan başlatır.

### Python kurmadan (.exe)

GitHub'daki **Releases** bölümünde `Heatmap.exe` varsa onu indirip boş bir klasöre koy ve çift tıkla;
Python kurmak gerekmez. Ayar ve veriler `.exe`'nin yanındaki `config/` ve `data/` klasörlerinde
oluşur. `.exe` imzasız olduğu için Windows ilk açılışta "Windows kişisel bilgisayarınızı korudu"
uyarısı gösterebilir: **Ek bilgi** > **Yine de çalıştır**. Kamera modülü `.exe` sürümünde ayrı bir
Python ortamı ister ([kamera_isci/README.md](kamera_isci/README.md)).

`.exe`'yi kendin derlemek için:

```bat
.venv\Scripts\python -m pip install -r requirements-build.txt
.venv\Scripts\python paketle.py
```

Sonuç `dist\Heatmap.exe` olur. GitHub'da `v` ile başlayan bir etiket gönderince
(`git tag v0.4.0`, `git push origin v0.4.0`) aynı derleme otomatik yapılır ve `.exe` o sürüme eklenir.

## Kullanım

- Uygulama açılınca saatin yanında (sistem tepsisinde) bir ikon belirir ve tarayıcıda arayüz açılır:
  <http://127.0.0.1:8765>
- İkon rengi: **yeşil** = sayaç çalışıyor, **sarı** = belirsiz, **gri** = sayaç durdu.
- İkona sağ tıklayınca: arayüzü aç, takibi duraklat, ayar dosyasını aç, Windows açılışında başlat, çıkış.
- **Windows açılışında başlat:** arayüzün sağ üstündeki kutudan ya da tepsi menüsünden açılır.
  Açıkken bilgisayarı her açtığında Heatmap tarayıcı açmadan arka planda başlar, böylece takibi
  başlatmayı unuttuğun günler kaybolmaz. Ayar, kullanıcı hesabının kayıt defterine (`Run` anahtarı)
  yazılır ve Görev Yöneticisi > Başlangıç uygulamaları altında da görünür.

Arayüzde şu bölümler vardır:

1. **Şu an:** bugünkü toplam süre, sayacın durumu, algılanan uygulama ve her modülün sinyali.
2. **Bu hafta:** gün gün çalışma süresi. Altındaki **Adım / egzersiz / uyku ekle** bölümünden günlük
   sağlık verisini elle girebilirsin; girilen değerler günlerin altında görünür. (Telefondan otomatik
   aktarma için plan: SONRAKI_ADIMLAR.md 4.2. Bu veri paylaşım kartına ve dashboard'a girmez.)
3. **Son 12 ay (ısı haritası):** GitHub katkı grafiği gibi her gün bir kare; ne kadar uzun
   çalıştıysan o kadar koyu yeşil, günlük hedefi tutan günler en koyu. Altında seri ve en uzun seri.
4. **Süre nereden geldi?:** bugünkü ya da bu haftaki sürenin uygulamalara ve sitelere ya da
   kategorilere (Kod, Yapay zekâ, Belge ve not, Video ve kurs, İletişim) dağılımı.
5. **Paylaşım kartı:** günlük, haftalık, aylık (takvim) ya da yıllık (son 12 ay ısı haritası) özeti
   1080×1920 PNG olarak üretir ve indirir. Tarih seçerek geçmiş bir günün/ayın kartı da alınabilir.
   İçerik, Instagram hikâyesinin üst ve alt düğmelerinin örtmediği orta alana yerleştirilir.
6. **Oturumlar:** üstte seçili günün saat saat renkli şeridi (zaman çizelgesi), altında kayıtlı zaman dilimleri. Her birini “Çalışmaydı” / “Çalışma değildi” diye düzeltebilir,
   düzeltmeyi **Geri al** ile kaldırabilirsiniz. 1 dakikadan kısa oturumlar varsayılan olarak gizlenir.
   “Bundan sonra da böyle say” seçiliyse aynı uygulama ya da başlık artık otomatik tanınır.
   Tarayıcı oturumlarında isterseniz bir anahtar kelime (örn. kanal adı) de öğretebilirsiniz.
7. **Karar bekleyenler:** bütün günlerde hâlâ belirsiz olan başlık ve uygulamalar, toplam süreye göre;
   tek tıkla o başlığın bütün oturumlarına karar ver. Yanında öğrenen tahminin önerisi görünür.
8. **Öğrenilen kurallar:** düzeltmelerden oluşan kurallar; buradan silinebilir.
9. **Zinciri Kırma:** günlük hedefe ulaşınca o gün için bir halka kazanırsın; halkaları zincire
   sürükleyip (ya da tıklayıp) takarsın, `otomatik_tak = true` ise hedefe ulaştığın an kendiliğinden
   takılır. Zinciri korumak için üç tür halka vardır:
   - **Tam halka:** günlük hedefe ulaştın. Yalnızca bugün için takılabilir.
   - **Bronz kurtarma halkası:** yoğun ya da hasta bir günde hedefe ulaşamasan bile en az
     `kurtarma_dk` (varsayılan 30 dk) çalıştıysan takarak zincirin kopmasını önlersin. Yalnızca bugün
     için takılabilir. O gün sonradan hedefe ulaşırsan halka "tam"a yükselir.
   - **Gümüş kalkan:** geçmişte kaçırdığın **dünü** kapatıp zinciri kurtarır.
     - *Kazanma:* kesintisiz her 7 **tam** halka 1 kalkan kazandırır (14 tam halka = 2 kalkan).
       Bronz halka ya da kalkan günü bu 7'lik bloğu keser; tam olmayan bir gün gelince sayaç sıfırdan
       başlar, ama daha önce kazandığın kalkanlar kalır. Takvim haftasına bağlı değildir. Son 365 gün
       sayılır.
     - *Biriktirme:* aynı anda en fazla 2 kalkan hakkın olur; hakkın 2 iken kazandığın yeni kalkan
       boşa gider.
     - *Kullanma:* en az 1 hakkın olmalı, dün hiçbir halka takılmamış olmalı ve **evvelsi gün**
       bir halka (tam, bronz ya da kalkan) bulunmalı. Yalnızca dün kapatılabilir; bugünün durumu
       önemli değildir.

   Zincir uzunluğu (tam, bronz ve kalkan halkaları sayılır) renk ve unvanı belirler: Başlangıç
   (0-6 gün), Haftalık Zincir (7-13), Gümüş Zincir (14-29), Altın Zincir (30-59), Efsane Zincir
   (60 ve üstü). Kademe tablosu 100 günlük ayrı bir kademe içermez; 100 ve 365 yalnızca sıradaki hedef
   olarak gösterilir (60-99 gün için hedef 100, 100'den sonrası için 365). Isı haritasının altındaki
   **seri** ve **en uzun seri** ise halkalardan bağımsızdır; yalnızca günlük hedefe gerçekten ulaşılan
   günleri sayar (bronz halka ve kalkan seriyi korumaz).

## Tarayıcı eklentisi (önerilir)

`eklenti/` klasöründeki küçük Brave/Chrome eklentisi, Heatmap'e öndeki sekmenin **site adını** ve
**ses çalıp çalmadığını** bildirir. Böylece siteler başlıktan tahmin edilmek yerine doğru tanınır
(`claude.ai`, `geeksforgeeks.org`...) ve duraklatılmış bir video artık izleniyor sayılmaz.
Adresin tamamı, başlık ya da sayfa içeriği gönderilmez. Kurulum: [eklenti/README.md](eklenti/README.md).

## Masaüstü dashboard'u

<http://127.0.0.1:8765/dashboard> adresi, masaüstü arka planında durması için tasarlanmış sade bir
panel gösterir: bugünkü süre ve hedef çubuğu, sayacın durumu, bu haftanın çubukları, son 20 haftanın
ısı haritası ve bugün en çok kullanılan üç uygulama/site. Pencere ya da sekme başlığı göstermez;
ekran paylaşımında görünse bile yalnızca uygulama/site adları ve süreler görünür.

Duvar kâğıdı yapmak için web sayfasını arka plan olarak gösterebilen bir araç gerekir, örneğin
Microsoft Store'daki ücretsiz **Lively Wallpaper**: yeni duvar kâğıdı eklerken adres olarak
`http://127.0.0.1:8765/dashboard` yaz. Panel sağda durur, sol taraf masaüstü simgelerine kalır;
5 tema (`gece`, `kagit`, `orman`, `karbon`, `gruvbox`) ve Ders/Proje takibiyle uyumludur. Zemini
saydam istersen `?saydam=1`, belirli bir temaya sabitlemek istersen `?tema=orman` ekleyebilirsin.

## Kamera modülü (isteğe bağlı, deneysel)

Kamera açıkken Heatmap, masada olup olmadığını anlar: kitap okurken ya da video izlerken klavyeye
dokunmasan da sayaç durmaz; masadan kalkınca durur; kafan uzun süre aşağıdaysa (not mu alıyorsun,
telefona mı bakıyorsun?) o süreyi "belirsiz" yapıp karar vermeyi sana bırakır. **Görüntü hiçbir
zaman kaydedilmez ya da gönderilmez.** Kamera analizi ayrı bir süreçte, kendi Python ortamında
çalışır. Kurulum ve kalibrasyon: [kamera_isci/README.md](kamera_isci/README.md).

> Ana uygulama tarafı test edildi; gerçek kamera + MediaPipe kısmı henüz gerçek bir kamerayla denenmedi.

## Ayarlar

İlk açılışta `config/config.ornek.toml` dosyası `config/config.toml` adıyla kopyalanır.

En kolayı arayüzün en altındaki **Ayarlar** bölümü: günlük hedef, süreler, uygulama ve site
listeleri, kart yazısı gibi ayarları oradan değiştirip **Ayarları kaydet**'e bas. Değişiklik
yeniden başlatmadan uygulanır; `config.toml`'daki yorumların korunur ve eski hâlinin kopyası
`data/yedek/` içine konur. Port, okunabilir adlar, siteler ve kategoriler gibi diğer ayarlar için
dosyayı elle düzenle (tepsi menüsünde "Ayar dosyasını aç") ve Heatmap'i yeniden başlat.

| Bölüm | Ne ayarlanır |
|---|---|
| `[tolerans]` | Sayacın başlama ve durma tolerans süreleri |
| `[pencere]` | Ders / ders dışı / tarayıcı süreç adları, bilinmeyen uygulamaların hükmü |
| `[baslik]` | Çalışma / çalışma dışı anahtar kelimeler ve siteler (`ders_alanlari`), video işaretleri, sayacı hiç etkilemeyen sekmeler |
| `[bosta]` | Boşta kalma eşiği ve video izlerken geçerli eşik |
| `[adlar]` | Süreç adı → dökümde görünen ad (`"Code.exe" = "VS Code"`) |
| `[siteler]` | Site adı → sekme başlığında aranan kelimeler ve alan adları; tanınmayanlar "Diğer web" olur |
| `[tarayici]` | Tarayıcı eklentisi modülü |
| `[kategoriler]` | Kategori adı → içindeki uygulama/site adları (dökümde gruplama için) |
| `[hedef]` | Günlük hedef (dakika; seri hesabında kullanılır) ve `gun_baslangici`: günün başladığı saat (`"00:00"`-`"12:00"`, varsayılan `"00:00"`). Gece geç çalışıyorsan `"04:00"` yap: 04:00'ten önceki çalışma önceki günün sayılır. Bulut (arkadaş kıyası, yarışlar) herkes için takvim gece yarısını kullanır. `gece_tasmasi_baslangic` (`"YYYY-AA-GG"`, boş = kapalı): bu günden sonra gün başlangıcını en çok 45 dk aralarla kesintisiz geçen çalışma, en geç 07:00'ye kadar başladığı güne yazılır |
| `[zincir]` | Zinciri Kırma: `otomatik_tak` (hedefe ulaşınca halkayı kendiliğinden tak) ve `kurtarma_dk` (bronz kurtarma halkası için en az dakika; `0` = kapalı) |
| `[tahmin]` | Öğrenen tahmin: öneriler, otomatik karar (varsayılan kapalı), güven eşiği |
| `[kart]` | Paylaşım kartının sol üstündeki yazı (`ust_metin`) |
| `[yedek]` | Günlük otomatik yedek ve kaç gün saklanacağı |
| `[kamera]` | Kamera modülü: eşik süreleri, kalibrasyon, kamerasız deneme senaryosu |

Her modül `etkin = false` ile kapatılabilir.

## JSON API

Sunucu yalnızca `127.0.0.1` üzerinde dinler. Etkileşimli dokümantasyon:
<http://127.0.0.1:8765/api/docs>

| Uç | Açıklama |
|---|---|
| `GET /api/surum` | Çalışan sürüm |
| `GET /api/ayarlar` · `POST /api/ayarlar` (`{"degisiklikler": {"hedef.gunluk_dk": 90}}`) | Düzenlenebilir ayarlar; kaydet ve yeniden başlatmadan uygula |
| `GET /api/durum` | Şu an algılanan durum, sayaç, bugünkü toplam, `bugun` (gün sınırına göre bugünün tarihi) ve `gun_baslangici_dk` (pencere başlığı içermez) |
| `GET /api/ozet/bugun` | Bugünkü ders süresi |
| `GET /api/ozet/hafta` | Bu haftanın gün gün süreleri |
| `GET /api/gunluk?baslangic=2026-11-01&bitis=2026-11-30` | Tarih aralığı için gün gün çalışma süresi + sağlık verisi (adım, egzersiz, uyku; yoksa `null`) |
| `GET /api/saglik` · `POST /api/saglik` · `DELETE /api/saglik/{tarih}` | Günlük sağlık verisi (`{"tarih": "2026-11-21", "adim": 8200, "egzersiz_dk": 30, "uyku_dk": 450}`; boş alan değişmez) |
| `GET /api/kamera` · `POST /api/kamera` (`{"acik": false}`) · `POST /api/kamera/kalibre` | Kamera durumu, geçici aç/kapat, kalibrasyon |
| `GET /api/dokum?baslangic=2026-11-16&bitis=2026-11-22&gruplama=kategori` | Sürenin uygulamalara/sitelere ya da kategorilere dağılımı (tarih verilmezse bugün) |
| `GET /api/seri` | Günlük hedef ve üst üste hedefe ulaşılan gün sayısı |
| `GET /api/zincir` | Zinciri Kırma: son 14 günün halkaları, bekleyen halka, kalkan hakkı, kilometre taşı |
| `POST /api/zincir/halka` | Zincire halka tak (tür: `tam`, `kurtarma` ya da `kalkan`) |
| `GET /api/isi-haritasi?bitis=2026-11-21&hafta=53` | Isı haritası: her gün için süre ve 0-4 seviye, seri istatistikleri |
| `GET /api/otomatik-baslatma` · `POST` (`{"acik": true}`) | Windows açılışında başlatma durumu |
| `GET /api/kart?tur=gunluk&tarih=2026-11-21&liste=kategori&tema=kagit` | Paylaşım kartı (PNG); `tur`: `gunluk`, `haftalik`, `aylik`, `yillik`; `liste`: `uygulama`, `kategori`, `proje`, `yok`; `tema`: `gece`, `kagit`, `orman`, `karbon`, `gruvbox`; `indir=true` dosya olarak indirir |
| `GET /api/zaman-cizelgesi?tarih=2026-11-16` | Günün şeridi: parçalar (günün başından dakika), hüküm, okunabilir ad; başlık içermez |
| `GET /api/odak-oturumu` · `POST` (`{"islem": "baslat", "tur": "hedefli", "hedef_dk": 50, "ritim": null}`; ayrıca `mola`, `devam`, `bitir`) | Odak Oturumu: canlı karne ve komutlar |
| `GET /api/odak-oturumlari` · `DELETE /api/odak-oturumlari/{id}` | Son 30 günün oturum karneleri; silmek takip kayıtlarına dokunmaz |
| `GET /api/karar-bekleyenler` · `POST` (`{"tur": "baslik", "deger": "...", "hukum": "ders"}`) | Bütün günlerdeki belirsizler ve toplu karar |
| `GET /api/tahmin` | Öğrenen modelin durumu (örnek sayısı, doğruluk, kapsam) |
| `GET /api/oturumlar?tarih=2026-11-16` | Bir günün oturumları (pencere başlığı içermez) |
| `POST /api/oturumlar/{id}/duzelt` | Oturumu düzelt (`{"hukum": "ders", "ogren": true, "kelime": null}`) |
| `GET /api/kurallar` · `DELETE /api/kurallar/{id}` | Öğrenilen kurallar |
| `POST /api/duraklat` | Takibi duraklat / sürdür (`{"duraklat": true}`) |
| `GET /api/disa-aktar/gunluk.csv` · `GET /api/disa-aktar/oturumlar.csv` | Excel için CSV (varsayılan son 365 gün; `baslangic`, `bitis`; oturumlarda başlıklar yalnızca `basliklar=true` ile) |
| `GET /api/dashboard` | Masaüstü dashboard'unun tek seferlik özeti (pencere başlığı içermez) |
| `POST /api/tarayici` | Tarayıcı eklentisinin raporu (`{"alan_adi": "youtube.com", "sesli": true, "odakta": true}`) |

Veri değiştiren istekler (`POST`, `DELETE`) `X-Heatmap: 1` başlığı taşımalıdır; yoksa `403` döner.
Bu, açık bir web sitesinin tarayıcın üzerinden bu API'ye gizlice istek göndermesini engeller.

Süreler saniye cinsindendir (`ders_sn`).

## Gizlilik

- Web sunucusu yalnızca bu bilgisayardan erişilebilir (`127.0.0.1`).
- **Bulut özellikleri isteğe bağlıdır.** `[bulut]` ayarları boş bırakılırsa ya da hesaba giriş
  yapılmazsa uygulama hiçbir kişisel veriyi internete göndermez; takip, ısı haritası, özetler ve
  tahmin modeli tamamen yerelde çalışır. Yalnızca güncelleme denetimi GitHub'a sürüm sorar.
- Tarayıcı eklentisi yalnızca site adını (`youtube.com`) ve ses durumunu, yalnızca bu bilgisayardaki
  Heatmap'e gönderir; adresin tamamı ve sayfa içeriği gönderilmez.
- Pencere başlıkları ve uygulama adları yalnızca `data/heatmap.db` dosyasında saklanır. Arayüzde
  başlıklar yalnızca karar vermen gereken yerde (Karar Bekleyenler ve öğrenilen kurallar) görünür.
- `data/` klasörü ve `config/config.toml` `.gitignore` içindedir; depoya girmez.
- Kamera modülü görüntüyü kaydetmez ve göndermez; kare analizden hemen sonra silinir ve ana
  uygulamaya yalnızca "yüz var / yok, kafa açısı" gibi sonuçlar gider. Bir test, kamera işçisinin
  kodunda kare kaydetme ya da ağ kodu bulunmadığını her çalıştırmada denetler.

### Bulut hesabı açarsanız ne paylaşılır?

Arkadaş kıyaslaması ve odak yarışları için Supabase kullanılır. Erişim kuralları veritabanında
(Row Level Security) tanımlıdır: [`supabase/schema.sql`](supabase/schema.sql).

| Veri | Buluta gider mi? | Kim görür? |
|---|---|---|
| Pencere/sekme başlıkları, URL'ler, uygulama adları, kamera | **Asla** | — |
| E-posta | Yalnızca giriş için | Arkadaşların **görmez** |
| Kullanıcı adı, görünen ad | Evet | Arkadaşların; istek ve yarışlarda karşı taraf yalnızca adını görür |
| Günlük toplam süre ve seri (gün başına tek sayı) | Evet | Kabul ettiğin arkadaşlar |
| Geçmiş günler | Varsayılan **kapalı**; açarsan son 30 gün | Kabul ettiğin arkadaşlar |
| Ders/proje adları | Varsayılan **kapalı** | Kabul ettiğin arkadaşlar |
| "Çalışıyor / Mola" durumu ve son görülme | Varsayılan **kapalı** | Kabul ettiğin arkadaşlar |
| Yarış skoru | Yarışa katılırsan | Yarıştakiler (yalnızca ad ve skor) |
| Tablet/telefon ders oturumları (Heatmap Mobil): uygulama paket adı, başlangıç/bitiş, cihaz adı | Yalnızca Heatmap Mobil'i kurarsan | **Yalnızca sen** (admin ve arkadaşlar okuyamaz; arkadaşlar yine yalnızca günlük toplamı görür) |

- Ders/proje adı paylaşımını kapatırken daha önce gönderilmiş adların da silinmesini seçebilirsin.
- Heatmap Mobil uygulama içeriğini, not metnini, dosya adını veya URL'yi okumaz; erişilebilirlik izni
  kullanmaz. Yalnızca "hangi ders uygulaması, ne zaman" bilgisini gönderir. Bilgisayar bu oturumları
  `[bulut] mobil_oturumlari_cek` açıksa çeker (varsayılan kapalı) ve aynı dakikaları iki kez saymaz.
  Tasarım: [`docs/heatmap-mobil-tasarim.md`](docs/heatmap-mobil-tasarim.md).
- Dürüst not: Supabase projesinin sahibi veritabanı panelinden buluta giden her şeyi teknik olarak
  görebilir. Bu yüzden buluta yalnızca yukarıdaki en az veri gönderilir.

## Dışa aktarma

Arayüzün en altındaki bağlantılarla son 365 günün verisini Excel'de açılan CSV dosyası olarak
indirebilirsin: **günlük özet** (gün gün çalışma dakikası, adım, egzersiz, uyku) ve **oturumlar**
(her oturum bir satır). Oturum dosyasında pencere başlıkları varsayılan olarak yer almaz.

## Yedek

Heatmap her gün veritabanının bir kopyasını `data/yedek/heatmap-YYYY-AA-GG.db` olarak alır ve son
7 günü saklar (`[yedek]` ayarı). Bir şey ters giderse **Ayarlar > Genel > Yedekten geri yükle**
bölümünden bir yedek seç: önce kaç günlük kaydın kaybolacağı gösterilir, onayladıktan sonra Heatmap'i
kapatıp (tepsi simgesi > Çıkış) yeniden açınca uygulanır. Şimdiki veri de
`heatmap-geri-yukleme-oncesi-…db` adıyla saklanır; bu dosyalar otomatik silinmez.

## Proje yapısı

```
Heatmap/
├── baslat.bat                # çift tıkla başlat
├── paketle.py                # tek dosya Heatmap.exe derler (PyInstaller)
├── config/config.ornek.toml  # varsayılan ayarlar (kişisel kopya: config.toml)
├── data/                     # veritabanı ve günlük dosyası (git dışı)
├── eklenti/                  # Brave/Chrome eklentisi (site adı + ses durumu)
├── kamera_isci/              # kamera analizi (ayrı süreç; MediaPipe)
├── heatmap/
│   ├── main.py               # parçaları kurar ve başlatır
│   ├── ayarlar.py            # ayar dosyasını okur
│   ├── sinyal.py             # Sinyal ve Dedektor: modüllerin ortak dili
│   ├── windows_api.py        # aktif pencere ve boşta süresini Windows'tan okur
│   ├── dedektorler/          # pencere.py, tarayici.py, baslik.py, bosta.py, kamera.py
│   ├── motor.py              # karar motoru
│   ├── takipci.py            # saniyelik takip döngüsü
│   ├── depo.py               # SQLite
│   ├── ozet.py               # okunabilir adlar, site ayırma, seri hesabı
│   ├── kart.py               # paylaşım kartı (PNG) çizimi
│   ├── yedek.py              # günlük veritabanı yedeği
│   ├── geri_yukleme.py       # yedekten geri yükleme
│   ├── tepsi.py              # sistem tepsisi ikonu
│   └── web/                  # api.py + static/ (HTML, CSS, JS)
└── tests/                    # motor, sınıflandırıcı ve uçtan uca testler
```

Kodu okumaya `sinyal.py` → `dedektorler/` → `motor.py` → `takipci.py` sırasıyla başlamak en kolayıdır.

## Geliştirme

```bat
.venv\Scripts\python -m pip install -r requirements-dev.txt
.venv\Scripts\python -m unittest -v
.venv\Scripts\python -m heatmap --tepsisiz
```

İkinci komut uygulamayı tepsi ikonu olmadan terminalde çalıştırır; `Ctrl+C` ile kapanır.
GitHub'a her push'ta testler Windows üzerinde otomatik çalışır (`.github/workflows/testler.yml`);
sonuç depo sayfasındaki **Actions** sekmesinde ve README'nin başındaki rozette görünür.

Yeni bir tespit modülü eklemek için `heatmap/sinyal.py` içindeki `Dedektor` sınıfından türetin,
`oku()` metodunu yazın ve `main.py` içindeki `dedektorleri_kur()` fonksiyonuna ekleyin.

## Sorun giderme

| Belirti | Ne yapmalı |
|---|---|
| `baslat.bat`'a tıkladım, hiçbir şey olmadı | Tepsi ikonuna bak (saatin yanındaki ok ▲ altında gizlenmiş olabilir). Yoksa `data/heatmap.log` dosyasının sonuna bak; çökme varsa "ÇÖKME" başlığıyla yazılır. |
| "Heatmap başlatılamadı" penceresi çıktı | Pencerede hatanın adı yazar; ayrıntısı `data/heatmap.log` içinde. "İçe aktarma hatası" ise `.venv` klasörünü silip `baslat.bat`'ı yeniden çalıştır. |
| Arayüzün üstünde sarı "Ayar dosyasında sorun var" kutusu | Kutuda hangi ayarın ve hangi satırın sorunlu olduğu yazar. Tepsiden "Ayar dosyasını aç" ile düzelt, Heatmap'i yeniden başlat. |
| Ayarı değiştirdim ama bir şey değişmedi | Arayüzdeki Ayarlar bölümünden kaydedilenler hemen uygulanır; dosyayı elle düzenlediysen tepsiden **Çıkış**, sonra `baslat.bat`. |
| Bir uygulama hep "belirsiz" çıkıyor | Düzeltme ekranında "Çalışmaydı / Çalışma değildi" de ve "bundan sonra da böyle say"ı işaretle; ya da süreç adını `config.toml`'daki listeye ekle. |
| "Modül sinyalleri"nde Tarayıcı satırı "Eklentiden haber yok" diyor | Eklenti kurulu mu (`brave://extensions`)? Heatmap'in portu 8765 değilse eklentideki adresi de değiştir ([eklenti/README.md](eklenti/README.md)). |
| Paylaşım kartı "Panoya kopyala" çalışmıyor | Tarayıcı izin vermiyor olabilir; "PNG olarak indir"i kullan. |
| Kamera "bilinmiyor" diyor | Kamerayı başka bir uygulama (Teams, Zoom) kullanıyor olabilir ya da kamera işçisi kurulmamış ([kamera_isci/README.md](kamera_isci/README.md)). |
| Bir şey bozuldu, verilerim gitti mi? | Her gün `data/yedek/` altına yedek alınır; "Yedek" bölümündeki adımlarla geri dönebilirsin. |

## Bilinen sınırlar

- Eklenti kurulu değilse site ayrımı sekme başlığına dayanır; başlığında site adı geçmeyen
  sayfalar "Diğer web" olarak toplanır ve duraklatılmış bir video, video eşiği (30 dk) dolana kadar
  izleniyor sayılır. Eklentiyle ikisi de çözülür.
- Eklenti yalnızca kurulduğu tarayıcıyı görür; video kendi düğmesiyle sessize alınırsa "oynamıyor" sayılır.
- YouTube başlığında kanal adı yer almaz; kanala göre kural yazılamaz.
- Microsoft Store uygulamaları (Ayarlar, Hesap Makinesi...) önde olduklarında gerçek adlarıyla
  tanınır; nadiren (uygulama yeni açılırken) `ApplicationFrameHost.exe` olarak görünebilirler.

Sürümlerde neyin değiştiği: [CHANGELOG.md](CHANGELOG.md). Sıradaki büyük işler: [ROADMAP.md](ROADMAP.md). Planlanan işler için [SONRAKI_ADIMLAR.md](SONRAKI_ADIMLAR.md) dosyasına bakın. Lisans: [MIT](LICENSE).
