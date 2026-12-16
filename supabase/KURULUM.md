# Supabase Bulut Kurulum Rehberi (Heatmap v0.9.0+)

Heatmap **yerel-öncelikli (local-first)** çalışır: Supabase hiç bağlanmasa bile tüm takip, istatistikler ve paylaşım kartları %100 bu bilgisayarda çalışmaya devam eder. Arkadaşlarla ısı haritası kıyaslamak, **Süreli Odak Yarışları (1 sa / 2 sa / Bugün / Bu Hafta)** kurmak ve **Yetkili Geri Bildirim (`admin` / `tester`)** panelini kullanmak için aşağıdaki adımları tek seferde uygulayabilirsin.

---

## 1. Supabase Projesi Oluşturma

1. [supabase.com](https://supabase.com/) üzerinden ücretsiz bir proje oluştur.
2. Sol menüden **Project Settings → Data API** (veya **API Keys**) sayfasına gir ve şu iki değeri not al:
   - **Project URL** (`https://xxxxxxxxxxxx.supabase.co`)
   - **anon / public key** (`eyJ...` veya `sb_publishable_...` ile başlayan genel anahtar — **DİKKAT:** `service_role` gizli anahtarını **asla** uygulamaya veya arkadaşlarına verme!)
3. *(Önerilen)* Arkadaşlarınla hızlı kayıt olup hemen giriş yapabilmek için:
   - Sol menüden **Authentication → Providers → Email** bölümüne gir.
   - E-posta onay bağlantısı beklemek istemiyorsan **"Confirm email"** seçeneğini kapatıp **Save** düğmesine bas.

---

## 2. Veritabanı Şemasını Tek Tıkla Kurma

1. Supabase sol menüsünden **SQL Editor → New query** ekranını aç.
2. Bu klasördeki [`schema.sql`](schema.sql) dosyasının **tamamını** kopyala, SQL Editor'e yapıştır ve sağ alttaki **Run** (`Ctrl + Enter`) düğmesine bas.
3. `"Success. No rows returned"` mesajını gördüğünde hem Faz 1 (`profiles`, `daily_summaries`, `feedback_items`) hem de Faz 2 (`friendships`, `competitions`, `competition_participants`) tabloları, güvenli arkadaş/yarış RPC fonksiyonları (`arkadas_istegi_gonder`, `yarisa_katil`, `yarisi_sonuclandir`) ve tüm Row Level Security (RLS) politikaları tek seferde kurulmuş olur.

> **Gizlilik Güvencesi:** Bulut veritabanında pencere başlığı, sekme adı veya URL sütunu **bulunmaz**; yalnızca günlük toplam çalışma saniyesi, ders/proje süre özeti, yarış odak saniyesi ve isteğe bağlı canlı durum etiketi eşitlenir.
>
> **Güncelleme Notu (Gizlilik Sıkılaştırması):** Daha önce şemayı kurmuş olsan bile bu sürümle birlikte [`schema.sql`](schema.sql) dosyasını Supabase **SQL Editor** ekranında yeniden çalıştırman gerekir. Betik tekrar çalıştırılabilir (idempotent) yapıdadır; `daily_summaries_okuma` (admin erişimi kaldırıldı), `profiles_okuma` (ortak yarış profil okuma kaldırıldı) politikalarını ve `yeni_kullanici_profili_olustur` tetikleyicisini mevcut verilerine dokunmadan günceller.

---

## 3. Uygulamadan Hesap Açma ve Arkadaş Kodu (`MERT-4821`)

1. Heatmap arayüzünde **Ayarlar** sekmesine gir.
2. **Bulut Hesabı & Eşitleme** kartında **Supabase Proje URL** ve **Anon Key** alanlarını yapıştırıp **Bağlantıyı Kaydet** düğmesine tıkla.
   *(Arkadaşlarına `Heatmap.exe` verirken onların `config/config.toml` dosyasındaki `[bulut]` bölümüne aynı `supabase_url` ve `supabase_anon_key` değerlerini hazır yazabilirsin; RLS politikaları her kullanıcının yalnızca yetkili olduğu veriye erişmesini sağlar.)*
3. Aynı karttaki **Kayıt Ol** sekmesinden kendi hesabını oluştur (kayıt olduğun anda `MERT-4821` benzeri benzersiz arkadaş kodun otomatik üretilir; geçmiş yükleme varsayılan olarak kapalıdır, yalnızca bugünden itibaren günlük toplamların eşitlenir — istersen Ayarlar'dan son 30 günün yüklenmesini açabilirsin).
4. Sol menüdeki **Sosyal** sekmesinden arkadaş kodunu tek tıkla kopyalayıp arkadaşlarınla paylaşabilir, arkadaş ekleyip ısı haritalarını kıyaslayabilir ve davet kodlu (`ODAK-XXXXX`) süreli odak yarışları başlatabilirsin.

---

## 4. Kendi Hesabını `admin`, Arkadaşını `tester` Yapma

Güvenlik gereği yeni açılan her hesap otomatik olarak `user` rolüyle başlar ve kimse uygulama içinden kendi rolünü yükseltemez. Kayıt olduktan sonra Supabase **SQL Editor** ekranında aşağıdaki komutları çalıştır:

### A) E-posta adresine göre rol atama (En pratik yöntem)

```sql
-- 1) Kendi hesabını ADMIN yap (tüm geri bildirimleri görür, durum/not yazar, Antigravity promptu kopyalar):
UPDATE public.profiles
SET role = 'admin'
WHERE id = (SELECT id FROM auth.users WHERE email = 'SENIN_EPOSTAN@ornek.com');

-- 2) Arkadaşının hesabını TESTER yap (arayüzde 🐞 Geri Bildirim paneli açılır, bildirim gönderip takibini yapar):
UPDATE public.profiles
SET role = 'tester'
WHERE id = (SELECT id FROM auth.users WHERE email = 'ARKADASININ_EPOSTASI@ornek.com');
```

### B) Kullanıcı adına (`username`) göre rol atama

```sql
-- Kendi kullanıcı adını admin yap:
UPDATE public.profiles SET role = 'admin' WHERE username = 'mert';

-- Birden fazla arkadaşını tek seferde tester yap:
UPDATE public.profiles SET role = 'tester' WHERE username IN ('ali', 'ayse');
```

### C) Atanan rolleri ve arkadaş kodlarını doğrulama

```sql
SELECT p.username, p.display_name, p.role, p.friend_code, u.email
FROM public.profiles p
JOIN auth.users u ON u.id = p.id
ORDER BY p.created_at ASC;
```

Rolü güncelledikten sonra Heatmap arayüzündeki Bulut kartında **"Şimdi Eşitle"** düğmesine basman (veya sayfayı yenilemen) yeterlidir; sol menüde **`🐞 Geri Bildirim`** sekmesi anında aktif olur.
