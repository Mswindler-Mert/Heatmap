-- ============================================================================
--  HEATMAP — Supabase PostgreSQL Veritabanı Şeması ve RLS Politikaları
--  Sürüm: v0.8.0 (Faz 1: Hesap, Günlük Özet, Yetkili Geri Bildirim
--                 + Faz 2 Hazır Altyapı: Arkadaşlık ve Yarışlar)
--
--  GİZLİLİK İLKESİ:
--  Bu veritabanında HİÇBİR ZAMAN pencere başlığı, sekme başlığı, dosya yolu
--  veya ziyaret edilen URL saklanmaz. Yalnızca günlük toplam saniye, ders/proje
--  bazlı süre dağılımı ve isteğe bağlı kısa durum etiketi tutulur.
--
--  Bu betik tekrar çalıştırılabilir (idempotent) şekilde yazılmıştır;
--  Supabase SQL Editor içine tek seferde yapıştırıp "Run" diyebilirsin.
-- ============================================================================

CREATE EXTENSION IF NOT EXISTS pgcrypto;

-- ============================================================================
--  1) TABLOLAR
-- ============================================================================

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

-- 1.4 Arkadaşlıklar (Faz 2 için hazır)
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

-- 1.5 Dostluk Yarışları / Meydan Okumalar (Faz 2 için hazır)
CREATE TABLE IF NOT EXISTS public.competitions (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    creator_id  uuid NOT NULL REFERENCES public.profiles(id) ON DELETE CASCADE,
    title       text NOT NULL
                CHECK (char_length(trim(title)) BETWEEN 3 AND 100),
    description text NOT NULL DEFAULT ''
                CHECK (char_length(description) <= 500),
    invite_code text UNIQUE NOT NULL
                DEFAULT ('YR-' || upper(substr(replace(gen_random_uuid()::text, '-', ''), 1, 6))),
    metric      text NOT NULL DEFAULT 'total_seconds'
                CHECK (metric IN ('total_seconds', 'streak_days')),
    starts_at   date NOT NULL,
    ends_at     date NOT NULL,
    status      text NOT NULL DEFAULT 'active'
                CHECK (status IN ('draft', 'active', 'completed', 'cancelled')),
    created_at  timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT competitions_tarih_sirasi CHECK (ends_at >= starts_at)
);

-- 1.6 Yarış Katılımcıları (Faz 2 için hazır)
CREATE TABLE IF NOT EXISTS public.competition_participants (
    competition_id uuid NOT NULL REFERENCES public.competitions(id) ON DELETE CASCADE,
    user_id        uuid NOT NULL REFERENCES public.profiles(id) ON DELETE CASCADE,
    joined_at      timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (competition_id, user_id)
);

CREATE INDEX IF NOT EXISTS idx_competition_participants_user
    ON public.competition_participants (user_id);


-- ============================================================================
--  2) YARDIMCI FONKSİYONLAR VE TETİKLEYİCİLER (TRIGGERS)
-- ============================================================================

-- Mevcut oturumdaki kullanıcının rolünü döndürür (SECURITY DEFINER sayesinde
-- profiles RLS politikaları içinde sonsuz döngü oluşmaz).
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

-- İki kullanıcı arasında kabul edilmiş arkadaşlık var mı?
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

-- İki kullanıcı aynı yarışta katılımcı mı?
CREATE OR REPLACE FUNCTION public.ortak_yaris_var_mi(hedef_kullanici uuid)
RETURNS boolean
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = public
AS $$
    SELECT EXISTS (
        SELECT 1
        FROM public.competition_participants cp1
        JOIN public.competition_participants cp2
          ON cp1.competition_id = cp2.competition_id
        WHERE cp1.user_id = auth.uid()
          AND cp2.user_id = hedef_kullanici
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

-- Profil güncellenirken yetkisiz rol yükseltmeyi (self-promotion) engeller.
-- Not: Supabase SQL Editor üzerinden yönetici olarak çalıştırılan sorgularda
-- auth.uid() NULL olduğu için SQL Editor'den rol ataması serbestçe yapılabilir.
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
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_profiles_koru ON public.profiles;
CREATE TRIGGER trg_profiles_koru
    BEFORE UPDATE ON public.profiles
    FOR EACH ROW
    EXECUTE FUNCTION public.profil_guncelleme_koru();

-- updated_at sütununu otomatik yenileyen genel tetikleyici fonksiyonu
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

-- Supabase Auth üzerinden yeni kayıt olunduğunda otomatik `profiles` satırı açar.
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
BEGIN
    ham_ad := COALESCE(
        NEW.raw_user_meta_data ->> 'username',
        split_part(COALESCE(NEW.email, 'kullanici'), '@', 1)
    );
    temiz_ad := regexp_replace(lower(ham_ad), '[^a-z0-9_]', '', 'g');
    IF char_length(temiz_ad) < 3 THEN
        temiz_ad := 'kullanici_' || substr(replace(NEW.id::text, '-', ''), 1, 6);
    END IF;
    temiz_ad := substr(temiz_ad, 1, 24);
    aday_ad := temiz_ad;

    -- Aynı kullanıcı adı varsa sonuna kısa rastgele ek koy
    IF EXISTS (SELECT 1 FROM public.profiles WHERE username = aday_ad) THEN
        aday_ad := substr(temiz_ad, 1, 20) || '_' || substr(replace(gen_random_uuid()::text, '-', ''), 1, 4);
    END IF;

    gorunen := COALESCE(
        NULLIF(trim(COALESCE(NEW.raw_user_meta_data ->> 'display_name', '')), ''),
        aday_ad
    );

    INSERT INTO public.profiles (id, username, display_name)
    VALUES (NEW.id, aday_ad, substr(gorunen, 1, 60))
    ON CONFLICT (id) DO NOTHING;

    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS on_auth_user_created ON auth.users;
CREATE TRIGGER on_auth_user_created
    AFTER INSERT ON auth.users
    FOR EACH ROW
    EXECUTE FUNCTION public.yeni_kullanici_profili_olustur();


-- ============================================================================
--  3) ROW LEVEL SECURITY (RLS) POLİTİKALARI
-- ============================================================================

ALTER TABLE public.profiles ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.daily_summaries ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.feedback_items ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.friendships ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.competitions ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.competition_participants ENABLE ROW LEVEL SECURITY;

-- --- 3.1 profiles ---
DROP POLICY IF EXISTS profiles_okuma ON public.profiles;
CREATE POLICY profiles_okuma ON public.profiles
    FOR SELECT
    TO authenticated
    USING (
        id = auth.uid()
        OR public.admin_mi()
        OR public.arkadas_mi(id)
        OR public.ortak_yaris_var_mi(id)
    );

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

-- --- 3.2 daily_summaries ---
DROP POLICY IF EXISTS daily_summaries_okuma ON public.daily_summaries;
CREATE POLICY daily_summaries_okuma ON public.daily_summaries
    FOR SELECT
    TO authenticated
    USING (
        user_id = auth.uid()
        OR public.admin_mi()
        OR public.arkadas_mi(user_id)
        OR public.ortak_yaris_var_mi(user_id)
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

-- --- 3.4 friendships (Faz 2 hazır) ---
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

DROP POLICY IF EXISTS friendships_guncelleme ON public.friendships;
CREATE POLICY friendships_guncelleme ON public.friendships
    FOR UPDATE
    TO authenticated
    USING (addressee_id = auth.uid() OR requester_id = auth.uid())
    WITH CHECK (addressee_id = auth.uid() OR requester_id = auth.uid());

DROP POLICY IF EXISTS friendships_silme ON public.friendships;
CREATE POLICY friendships_silme ON public.friendships
    FOR DELETE
    TO authenticated
    USING (requester_id = auth.uid() OR addressee_id = auth.uid());

-- --- 3.5 competitions & competition_participants (Faz 2 hazır) ---
DROP POLICY IF EXISTS competitions_okuma ON public.competitions;
CREATE POLICY competitions_okuma ON public.competitions
    FOR SELECT
    TO authenticated
    USING (
        public.yaris_uyesi_mi(id)
        OR status = 'active'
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

DROP POLICY IF EXISTS competition_participants_okuma ON public.competition_participants;
CREATE POLICY competition_participants_okuma ON public.competition_participants
    FOR SELECT
    TO authenticated
    USING (
        user_id = auth.uid()
        OR public.yaris_uyesi_mi(competition_id)
        OR public.admin_mi()
    );

DROP POLICY IF EXISTS competition_participants_katilma ON public.competition_participants;
CREATE POLICY competition_participants_katilma ON public.competition_participants
    FOR INSERT
    TO authenticated
    WITH CHECK (user_id = auth.uid());

DROP POLICY IF EXISTS competition_participants_ayrilma ON public.competition_participants;
CREATE POLICY competition_participants_ayrilma ON public.competition_participants
    FOR DELETE
    TO authenticated
    USING (user_id = auth.uid() OR public.admin_mi());
