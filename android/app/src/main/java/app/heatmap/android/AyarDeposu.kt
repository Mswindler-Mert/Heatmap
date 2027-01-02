package app.heatmap.android

import android.content.Context
import android.content.SharedPreferences
import java.util.UUID

/**
 * Uygulama ayarlarini, secili ders paketlerini ve Keystore ile sifrelenmis yenileme jetonunu
 * `SharedPreferences` uzerinde saklayan yerel depo.
 */
class AyarDeposu(context: Context) : EsitlemeDeposu {

    private val uygulamaContext: Context = context.applicationContext
    private val prefs: SharedPreferences =
        uygulamaContext.getSharedPreferences(DOSYA_ADI, Context.MODE_PRIVATE)

    override val cihazId: String
        get() {
            val mevcut = prefs.getString(ANAHTAR_CIHAZ_ID, null)?.trim().orEmpty()
            if (Payload.uuidGecerliMi(mevcut)) {
                return mevcut
            }
            val yeni = UUID.randomUUID().toString()
            prefs.edit().putString(ANAHTAR_CIHAZ_ID, yeni).apply()
            return yeni
        }

    override val cihazAdi: String
        get() = CihazBilgisi.varsayilanCihazAdi()

    override val cihazTuru: String
        get() = CihazBilgisi.cihazTuru(uygulamaContext)

    override var userId: String
        get() = prefs.getString(ANAHTAR_USER_ID, null)?.trim().orEmpty()
        set(deger) {
            prefs.edit().putString(ANAHTAR_USER_ID, deger.trim()).apply()
        }

    var eposta: String
        get() = prefs.getString(ANAHTAR_EPOSTA, null)?.trim().orEmpty()
        set(deger) {
            prefs.edit().putString(ANAHTAR_EPOSTA, deger.trim()).apply()
        }

    override var yenilemeJetoni: String
        get() {
            val sifreli = prefs.getString(ANAHTAR_SIFRELI_JETON, null)
            return AnahtarSifreleyici.coz(sifreli)
        }
        set(deger) {
            val temiz = deger.trim()
            if (temiz.isEmpty()) {
                prefs.edit().remove(ANAHTAR_SIFRELI_JETON).apply()
            } else {
                val sifreli = try {
                    AnahtarSifreleyici.sifrele(temiz)
                } catch (_: Exception) {
                    ""
                }
                if (sifreli.isNotEmpty()) {
                    prefs.edit().putString(ANAHTAR_SIFRELI_JETON, sifreli).apply()
                }
            }
        }

    override var dersPaketleri: Set<String>
        get() {
            if (!prefs.contains(ANAHTAR_DERS_PAKETLERI)) {
                return DersUygulamalari.VARSAYILAN_PAKETLER
            }
            val kayitli = prefs.getStringSet(ANAHTAR_DERS_PAKETLERI, emptySet()).orEmpty()
            return DersUygulamalari.listeyiTemizle(HashSet(kayitli))
        }
        set(deger) {
            val temiz = DersUygulamalari.listeyiTemizle(deger)
            prefs.edit().putStringSet(ANAHTAR_DERS_PAKETLERI, HashSet(temiz)).apply()
        }

    override var sonBasariliMs: Long?
        get() {
            val deger = prefs.getLong(ANAHTAR_SON_BASARILI_MS, -1L)
            return if (deger > 0L) deger else null
        }
        set(deger) {
            if (deger == null || deger <= 0L) {
                prefs.edit().remove(ANAHTAR_SON_BASARILI_MS).apply()
            } else {
                prefs.edit().putLong(ANAHTAR_SON_BASARILI_MS, deger).apply()
            }
        }

    override val sonrakiTaramaMs: Long?
        get() = prefs.getLong(ANAHTAR_SONRAKI_TARAMA_MS, -1L).takeIf { it > 0L }

    override val taramaAltSiniriMs: Long?
        get() = prefs.getLong(ANAHTAR_TARAMA_ALT_SINIRI, -1L).takeIf { it > 0L }

    override val oturumNesli: Long
        get() = prefs.getLong(ANAHTAR_OTURUM_NESLI, 0L)

    override var sonHata: String
        get() = prefs.getString(ANAHTAR_SON_HATA, null).orEmpty()
        set(deger) {
            prefs.edit().putString(ANAHTAR_SON_HATA, deger.trim()).apply()
        }

    override var sonGonderilenSayisi: Int
        get() = prefs.getInt(ANAHTAR_SON_GONDERILEN, 0)
        set(deger) {
            prefs.edit().putInt(ANAHTAR_SON_GONDERILEN, deger.coerceAtLeast(0)).apply()
        }

    override var bekleyenOturumlarJson: String
        get() = prefs.getString(ANAHTAR_BEKLEYEN_OTURUMLAR, null).orEmpty()
        set(deger) {
            val temiz = deger.trim()
            if (temiz.isEmpty()) {
                prefs.edit().remove(ANAHTAR_BEKLEYEN_OTURUMLAR).apply()
            } else {
                prefs.edit().putString(ANAHTAR_BEKLEYEN_OTURUMLAR, temiz).apply()
            }
        }

    override var esitlemeGunluguJson: String
        get() = prefs.getString(ANAHTAR_ESITLEME_GUNLUGU, null).orEmpty()
        set(deger) {
            val temiz = deger.trim()
            if (temiz.isEmpty()) {
                prefs.edit().remove(ANAHTAR_ESITLEME_GUNLUGU).apply()
            } else {
                prefs.edit().putString(ANAHTAR_ESITLEME_GUNLUGU, temiz).apply()
            }
        }

    /** Mantiksal gun baslangic saati (varsayilan `"04:00"`, `"00:00"`..`"12:00"` arasi). */
    var gunBaslangici: String
        get() = GunlukOzetHesabi.gunBaslangiciniDogrula(
            prefs.getString(ANAHTAR_GUN_BASLANGICI, GunlukOzetHesabi.VARSAYILAN_GUN_BASLANGICI)
        )
        set(deger) {
            val temiz = GunlukOzetHesabi.gunBaslangiciniDogrula(deger)
            prefs.edit().putString(ANAHTAR_GUN_BASLANGICI, temiz).apply()
        }

    /** Bu cihazdaki gunluk calisma hedefi (dakika); 0 = hedef yok. Yalnizca cihazda durur. */
    var gunlukHedefDk: Int
        get() = prefs.getInt(ANAHTAR_GUNLUK_HEDEF, VARSAYILAN_HEDEF_DK).coerceIn(0, 24 * 60)
        set(deger) {
            prefs.edit().putInt(ANAHTAR_GUNLUK_HEDEF, deger.coerceIn(0, 24 * 60)).apply()
        }

    /** Kullanicinin Gelismis bolumunden elle girdigi Supabase URL'si (bossa BuildConfig kullanilir). */
    var ozelSupabaseUrl: String
        get() = prefs.getString(ANAHTAR_OZEL_URL, null)?.trim().orEmpty()
        set(deger) {
            prefs.edit().putString(ANAHTAR_OZEL_URL, deger.trim()).apply()
        }

    /** Kullanicinin Gelismis bolumunden elle girdigi Supabase Anon/Publishable anahtari. */
    var ozelSupabaseAnonKey: String
        get() = prefs.getString(ANAHTAR_OZEL_ANON_KEY, null)?.trim().orEmpty()
        set(deger) {
            prefs.edit().putString(ANAHTAR_OZEL_ANON_KEY, deger.trim()).apply()
        }

    /** Etkin Supabase URL'si: once kullanici ayari, yoksa derleme zamanindaki BuildConfig. */
    val etkinSupabaseUrl: String
        get() = ozelSupabaseUrl.ifEmpty { BuildConfig.SUPABASE_URL.trim() }

    /** Etkin Supabase Anon anahtari: once kullanici ayari, yoksa derleme zamanindaki BuildConfig. */
    val etkinSupabaseAnonKey: String
        get() = ozelSupabaseAnonKey.ifEmpty { BuildConfig.SUPABASE_ANON_KEY.trim() }

    val baglantiHazirMi: Boolean
        get() = etkinSupabaseUrl.isNotBlank() && etkinSupabaseAnonKey.isNotBlank()

    val girisYapildiMi: Boolean
        get() = baglantiHazirMi && userId.isNotBlank() && yenilemeJetoni.isNotBlank()

    override fun basariliEsitlemeKaydet(zamanMs: Long, gonderilenSayisi: Int, sonrakiTaramaMs: Long) {
        prefs.edit()
            .putLong(ANAHTAR_SON_BASARILI_MS, zamanMs)
            .putLong(ANAHTAR_SONRAKI_TARAMA_MS, sonrakiTaramaMs)
            .putInt(ANAHTAR_SON_GONDERILEN, gonderilenSayisi.coerceAtLeast(0))
            .putString(ANAHTAR_SON_HATA, "")
            .apply()
    }

    override fun hataKaydet(mesaj: String) {
        prefs.edit()
            .putString(ANAHTAR_SON_HATA, Esitleyici.hataMesajiniTemizle(mesaj))
            .apply()
    }

    /**
     * Basarili giris sonrasinda kullanici kimligini ve sifreli yenileme jetonunu kaydeder.
     * Jeton sifrelenemezse hicbir sey yazmaz ve hata firlatir (yarim oturum kalmaz).
     * Onceki oturumdan farkli bir hesaba giriliyorsa [simdiMs] oncesi bu hesaba gonderilmez.
     */
    fun oturumKaydet(oturum: OturumBilgisi, simdiMs: Long) {
        val sifreli = try {
            AnahtarSifreleyici.sifrele(oturum.yenilemeJetoni.trim())
        } catch (_: Exception) {
            ""
        }
        if (sifreli.isEmpty()) {
            throw BulutIstemciHatasi("Oturum anahtarı bu cihazda güvenli biçimde saklanamadı.")
        }
        synchronized(OturumKilidi) {
            val onceki = prefs.getString(ANAHTAR_ONCEKI_USER_ID, null)
            val duzenleyici = prefs.edit()
                .putString(ANAHTAR_USER_ID, oturum.userId.trim())
                .putString(ANAHTAR_EPOSTA, oturum.eposta.trim())
                .putString(ANAHTAR_SIFRELI_JETON, sifreli)
                .putString(ANAHTAR_SON_HATA, "")
                .putLong(ANAHTAR_OTURUM_NESLI, oturumNesli + 1)
            if (onceki != null && onceki != oturum.userId.trim()) {
                duzenleyici.putLong(ANAHTAR_TARAMA_ALT_SINIRI, simdiMs)
            }
            duzenleyici.apply()
        }
    }

    /**
     * Bekleyen cevrimdisi oturum kuyrugunu sifirlar. [simdiMs] oncesi yeniden taranmaz;
     * yoksa silinen oturumlar sonraki esitlemede geri gelirdi.
     */
    fun bekleyenKuyruguTemizle(simdiMs: Long) {
        prefs.edit()
            .remove(ANAHTAR_BEKLEYEN_OTURUMLAR)
            .putLong(ANAHTAR_TARAMA_ALT_SINIRI, simdiMs)
            .apply()
    }

    /** Cikis: jeton, hesap kimligi, bekleyen kuyruk ve esitleme imlecleri silinir. */
    fun cikisYap() {
        synchronized(OturumKilidi) {
            val giden = userId
            val duzenleyici = prefs.edit()
                .remove(ANAHTAR_USER_ID)
                .remove(ANAHTAR_EPOSTA)
                .remove(ANAHTAR_SIFRELI_JETON)
                .remove(ANAHTAR_BEKLEYEN_OTURUMLAR)
                .remove(ANAHTAR_ESITLEME_GUNLUGU)
                .remove(ANAHTAR_SON_BASARILI_MS)
                .remove(ANAHTAR_SONRAKI_TARAMA_MS)
                .remove(ANAHTAR_SON_GONDERILEN)
                .putString(ANAHTAR_SON_HATA, "")
                .putLong(ANAHTAR_OTURUM_NESLI, oturumNesli + 1)
            if (giden.isNotEmpty()) duzenleyici.putString(ANAHTAR_ONCEKI_USER_ID, giden)
            duzenleyici.apply()
        }
    }

    companion object {
        private const val DOSYA_ADI = "heatmap_mobil_ayarlar"
        private const val ANAHTAR_CIHAZ_ID = "cihaz_id"
        private const val ANAHTAR_USER_ID = "user_id"
        private const val ANAHTAR_EPOSTA = "eposta"
        private const val ANAHTAR_SIFRELI_JETON = "sifreli_yenileme_jetoni"
        private const val ANAHTAR_DERS_PAKETLERI = "ders_paketleri"
        private const val ANAHTAR_SON_BASARILI_MS = "son_basarili_ms"
        private const val ANAHTAR_SONRAKI_TARAMA_MS = "sonraki_tarama_ms"
        private const val ANAHTAR_TARAMA_ALT_SINIRI = "tarama_alt_siniri_ms"
        private const val ANAHTAR_OTURUM_NESLI = "oturum_nesli"
        private const val ANAHTAR_ONCEKI_USER_ID = "onceki_user_id"
        private const val ANAHTAR_SON_HATA = "son_hata"
        private const val ANAHTAR_SON_GONDERILEN = "son_gonderilen_sayisi"
        private const val ANAHTAR_BEKLEYEN_OTURUMLAR = "bekleyen_oturumlar_json"
        private const val ANAHTAR_ESITLEME_GUNLUGU = "esitleme_gunlugu_json"
        private const val ANAHTAR_GUN_BASLANGICI = "gun_baslangici"
        private const val ANAHTAR_GUNLUK_HEDEF = "gunluk_hedef_dk"
        private const val VARSAYILAN_HEDEF_DK = 60
        private const val ANAHTAR_OZEL_URL = "ozel_supabase_url"
        private const val ANAHTAR_OZEL_ANON_KEY = "ozel_supabase_anon_key"
    }
}
