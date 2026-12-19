-- ============================================================================
--  HEATMAP — Supabase PostgreSQL Veritabanı Şeması, Fonksiyonlar ve RLS
--  Sürüm: v0.9.0 (Faz 1: Hesap, Günlük Özet, Yetkili Geri Bildirim
--                 + Faz 2: Arkadaşlar, Profil Isı Haritası ve Süreli Odak Yarışları)
--
--  GİZLİLİK İLKESİ:
--  Bu veritabanında HİÇBİR ZAMAN pencere başlığı, sekme başlığı, dosya yolu
--  veya ziyaret edilen URL saklanmaz. Yalnızca günlük toplam saniye, ders/proje
--  bazlı süre dağılımı, yarış odak saniyesi ve isteğe bağlı kısa durum tutulur.
--
--  Bu betik tekrar çalıştırılabilir (idempotent) şekilde yazılmıştır;
--  Supabase SQL Editor içine tek seferde yapıştırıp "Run" diyebilirsin.
-- ============================================================================

CREATE EXTENSION IF NOT EXISTS pgcrypto;

-- ============================================================================
--  1) YARDIMCI KOD ÜRETİCİLERİ VE TABLOLAR
-- ============================================================================

-- Kullanıcı adından tek tıkla kopyalanabilir, yüksek entropili Arkadaş Kodu üretir (örn. MERT-7K4M9Q)
CREATE OR REPLACE FUNCTION public.arkadas_kodu_uret(kullanici text DEFAULT 'HM')
RETURNS text
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    kok text;
    alfabe text := 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789';
    bayt bytea;
    rastgele text;
    aday text;
    i integer;
BEGIN
    kok := upper(regexp_replace(COALESCE(kullanici, ''), '[^a-zA-Z0-9]', '', 'g'));
    IF char_length(kok) < 2 THEN
        kok := 'HM';
    END IF;
    kok := substr(kok, 1, 6);

    LOOP
        -- pg_catalog yerlesik gen_random_uuid() (16 rastgele bayt; pgcrypto sema konumundan bagimsiz)
        bayt := decode(replace(gen_random_uuid()::text, '-', ''), 'hex');
        rastgele := '';
        FOR i IN 0..5 LOOP
            rastgele := rastgele || substr(alfabe, (get_byte(bayt, i) % length(alfabe)) + 1, 1);
        END LOOP;
        aday := kok || '-' || rastgele;

        EXIT WHEN NOT EXISTS (SELECT 1 FROM public.profiles WHERE friend_code = aday);
    END LOOP;

    RETURN aday;
END;
$$;

-- 1.1 Kullanıcı Profilleri
CREATE TABLE IF NOT EXISTS public.profiles (
    id                uuid PRIMARY KEY REFERENCES auth.users(id) ON DELETE CASCADE,
    username          text UNIQUE NOT NULL
                      CHECK (char_length(username) BETWEEN 3 AND 30 AND username ~ '^[a-z0-9_]+$'),
    display_name      text NOT NULL DEFAULT ''
                      CHECK (char_length(display_name) <= 60),
    friend_code       text UNIQUE NOT NULL
                      DEFAULT ('HM-' || upper(substr(replace(gen_random_uuid()::text, '-', ''), 1, 6))),
    role              text NOT NULL DEFAULT 'user'
                      CHECK (role IN ('admin', 'tester', 'user')),
    share_live_status boolean NOT NULL DEFAULT false,
    current_activity  text NOT NULL DEFAULT ''
                      CHECK (char_length(current_activity) <= 120),
    last_seen_at      timestamptz,
    created_at        timestamptz NOT NULL DEFAULT now(),
    updated_at        timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_profiles_friend_code_upper
    ON public.profiles (upper(friend_code));

-- 1.2 Günlük Çalışma Özetleri (Pencere başlığı veya URL KESİNLİKLE YOK)
CREATE TABLE IF NOT EXISTS public.daily_summaries (
    user_id                uuid NOT NULL REFERENCES public.profiles(id) ON DELETE CASCADE,
    day                    date NOT NULL,
    total_seconds          integer NOT NULL DEFAULT 0
                           CHECK (total_seconds BETWEEN 0 AND 86400),
    project_breakdown_json jsonb NOT NULL DEFAULT '{}'::jsonb
                           CHECK (jsonb_typeof(project_breakdown_json) = 'object'),
    streak_days            integer NOT NULL DEFAULT 0
                           CHECK (streak_days >= 0),
    updated_at             timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (user_id, day)
);

CREATE INDEX IF NOT EXISTS idx_daily_summaries_day
    ON public.daily_summaries (day DESC);

-- 1.3 Yetkili Geri Bildirim Kayıtları (Yalnızca tester ve admin rolleri için)
CREATE TABLE IF NOT EXISTS public.feedback_items (
    id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id      uuid NOT NULL REFERENCES public.profiles(id) ON DELETE CASCADE,
    category     text NOT NULL
                 CHECK (category IN ('hata', 'tasarim', 'fikir')),
    title        text NOT NULL
                 CHECK (char_length(trim(title)) BETWEEN 3 AND 140),
    description  text NOT NULL
                 CHECK (char_length(trim(description)) BETWEEN 5 AND 4000),
    context_json jsonb NOT NULL DEFAULT '{}'::jsonb
                 CHECK (jsonb_typeof(context_json) = 'object'),
    status       text NOT NULL DEFAULT 'yeni'
                 CHECK (status IN ('yeni', 'inceleniyor', 'yapildi', 'reddedildi')),
    admin_note   text NOT NULL DEFAULT ''
                 CHECK (char_length(admin_note) <= 2000),
    created_at   timestamptz NOT NULL DEFAULT now(),
    updated_at   timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_feedback_items_user_created
    ON public.feedback_items (user_id, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_feedback_items_status_created
    ON public.feedback_items (status, created_at DESC);

-- 1.4 Arkadaşlıklar
CREATE TABLE IF NOT EXISTS public.friendships (
    id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    requester_id uuid NOT NULL REFERENCES public.profiles(id) ON DELETE CASCADE,
    addressee_id uuid NOT NULL REFERENCES public.profiles(id) ON DELETE CASCADE,
    status       text NOT NULL DEFAULT 'pending'
                 CHECK (status IN ('pending', 'accepted', 'blocked')),
    created_at   timestamptz NOT NULL DEFAULT now(),
    updated_at   timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT friendships_farkli_kullanici CHECK (requester_id <> addressee_id)
);

-- A->B ile B->A çift kaydını veritabanı seviyesinde engelle
CREATE UNIQUE INDEX IF NOT EXISTS idx_friendships_cift_tekil
    ON public.friendships (LEAST(requester_id, addressee_id), GREATEST(requester_id, addressee_id));

CREATE INDEX IF NOT EXISTS idx_friendships_addressee_status
    ON public.friendships (addressee_id, status);

CREATE INDEX IF NOT EXISTS idx_friendships_requester_status
    ON public.friendships (requester_id, status);

-- 1.5 Süreli Odak Yarışları / Düello Odaları (1 saat / 2 saat / Bugün / Bu Hafta)
CREATE TABLE IF NOT EXISTS public.competitions (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    creator_id      uuid NOT NULL REFERENCES public.profiles(id) ON DELETE CASCADE,
    title           text NOT NULL
                    CHECK (char_length(trim(title)) BETWEEN 2 AND 100),
    description     text NOT NULL DEFAULT ''
                    CHECK (char_length(description) <= 500),
    duration_preset text NOT NULL DEFAULT '1h'
                    CHECK (duration_preset IN ('1h', '2h', 'today', 'week')),
    invite_code     text UNIQUE NOT NULL
                    DEFAULT ('ODAK-' || upper(substr(replace(gen_random_uuid()::text, '-', ''), 1, 5))),
    metric          text NOT NULL DEFAULT 'total_seconds'
                    CHECK (metric IN ('total_seconds', 'streak_days')),
    starts_at       timestamptz NOT NULL DEFAULT now(),
    ends_at         timestamptz NOT NULL,
    status          text NOT NULL DEFAULT 'active'
                    CHECK (status IN ('draft', 'active', 'completed', 'cancelled')),
    winner_user_id  uuid REFERENCES public.profiles(id) ON DELETE SET NULL,
    summary_json    jsonb NOT NULL DEFAULT '{}'::jsonb
                    CHECK (jsonb_typeof(summary_json) = 'object'),
    created_at      timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT competitions_tarih_sirasi CHECK (ends_at >= starts_at)
);

-- Daha önce Faz 1 şemasını çalıştırmış veritabanları için güvenli sütun/tür yükseltmeleri:
ALTER TABLE public.competitions ADD COLUMN IF NOT EXISTS duration_preset text NOT NULL DEFAULT '1h';
ALTER TABLE public.competitions ADD COLUMN IF NOT EXISTS winner_user_id uuid REFERENCES public.profiles(id) ON DELETE SET NULL;
ALTER TABLE public.competitions ADD COLUMN IF NOT EXISTS summary_json jsonb NOT NULL DEFAULT '{}'::jsonb;
-- Tür değişikliği yalnızca sütun henüz timestamptz değilse yapılır. Koşulsuz
-- ALTER, betik ikinci kez çalıştırıldığında ends_at'e bağlı politikalar
-- (competition_participants_guncelleme) yüzünden "cannot alter type of a column
-- used in a policy definition" hatası verir.
DO $$
DECLARE
    sutun text;
BEGIN
    FOREACH sutun IN ARRAY ARRAY['starts_at', 'ends_at'] LOOP
        IF EXISTS (
            SELECT 1 FROM information_schema.columns
            WHERE table_schema = 'public'
              AND table_name = 'competitions'
              AND column_name = sutun
              AND data_type <> 'timestamp with time zone'
        ) THEN
            EXECUTE format(
                'ALTER TABLE public.competitions ALTER COLUMN %I TYPE timestamptz USING %I::timestamptz',
                sutun, sutun
            );
        END IF;
    END LOOP;
END
$$;

CREATE INDEX IF NOT EXISTS idx_competitions_status_ends
    ON public.competitions (status, ends_at DESC);

CREATE INDEX IF NOT EXISTS idx_competitions_invite_upper
    ON public.competitions (upper(invite_code));

-- 1.6 Yarış Katılımcıları ve Canlı Skorları
CREATE TABLE IF NOT EXISTS public.competition_participants (
    competition_id  uuid NOT NULL REFERENCES public.competitions(id) ON DELETE CASCADE,
    user_id         uuid NOT NULL REFERENCES public.profiles(id) ON DELETE CASCADE,
    focused_seconds integer NOT NULL DEFAULT 0
                    CHECK (focused_seconds >= 0),
    session_count   integer NOT NULL DEFAULT 0
                    CHECK (session_count >= 0),
    joined_at       timestamptz NOT NULL DEFAULT now(),
    updated_at      timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (competition_id, user_id)
);

ALTER TABLE public.competition_participants ADD COLUMN IF NOT EXISTS focused_seconds integer NOT NULL DEFAULT 0;
ALTER TABLE public.competition_participants ADD COLUMN IF NOT EXISTS session_count integer NOT NULL DEFAULT 0;
ALTER TABLE public.competition_participants ADD COLUMN IF NOT EXISTS updated_at timestamptz NOT NULL DEFAULT now();

CREATE INDEX IF NOT EXISTS idx_competition_participants_user
    ON public.competition_participants (user_id);


-- ============================================================================
--  2) YETKİ FONKSİYONLARI, TETİKLEYİCİLER VE SOSYAL RPC FONKSİYONLARI
-- ============================================================================

CREATE OR REPLACE FUNCTION public.kullanici_rolu()
RETURNS text
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = public
AS $$
    SELECT role FROM public.profiles WHERE id = auth.uid();
$$;

CREATE OR REPLACE FUNCTION public.admin_mi()
RETURNS boolean
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = public
AS $$
    SELECT COALESCE(public.kullanici_rolu() = 'admin', false);
$$;

CREATE OR REPLACE FUNCTION public.geri_bildirim_yetkili_mi()
RETURNS boolean
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = public
AS $$
    SELECT COALESCE(public.kullanici_rolu() IN ('admin', 'tester'), false);
$$;

-- Kabul edilmiş arkadaş mı? (Günlük özet ve ısı haritası okuma yetkisi için)
CREATE OR REPLACE FUNCTION public.arkadas_mi(hedef_kullanici uuid)
RETURNS boolean
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = public
AS $$
    SELECT EXISTS (
        SELECT 1
        FROM public.friendships f
        WHERE f.status = 'accepted'
          AND (
              (f.requester_id = auth.uid() AND f.addressee_id = hedef_kullanici)
              OR (f.requester_id = hedef_kullanici AND f.addressee_id = auth.uid())
          )
    );
$$;

-- Bekleyen veya kabul edilmiş arkadaşlık kaydı var mı?
-- NOT: Artık hiçbir politika kullanmıyor (bekleyen istek sahibi profilin tamamını görmesin diye
-- profiles_okuma yalnızca arkadas_mi() kullanır; adlar bekleyen_istek_profilleri() RPC'sinden gelir).
-- Eski kurulumlarda başka bir yerden çağrılıyorsa kırılmasın diye silinmedi.
CREATE OR REPLACE FUNCTION public.arkadas_baglantisi_var_mi(hedef_kullanici uuid)
RETURNS boolean
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = public
AS $$
    SELECT EXISTS (
        SELECT 1
        FROM public.friendships f
        WHERE f.status IN ('pending', 'accepted')
          AND (
              (f.requester_id = auth.uid() AND f.addressee_id = hedef_kullanici)
              OR (f.requester_id = hedef_kullanici AND f.addressee_id = auth.uid())
          )
    );
$$;

-- Kullanıcı bu yarışın kurucusu mu? (Katılımcı tablosuna doğrudan INSERT yalnızca kurucuya açık;
-- diğer herkes davet koduyla yarisa_katil() RPC'si üzerinden katılır.)
CREATE OR REPLACE FUNCTION public.yaris_kurucusu_mu(hedef_yaris uuid)
RETURNS boolean
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = public
AS $$
    SELECT EXISTS (
        SELECT 1 FROM public.competitions c
        WHERE c.id = hedef_yaris AND c.creator_id = auth.uid()
    );
$$;

-- Kullanıcının belirtilen yarışa erişim yetkisi (oluşturucu veya katılımcı) var mı?
CREATE OR REPLACE FUNCTION public.yaris_uyesi_mi(hedef_yaris uuid)
RETURNS boolean
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = public
AS $$
    SELECT EXISTS (
        SELECT 1 FROM public.competitions c
        WHERE c.id = hedef_yaris AND c.creator_id = auth.uid()
    ) OR EXISTS (
        SELECT 1 FROM public.competition_participants cp
        WHERE cp.competition_id = hedef_yaris AND cp.user_id = auth.uid()
    );
$$;

-- Profil güncellenirken yetkisiz rol yükseltmeyi engeller.
CREATE OR REPLACE FUNCTION public.profil_guncelleme_koru()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
BEGIN
    NEW.updated_at := now();
    IF auth.uid() IS NOT NULL AND NOT public.admin_mi() THEN
        NEW.role := OLD.role;
        NEW.friend_code := OLD.friend_code;
        NEW.created_at := OLD.created_at;
    END IF;
    -- Canlı durum paylaşımı kapalıysa "son görülme" zamanı ve etkinlik metni bulutta TUTULMAZ.
    -- İstemci bu durumda zaten göndermiyor; bu satır eski sürüm istemcilere karşı sunucu güvencesi.
    IF NEW.share_live_status IS NOT TRUE THEN
        NEW.last_seen_at := NULL;
        NEW.current_activity := '';
    END IF;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_profiles_koru ON public.profiles;
CREATE TRIGGER trg_profiles_koru
    BEFORE UPDATE ON public.profiles
    FOR EACH ROW
    EXECUTE FUNCTION public.profil_guncelleme_koru();

-- Tek seferlik temizlik (tekrar çalıştırmak zararsız): paylaşımı kapalı profillerde daha önce
-- yazılmış "son görülme" ve etkinlik bilgisini sil.
UPDATE public.profiles
SET last_seen_at = NULL,
    current_activity = ''
WHERE share_live_status IS NOT TRUE
  AND (last_seen_at IS NOT NULL OR current_activity <> '');

-- Arkadaşlık kaydının tarafları (requester_id / addressee_id) oluşturulduktan sonra DEĞİŞTİRİLEMEZ.
-- Sütun yetkisi zaten yalnızca `status` için verilir; bu tetikleyici her rol için ek güvencedir.
CREATE OR REPLACE FUNCTION public.arkadaslik_taraflarini_koru()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = public
AS $$
BEGIN
    IF NEW.requester_id IS DISTINCT FROM OLD.requester_id
       OR NEW.addressee_id IS DISTINCT FROM OLD.addressee_id THEN
        RAISE EXCEPTION 'Arkadaşlık kaydının tarafları değiştirilemez.'
            USING ERRCODE = '42501';
    END IF;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_friendships_taraf_koru ON public.friendships;
CREATE TRIGGER trg_friendships_taraf_koru
    BEFORE UPDATE ON public.friendships
    FOR EACH ROW
    EXECUTE FUNCTION public.arkadaslik_taraflarini_koru();

-- Yarış katılımcısı satırı koruması:
--   * competition_id / user_id güncellemeyle değiştirilemez (satır başka yarışa "taşınamaz").
--     Eski istemcilerin upsert isteği bu sütunları aynı değerle yazdığı için sütun yetkisi var;
--     asıl engel bu tetikleyicidir.
--   * focused_seconds yarışın toplam süresini aşamaz: aşarsa süreye kırpılır (reddedilmez, böylece
--     saat kayması gibi sınır durumlarında meşru skor güncellemesi kaybolmaz). Süreyi istemci
--     ölçtüğü için tam hile koruması mümkün değil; bu yalnızca makul bir üst sınır.
CREATE OR REPLACE FUNCTION public.yaris_katilimcisini_koru()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    yaris_sure_sn integer;
BEGIN
    IF TG_OP = 'UPDATE' AND (
        NEW.competition_id IS DISTINCT FROM OLD.competition_id
        OR NEW.user_id IS DISTINCT FROM OLD.user_id
    ) THEN
        RAISE EXCEPTION 'Yarış katılımcısı kaydının yarışı veya kullanıcısı değiştirilemez.'
            USING ERRCODE = '42501';
    END IF;

    SELECT GREATEST(0, ceil(EXTRACT(EPOCH FROM (c.ends_at - c.starts_at))))::integer
    INTO yaris_sure_sn
    FROM public.competitions c
    WHERE c.id = NEW.competition_id;

    IF yaris_sure_sn IS NOT NULL AND NEW.focused_seconds > yaris_sure_sn THEN
        NEW.focused_seconds := yaris_sure_sn;
    END IF;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_competition_participants_koru ON public.competition_participants;
CREATE TRIGGER trg_competition_participants_koru
    BEFORE INSERT OR UPDATE ON public.competition_participants
    FOR EACH ROW
    EXECUTE FUNCTION public.yaris_katilimcisini_koru();

CREATE OR REPLACE FUNCTION public.updated_at_yenile()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    NEW.updated_at := now();
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_feedback_items_updated_at ON public.feedback_items;
CREATE TRIGGER trg_feedback_items_updated_at
    BEFORE UPDATE ON public.feedback_items
    FOR EACH ROW
    EXECUTE FUNCTION public.updated_at_yenile();

DROP TRIGGER IF EXISTS trg_friendships_updated_at ON public.friendships;
CREATE TRIGGER trg_friendships_updated_at
    BEFORE UPDATE ON public.friendships
    FOR EACH ROW
    EXECUTE FUNCTION public.updated_at_yenile();

DROP TRIGGER IF EXISTS trg_competition_participants_updated_at ON public.competition_participants;
CREATE TRIGGER trg_competition_participants_updated_at
    BEFORE UPDATE ON public.competition_participants
    FOR EACH ROW
    EXECUTE FUNCTION public.updated_at_yenile();

-- Yeni kayıt olunduğunda otomatik `profiles` satırı ve MERT-4821 biçimli Arkadaş Kodu oluşturur.
-- Metadata'da kullanıcı adı yoksa e-postadan türetilmez; gizlilik için rastgele `kullanici_xxxxxx` üretilir.
CREATE OR REPLACE FUNCTION public.yeni_kullanici_profili_olustur()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    ham_ad text;
    temiz_ad text;
    gorunen text;
    aday_ad text;
    yeni_kod text;
    alfabe text := 'abcdefghijklmnopqrstuvwxyz0123456789';
    bayt bytea;
    rastgele text;
    i integer;
BEGIN
    ham_ad := COALESCE(NEW.raw_user_meta_data ->> 'username', '');
    temiz_ad := regexp_replace(lower(ham_ad), '[^a-z0-9_]', '', 'g');
    IF char_length(temiz_ad) < 3 THEN
        bayt := decode(replace(gen_random_uuid()::text, '-', ''), 'hex');
        rastgele := '';
        FOR i IN 0..5 LOOP
            rastgele := rastgele || substr(alfabe, (get_byte(bayt, i) % length(alfabe)) + 1, 1);
        END LOOP;
        temiz_ad := 'kullanici_' || rastgele;
    END IF;
    temiz_ad := substr(temiz_ad, 1, 24);
    aday_ad := temiz_ad;

    IF EXISTS (SELECT 1 FROM public.profiles WHERE username = aday_ad) THEN
        aday_ad := substr(temiz_ad, 1, 20) || '_' || substr(replace(gen_random_uuid()::text, '-', ''), 1, 4);
    END IF;

    gorunen := COALESCE(
        NULLIF(trim(COALESCE(NEW.raw_user_meta_data ->> 'display_name', '')), ''),
        aday_ad
    );
    yeni_kod := public.arkadas_kodu_uret(aday_ad);

    INSERT INTO public.profiles (id, username, display_name, friend_code)
    VALUES (NEW.id, aday_ad, substr(gorunen, 1, 60), yeni_kod)
    ON CONFLICT (id) DO NOTHING;

    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS on_auth_user_created ON auth.users;
CREATE TRIGGER on_auth_user_created
    AFTER INSERT ON auth.users
    FOR EACH ROW
    EXECUTE FUNCTION public.yeni_kullanici_profili_olustur();

-- RPC 1: Arkadaş Kodu ile İstek Gönderme (tüm profilleri herkese açmadan güvenli arama)
CREATE OR REPLACE FUNCTION public.arkadas_istegi_gonder(girilen_kod text)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    ben uuid := auth.uid();
    temiz_kod text := upper(trim(COALESCE(girilen_kod, '')));
    hedef record;
    mevcut record;
    yeni_id uuid;
    son_saat_istek integer := 0;
BEGIN
    IF ben IS NULL THEN
        RAISE EXCEPTION 'Önce bulut hesabına giriş yapmalısın.';
    END IF;
    IF char_length(temiz_kod) < 4 THEN
        RAISE EXCEPTION 'Geçerli bir arkadaş kodu gir (örn. MERT-7K4M9Q).';
    END IF;

    -- Hız sınırı (Bulgu 6): saatlik en fazla 20 giden istek (kod taramasını zorlaştırır)
    SELECT COUNT(*)
    INTO son_saat_istek
    FROM public.friendships
    WHERE requester_id = ben
      AND created_at > now() - interval '1 hour';
    IF son_saat_istek >= 20 THEN
        RAISE EXCEPTION 'Çok fazla arkadaşlık isteği gönderdin; lütfen biraz bekleyip tekrar dene.';
    END IF;

    SELECT id, username, display_name, friend_code
    INTO hedef
    FROM public.profiles
    WHERE upper(friend_code) = temiz_kod
    LIMIT 1;

    IF hedef IS NULL THEN
        RAISE EXCEPTION 'Bu arkadaş koduna sahip kullanıcı bulunamadı.';
    END IF;
    IF hedef.id = ben THEN
        RAISE EXCEPTION 'Kendi arkadaş koduna istek gönderemezsin.';
    END IF;

    SELECT id, requester_id, addressee_id, status
    INTO mevcut
    FROM public.friendships
    WHERE (requester_id = ben AND addressee_id = hedef.id)
       OR (requester_id = hedef.id AND addressee_id = ben)
    LIMIT 1;

    IF mevcut IS NOT NULL THEN
        IF mevcut.status = 'accepted' THEN
            RAISE EXCEPTION 'Bu kullanıcı zaten arkadaş listende.';
        ELSIF mevcut.status = 'blocked' THEN
            RAISE EXCEPTION 'Bu kullanıcıya arkadaşlık isteği gönderilemiyor.';
        ELSIF mevcut.status = 'pending' AND mevcut.requester_id = ben THEN
            RAISE EXCEPTION 'Bu kullanıcıya zaten bekleyen bir isteğin var.';
        ELSIF mevcut.status = 'pending' AND mevcut.addressee_id = ben THEN
            -- Karşı taraf zaten sana istek göndermişse otomatik kabul et!
            UPDATE public.friendships
            SET status = 'accepted', updated_at = now()
            WHERE id = mevcut.id;
            RETURN jsonb_build_object(
                'id', mevcut.id,
                'durum', 'accepted',
                'otomatik_kabul', true,
                'kullanici', jsonb_build_object(
                    'username', hedef.username,
                    'display_name', hedef.display_name,
                    'friend_code', hedef.friend_code
                )
            );
        END IF;
    END IF;

    INSERT INTO public.friendships (requester_id, addressee_id, status)
    VALUES (ben, hedef.id, 'pending')
    RETURNING id INTO yeni_id;

    -- Güvenlik Bulgu 6: yanıtta hedef kullanıcının UUID kimliği (`id`) döndürülmez.
    RETURN jsonb_build_object(
        'id', yeni_id,
        'durum', 'pending',
        'otomatik_kabul', false,
        'kullanici', jsonb_build_object(
            'username', hedef.username,
            'display_name', hedef.display_name,
            'friend_code', hedef.friend_code
        )
    );
END;
$$;

-- RPC 2: Davet Koduyla Süreli Odak Yarışına Katılma
CREATE OR REPLACE FUNCTION public.yarisa_katil(girilen_kod text)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    ben uuid := auth.uid();
    temiz_kod text := upper(trim(COALESCE(girilen_kod, '')));
    yaris record;
BEGIN
    IF ben IS NULL THEN
        RAISE EXCEPTION 'Önce bulut hesabına giriş yapmalısın.';
    END IF;
    IF char_length(temiz_kod) < 4 THEN
        RAISE EXCEPTION 'Geçerli bir yarış davet kodu gir.';
    END IF;

    SELECT id, title, duration_preset, invite_code, starts_at, ends_at, status
    INTO yaris
    FROM public.competitions
    WHERE upper(invite_code) = temiz_kod
    LIMIT 1;

    IF yaris IS NULL THEN
        RAISE EXCEPTION 'Bu davet koduna sahip bir yarış bulunamadı.';
    END IF;
    IF yaris.status <> 'active' OR yaris.ends_at <= now() THEN
        RAISE EXCEPTION 'Bu yarış sona ermiş; yalnızca aktif yarışlara katılabilirsin.';
    END IF;

    INSERT INTO public.competition_participants (competition_id, user_id)
    VALUES (yaris.id, ben)
    ON CONFLICT (competition_id, user_id) DO NOTHING;

    RETURN jsonb_build_object(
        'id', yaris.id,
        'title', yaris.title,
        'duration_preset', yaris.duration_preset,
        'invite_code', yaris.invite_code,
        'starts_at', yaris.starts_at,
        'ends_at', yaris.ends_at,
        'status', yaris.status
    );
END;
$$;

-- RPC 3: Süresi Dolan Yarışı Sonuçlandırma ve Özet Sonuç Kartını Saklama
CREATE OR REPLACE FUNCTION public.yarisi_sonuclandir(hedef_yaris_id uuid)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    yaris record;
    siralama jsonb;
    toplam_sn integer;
    katilimci_sayisi integer;
    en_yuksek_sn integer;
    en_yuksek_adet integer;
    kazanan_id uuid := NULL;
    kazanan_kullanici text := '';
    kazanan_gorunen text := '';
    berabere boolean := false;
    ozet jsonb;
BEGIN
    IF auth.uid() IS NULL THEN
        RAISE EXCEPTION 'Yetkisiz istek.';
    END IF;
    IF NOT (public.yaris_uyesi_mi(hedef_yaris_id) OR public.admin_mi()) THEN
        RAISE EXCEPTION 'Bu yarışın üyesi değilsin.';
    END IF;

    SELECT * INTO yaris
    FROM public.competitions
    WHERE id = hedef_yaris_id
    FOR UPDATE;

    IF yaris IS NULL THEN
        RAISE EXCEPTION 'Yarış bulunamadı.';
    END IF;
    IF yaris.status = 'completed' THEN
        RETURN yaris.summary_json;
    END IF;
    -- Katılımcıların son skor eşitlemesi için 3 dk tolerans (O2)
    IF yaris.ends_at + interval '3 minutes' > now() THEN
        RAISE EXCEPTION 'Yarış süresi henüz dolmadı.';
    END IF;

    SELECT
        COALESCE(SUM(cp.focused_seconds), 0),
        COUNT(*),
        COALESCE(MAX(cp.focused_seconds), 0)
    INTO toplam_sn, katilimci_sayisi, en_yuksek_sn
    FROM public.competition_participants cp
    WHERE cp.competition_id = hedef_yaris_id;

    SELECT COUNT(*)
    INTO en_yuksek_adet
    FROM public.competition_participants cp
    WHERE cp.competition_id = hedef_yaris_id
      AND cp.focused_seconds = en_yuksek_sn
      AND en_yuksek_sn > 0;

    IF en_yuksek_sn > 0 THEN
        IF en_yuksek_adet > 1 THEN
            berabere := true;
        END IF;
        SELECT cp.user_id, p.username, p.display_name
        INTO kazanan_id, kazanan_kullanici, kazanan_gorunen
        FROM public.competition_participants cp
        JOIN public.profiles p ON p.id = cp.user_id
        WHERE cp.competition_id = hedef_yaris_id
        ORDER BY cp.focused_seconds DESC, cp.session_count DESC, cp.joined_at ASC
        LIMIT 1;
    END IF;

    SELECT COALESCE(
        jsonb_agg(
            jsonb_build_object(
                'sira', satir.sira,
                'user_id', satir.user_id,
                'username', satir.username,
                'display_name', satir.display_name,
                'focused_seconds', satir.focused_seconds,
                'session_count', satir.session_count
            )
            ORDER BY satir.sira
        ),
        '[]'::jsonb
    )
    INTO siralama
    FROM (
        SELECT
            ROW_NUMBER() OVER (ORDER BY cp.focused_seconds DESC, cp.session_count DESC, cp.joined_at ASC) AS sira,
            cp.user_id,
            p.username,
            p.display_name,
            cp.focused_seconds,
            cp.session_count
        FROM public.competition_participants cp
        JOIN public.profiles p ON p.id = cp.user_id
        WHERE cp.competition_id = hedef_yaris_id
    ) satir;

    ozet := jsonb_build_object(
        'tamamlanma_zamani', now(),
        'toplam_odak_sn', toplam_sn,
        'katilimci_sayisi', katilimci_sayisi,
        'kazanan_id', kazanan_id,
        'kazanan_username', kazanan_kullanici,
        'kazanan_display_name', kazanan_gorunen,
        'kazanan_odak_sn', en_yuksek_sn,
        'berabere', berabere,
        'siralama', siralama
    );

    UPDATE public.competitions
    SET status = 'completed',
        winner_user_id = CASE WHEN berabere THEN NULL ELSE kazanan_id END,
        summary_json = ozet
    WHERE id = hedef_yaris_id;

    RETURN ozet;
END;
$$;

-- RPC 4: Yarış ekranı için katılımcı adları (yalnızca üyesi olduğun yarışlar).
-- Profil tablosunu yarış üzerinden açmak yerine YALNIZCA ad alanlarını döndürür
-- (arkadaş kodu, canlı durum, son görülme vb. dönmez).
CREATE OR REPLACE FUNCTION public.yaris_katilimci_adlari(yaris_idler uuid[])
RETURNS TABLE (competition_id uuid, user_id uuid, username text, display_name text)
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = public
AS $$
    SELECT cp.competition_id, cp.user_id, p.username, p.display_name
    FROM public.competition_participants cp
    JOIN public.profiles p ON p.id = cp.user_id
    WHERE auth.uid() IS NOT NULL
      AND cardinality(yaris_idler) <= 100
      AND cp.competition_id = ANY (yaris_idler)
      AND public.yaris_uyesi_mi(cp.competition_id);
$$;

-- RPC 5: Bekleyen (gelen/giden) arkadaşlık isteklerindeki karşı tarafın YALNIZCA adları.
-- Bekleyen istek, profilin tamamını (canlı durum, son görülme, arkadaş kodu) okuma izni vermez.
CREATE OR REPLACE FUNCTION public.bekleyen_istek_profilleri()
RETURNS TABLE (id uuid, username text, display_name text)
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = public
AS $$
    SELECT p.id, p.username, p.display_name
    FROM public.friendships f
    JOIN public.profiles p
      ON p.id = CASE WHEN f.requester_id = auth.uid() THEN f.addressee_id ELSE f.requester_id END
    WHERE auth.uid() IS NOT NULL
      AND f.status = 'pending'
      AND (f.requester_id = auth.uid() OR f.addressee_id = auth.uid());
$$;

-- ============================================================================
--  3) ROL İZİNLERİ (GRANT / REVOKE) VE ROW LEVEL SECURITY (RLS) POLİTİKALARI
-- ============================================================================

-- Şema ve sequence izinleri (`authenticated` + şema keşfi için `anon` USAGE)
GRANT USAGE ON SCHEMA public TO anon, authenticated;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO authenticated;

-- Anonim kullanıcıların 6 tabloya doğrudan erişimini kapat; tüm erişim `authenticated` + RLS ile yönetilir
REVOKE ALL ON TABLE public.profiles FROM anon;
REVOKE ALL ON TABLE public.daily_summaries FROM anon;
REVOKE ALL ON TABLE public.feedback_items FROM anon;
REVOKE ALL ON TABLE public.friendships FROM anon;
REVOKE ALL ON TABLE public.competitions FROM anon;
REVOKE ALL ON TABLE public.competition_participants FROM anon;

-- Authenticated rolü için 6 tablo izni (PostgREST 42501 / 403 hatasını önler; satır kontrolü RLS'dedir)
GRANT SELECT, INSERT, UPDATE ON TABLE public.profiles TO authenticated;
GRANT SELECT, INSERT, UPDATE ON TABLE public.daily_summaries TO authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public.feedback_items TO authenticated;
GRANT SELECT, INSERT, DELETE ON TABLE public.friendships TO authenticated;
GRANT SELECT, INSERT, DELETE ON TABLE public.competitions TO authenticated;
GRANT SELECT, INSERT, DELETE ON TABLE public.competition_participants TO authenticated;

-- Sütun düzeyinde UPDATE yetkileri. Önce tablo genelindeki UPDATE geri alınır (bu, eski sütun
-- yetkilerini de siler), sonra yalnızca gereken sütunlar açılır; tekrar çalıştırmak zararsızdır.
--   friendships: istemci isteği kabul ederken yalnızca `status` gönderir.
REVOKE UPDATE ON TABLE public.friendships FROM authenticated;
GRANT UPDATE (status) ON TABLE public.friendships TO authenticated;
--   competitions: kurucu yalnızca başlığı güncelleyebilir; status/summary_json/winner_user_id
--   ve zaman sınırları yalnızca yarisi_sonuclandir() RPC'si tarafından yazılır (O6).
REVOKE UPDATE ON TABLE public.competitions FROM authenticated;
GRANT UPDATE (title) ON TABLE public.competitions TO authenticated;
--   competition_participants: skor alanları + eski istemcilerin upsert isteğinin aynı değerle yazdığı
--   kimlik sütunları. Kimlik sütunlarının DEĞİŞMESİNİ trg_competition_participants_koru reddeder.
REVOKE UPDATE ON TABLE public.competition_participants FROM authenticated;
GRANT UPDATE (competition_id, user_id, focused_seconds, session_count)
    ON TABLE public.competition_participants TO authenticated;

-- Yardımcı RLS ve Sosyal RPC fonksiyon çalıştırma izinleri
GRANT EXECUTE ON FUNCTION public.arkadas_kodu_uret(text) TO authenticated;
GRANT EXECUTE ON FUNCTION public.kullanici_rolu() TO authenticated;
GRANT EXECUTE ON FUNCTION public.admin_mi() TO authenticated;
GRANT EXECUTE ON FUNCTION public.geri_bildirim_yetkili_mi() TO authenticated;
GRANT EXECUTE ON FUNCTION public.arkadas_mi(uuid) TO authenticated;
GRANT EXECUTE ON FUNCTION public.arkadas_baglantisi_var_mi(uuid) TO authenticated;
GRANT EXECUTE ON FUNCTION public.yaris_uyesi_mi(uuid) TO authenticated;
GRANT EXECUTE ON FUNCTION public.arkadas_istegi_gonder(text) TO authenticated;
GRANT EXECUTE ON FUNCTION public.yarisa_katil(text) TO authenticated;
GRANT EXECUTE ON FUNCTION public.yarisi_sonuclandir(uuid) TO authenticated;
GRANT EXECUTE ON FUNCTION public.yaris_kurucusu_mu(uuid) TO authenticated;
GRANT EXECUTE ON FUNCTION public.yaris_katilimci_adlari(uuid[]) TO authenticated;
GRANT EXECUTE ON FUNCTION public.bekleyen_istek_profilleri() TO authenticated;

REVOKE EXECUTE ON FUNCTION public.arkadas_istegi_gonder(text) FROM anon;
REVOKE EXECUTE ON FUNCTION public.yarisa_katil(text) FROM anon;
REVOKE EXECUTE ON FUNCTION public.yarisi_sonuclandir(uuid) FROM anon;
-- Yeni fonksiyonlar: PostgreSQL varsayılan olarak EXECUTE iznini PUBLIC'e verir; yalnızca authenticated kalsın.
REVOKE EXECUTE ON FUNCTION public.yaris_kurucusu_mu(uuid) FROM PUBLIC, anon;
REVOKE EXECUTE ON FUNCTION public.yaris_katilimci_adlari(uuid[]) FROM PUBLIC, anon;
REVOKE EXECUTE ON FUNCTION public.bekleyen_istek_profilleri() FROM PUBLIC, anon;

-- Row Level Security (RLS) etkinleştirme

ALTER TABLE public.profiles ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.daily_summaries ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.feedback_items ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.friendships ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.competitions ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.competition_participants ENABLE ROW LEVEL SECURITY;

-- --- 3.1 profiles ---
-- Profilin tamamını yalnızca kendin ve KABUL EDİLMİŞ arkadaşların okuyabilir. Admin, yalnızca
-- geri bildirim göndermiş kişilerin profilini görür (geri bildirim panelinde gönderenin adı için);
-- diğer kullanıcıların profillerini göremez.
-- Bekleyen istekteki kişi yalnızca adları görür (bekleyen_istek_profilleri RPC'si);
-- aktif veya bitmiş yarıştaki katılımcı adları yaris_katilimci_adlari RPC'sinden gelir.
DROP POLICY IF EXISTS profiles_okuma ON public.profiles;
CREATE POLICY profiles_okuma ON public.profiles
    FOR SELECT
    TO authenticated
    USING (
        id = auth.uid()
        OR public.arkadas_mi(id)
        OR (
            public.admin_mi()
            AND EXISTS (
                SELECT 1 FROM public.feedback_items f
                WHERE f.user_id = profiles.id
            )
        )
    );

-- Eski sürümde profiles_okuma politikasının kullandığı ortak_yaris_var_mi artık hiçbir yerde
-- kullanılmıyor. Politika yukarıda yeniden oluşturulduğu için bağımlılık kalmadı; güvenle silinir.
DROP FUNCTION IF EXISTS public.ortak_yaris_var_mi(uuid);

DROP POLICY IF EXISTS profiles_ekleme ON public.profiles;
CREATE POLICY profiles_ekleme ON public.profiles
    FOR INSERT
    TO authenticated
    WITH CHECK (
        id = auth.uid()
        AND role = 'user'
    );

DROP POLICY IF EXISTS profiles_guncelleme ON public.profiles;
CREATE POLICY profiles_guncelleme ON public.profiles
    FOR UPDATE
    TO authenticated
    USING (id = auth.uid() OR public.admin_mi())
    WITH CHECK (id = auth.uid() OR public.admin_mi());

-- --- 3.2 daily_summaries (YALNIZCA kendin ve kabul edilmiş arkadaşlar) ---
-- Admin rolü dahi uygulama içinden başkasının günlük özetini okuyamaz; ortak yarış da okuma
-- izni VERMEZ (yarış skoru competition_participants tablosundadır).
DROP POLICY IF EXISTS daily_summaries_okuma ON public.daily_summaries;
CREATE POLICY daily_summaries_okuma ON public.daily_summaries
    FOR SELECT
    TO authenticated
    USING (
        user_id = auth.uid()
        OR public.arkadas_mi(user_id)
    );

DROP POLICY IF EXISTS daily_summaries_ekleme ON public.daily_summaries;
CREATE POLICY daily_summaries_ekleme ON public.daily_summaries
    FOR INSERT
    TO authenticated
    WITH CHECK (user_id = auth.uid());

DROP POLICY IF EXISTS daily_summaries_guncelleme ON public.daily_summaries;
CREATE POLICY daily_summaries_guncelleme ON public.daily_summaries
    FOR UPDATE
    TO authenticated
    USING (user_id = auth.uid())
    WITH CHECK (user_id = auth.uid());

-- --- 3.3 feedback_items ---
DROP POLICY IF EXISTS feedback_items_okuma ON public.feedback_items;
CREATE POLICY feedback_items_okuma ON public.feedback_items
    FOR SELECT
    TO authenticated
    USING (
        public.admin_mi()
        OR (user_id = auth.uid() AND public.geri_bildirim_yetkili_mi())
    );

DROP POLICY IF EXISTS feedback_items_ekleme ON public.feedback_items;
CREATE POLICY feedback_items_ekleme ON public.feedback_items
    FOR INSERT
    TO authenticated
    WITH CHECK (
        user_id = auth.uid()
        AND public.geri_bildirim_yetkili_mi()
        AND status = 'yeni'
        AND admin_note = ''
    );

DROP POLICY IF EXISTS feedback_items_admin_guncelleme ON public.feedback_items;
CREATE POLICY feedback_items_admin_guncelleme ON public.feedback_items
    FOR UPDATE
    TO authenticated
    USING (public.admin_mi())
    WITH CHECK (public.admin_mi());

DROP POLICY IF EXISTS feedback_items_admin_silme ON public.feedback_items;
CREATE POLICY feedback_items_admin_silme ON public.feedback_items
    FOR DELETE
    TO authenticated
    USING (public.admin_mi());

-- --- 3.4 friendships ---
DROP POLICY IF EXISTS friendships_okuma ON public.friendships;
CREATE POLICY friendships_okuma ON public.friendships
    FOR SELECT
    TO authenticated
    USING (
        requester_id = auth.uid()
        OR addressee_id = auth.uid()
        OR public.admin_mi()
    );

DROP POLICY IF EXISTS friendships_ekleme ON public.friendships;
CREATE POLICY friendships_ekleme ON public.friendships
    FOR INSERT
    TO authenticated
    WITH CHECK (
        requester_id = auth.uid()
        AND status = 'pending'
    );

-- Yalnızca isteğin gönderildiği kişi (addressee), yalnızca BEKLEYEN bir isteği ve yalnızca
-- 'accepted' ya da 'blocked' durumuna geçirebilir. Hangi sütunun değişebileceğini sütun yetkisi
-- (yalnızca status), tarafların değişmemesini trg_friendships_taraf_koru sağlar.
DROP POLICY IF EXISTS friendships_guncelleme ON public.friendships;
CREATE POLICY friendships_guncelleme ON public.friendships
    FOR UPDATE
    TO authenticated
    USING (
        (addressee_id = auth.uid() AND status = 'pending')
        OR public.admin_mi()
    )
    WITH CHECK (
        (addressee_id = auth.uid() AND status IN ('accepted', 'blocked'))
        OR public.admin_mi()
    );

DROP POLICY IF EXISTS friendships_silme ON public.friendships;
CREATE POLICY friendships_silme ON public.friendships
    FOR DELETE
    TO authenticated
    USING (requester_id = auth.uid() OR addressee_id = auth.uid() OR public.admin_mi());

-- --- 3.5 competitions & competition_participants ---
DROP POLICY IF EXISTS competitions_okuma ON public.competitions;
CREATE POLICY competitions_okuma ON public.competitions
    FOR SELECT
    TO authenticated
    USING (
        creator_id = auth.uid()
        OR public.yaris_uyesi_mi(id)
        OR public.admin_mi()
    );

DROP POLICY IF EXISTS competitions_ekleme ON public.competitions;
CREATE POLICY competitions_ekleme ON public.competitions
    FOR INSERT
    TO authenticated
    WITH CHECK (creator_id = auth.uid());

DROP POLICY IF EXISTS competitions_guncelleme ON public.competitions;
CREATE POLICY competitions_guncelleme ON public.competitions
    FOR UPDATE
    TO authenticated
    USING (creator_id = auth.uid() OR public.admin_mi())
    WITH CHECK (creator_id = auth.uid() OR public.admin_mi());

DROP POLICY IF EXISTS competitions_silme ON public.competitions;
CREATE POLICY competitions_silme ON public.competitions
    FOR DELETE
    TO authenticated
    USING (creator_id = auth.uid() OR public.admin_mi());

DROP POLICY IF EXISTS competition_participants_okuma ON public.competition_participants;
CREATE POLICY competition_participants_okuma ON public.competition_participants
    FOR SELECT
    TO authenticated
    USING (
        user_id = auth.uid()
        OR public.yaris_uyesi_mi(competition_id)
        OR public.admin_mi()
    );

-- Doğrudan INSERT yalnızca yarışın kurucusuna açık (yarışı kurarken kendini ekler). Diğer herkes
-- davet kodu ve "yarış aktif mi" kontrolü yapan yarisa_katil() RPC'si ile katılır.
DROP POLICY IF EXISTS competition_participants_katilma ON public.competition_participants;
CREATE POLICY competition_participants_katilma ON public.competition_participants
    FOR INSERT
    TO authenticated
    WITH CHECK (
        user_id = auth.uid()
        AND public.yaris_kurucusu_mu(competition_id)
    );

-- Skor güncellemesi yalnızca yarış aktifken (ve bitiş sonrası 3 dk tolerans içinde) yapılabilir (O6).
DROP POLICY IF EXISTS competition_participants_guncelleme ON public.competition_participants;
CREATE POLICY competition_participants_guncelleme ON public.competition_participants
    FOR UPDATE
    TO authenticated
    USING (
        user_id = auth.uid()
        AND EXISTS (
            SELECT 1 FROM public.competitions c
            WHERE c.id = competition_id
              AND c.status = 'active'
              AND now() <= c.ends_at + interval '3 minutes'
        )
    )
    WITH CHECK (
        user_id = auth.uid()
        AND EXISTS (
            SELECT 1 FROM public.competitions c
            WHERE c.id = competition_id
              AND c.status = 'active'
              AND now() <= c.ends_at + interval '3 minutes'
        )
    );

DROP POLICY IF EXISTS competition_participants_ayrilma ON public.competition_participants;
CREATE POLICY competition_participants_ayrilma ON public.competition_participants
    FOR DELETE
    TO authenticated
    USING (user_id = auth.uid() OR public.admin_mi());

-- ============================================================================
--  4) HEATMAP MOBİL: TABLET / TELEFON DERS OTURUMLARI
-- ============================================================================
-- Heatmap Mobil (Android) yalnızca kullanıcının seçtiği ders uygulamalarının ön plan
-- oturumlarını yazar: paket adı + başlangıç/bitiş + cihaz adı/türü. Uygulama içeriği, not metni,
-- dosya adı, pencere başlığı veya URL YOKTUR. Bilgisayardaki Heatmap bu satırları çekip yerel
-- süreye çift saymadan ekler (docs/heatmap-mobil-tasarim.md).
--
-- GİZLİLİK: satırları YALNIZCA sahibi okur/yazar/siler. Admin, arkadaş ya da yarış rakibi
-- okuyamaz (arkadaşlar yine yalnızca daily_summaries'teki günlük toplamı görür).
CREATE TABLE IF NOT EXISTS public.cihaz_oturumlari (
    user_id     uuid NOT NULL DEFAULT auth.uid() REFERENCES public.profiles(id) ON DELETE CASCADE,
    -- Tabletin ürettiği kimlik: sha256("hm-v1|cihaz_id|paket|başlangıç_ms"). Süren oturum her
    -- eşitlemede AYNI satırı günceller (on_conflict=user_id,id), kopya oluşmaz.
    id          text NOT NULL CHECK (id ~ '^[0-9a-f]{64}$'),
    cihaz_id    uuid NOT NULL,                                        -- kurulumda rastgele üretilir
    cihaz_adi   text NOT NULL CHECK (char_length(cihaz_adi) BETWEEN 1 AND 60),
    cihaz_turu  text NOT NULL CHECK (cihaz_turu IN ('tablet', 'telefon')),
    -- Tablet yalnızca ders oturumu gönderir (en az veri ilkesi); sütun ileride genişletilebilsin diye var.
    kategori    text NOT NULL DEFAULT 'ders' CHECK (kategori = 'ders'),
    -- Android paket adı. YouTube hiçbir zaman ders sayılmaz: sunucu da reddeder.
    uygulama    text NOT NULL CHECK (
                    char_length(uygulama) <= 150
                    AND uygulama ~ '^[A-Za-z][A-Za-z0-9_]*(\.[A-Za-z0-9_]+)+$'
                    AND uygulama !~ '^com\.google\.android\.(youtube|apps\.youtube)'
                ),
    baslangic   timestamptz NOT NULL,
    bitis       timestamptz NOT NULL,
    updated_at  timestamptz NOT NULL DEFAULT now(),   -- bilgisayar "son çekişten beri değişenleri" bununla ister
    PRIMARY KEY (user_id, id),
    CONSTRAINT cihaz_oturumlari_sure_kontrol
        CHECK (bitis > baslangic AND bitis - baslangic <= interval '6 hours')
);

CREATE INDEX IF NOT EXISTS idx_cihaz_oturumlari_guncelleme
    ON public.cihaz_oturumlari (user_id, updated_at);

DROP TRIGGER IF EXISTS trg_cihaz_oturumlari_updated_at ON public.cihaz_oturumlari;
CREATE TRIGGER trg_cihaz_oturumlari_updated_at
    BEFORE UPDATE ON public.cihaz_oturumlari
    FOR EACH ROW
    EXECUTE FUNCTION public.updated_at_yenile();

REVOKE ALL ON TABLE public.cihaz_oturumlari FROM anon;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public.cihaz_oturumlari TO authenticated;

ALTER TABLE public.cihaz_oturumlari ENABLE ROW LEVEL SECURITY;

-- Dört politikada da tek kural: satır senin mi? (admin_mi / arkadas_mi BİLEREK yok)
DROP POLICY IF EXISTS cihaz_oturumlari_okuma ON public.cihaz_oturumlari;
CREATE POLICY cihaz_oturumlari_okuma ON public.cihaz_oturumlari
    FOR SELECT
    TO authenticated
    USING (user_id = auth.uid());

DROP POLICY IF EXISTS cihaz_oturumlari_ekleme ON public.cihaz_oturumlari;
CREATE POLICY cihaz_oturumlari_ekleme ON public.cihaz_oturumlari
    FOR INSERT
    TO authenticated
    WITH CHECK (user_id = auth.uid());

DROP POLICY IF EXISTS cihaz_oturumlari_guncelleme ON public.cihaz_oturumlari;
CREATE POLICY cihaz_oturumlari_guncelleme ON public.cihaz_oturumlari
    FOR UPDATE
    TO authenticated
    USING (user_id = auth.uid())
    WITH CHECK (user_id = auth.uid());

DROP POLICY IF EXISTS cihaz_oturumlari_silme ON public.cihaz_oturumlari;
CREATE POLICY cihaz_oturumlari_silme ON public.cihaz_oturumlari
    FOR DELETE
    TO authenticated
    USING (user_id = auth.uid());

-- PostgREST şema ve yetki önbelleğini hemen yenile
NOTIFY pgrst, 'reload schema';
