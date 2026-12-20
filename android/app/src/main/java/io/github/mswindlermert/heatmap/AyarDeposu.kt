package io.github.mswindlermert.heatmap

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

    override fun basariliEsitlemeKaydet(zamanMs: Long, gonderilenSayisi: Int) {
        prefs.edit()
            .putLong(ANAHTAR_SON_BASARILI_MS, zamanMs)
            .putInt(ANAHTAR_SON_GONDERILEN, gonderilenSayisi.coerceAtLeast(0))
            .putString(ANAHTAR_SON_HATA, "")
            .apply()
    }

    override fun hataKaydet(mesaj: String) {
        prefs.edit()
            .putString(ANAHTAR_SON_HATA, Esitleyici.hataMesajiniTemizle(mesaj))
            .apply()
    }

    /** Basarili giris sonrasinda kullanici kimligini ve sifreli yenileme jetonunu kaydeder. */
    fun oturumKaydet(oturum: OturumBilgisi) {
        userId = oturum.userId
        eposta = oturum.eposta
        yenilemeJetoni = oturum.yenilemeJetoni
        sonHata = ""
    }

    /** Cikis yapildiginda sifreli jetonu ve hesap kimligini siler (cihazId ve ders listesi korunur). */
    fun cikisYap() {
        prefs.edit()
            .remove(ANAHTAR_USER_ID)
            .remove(ANAHTAR_EPOSTA)
            .remove(ANAHTAR_SIFRELI_JETON)
            .putString(ANAHTAR_SON_HATA, "")
            .apply()
    }

    companion object {
        private const val DOSYA_ADI = "heatmap_mobil_ayarlar"
        private const val ANAHTAR_CIHAZ_ID = "cihaz_id"
        private const val ANAHTAR_USER_ID = "user_id"
        private const val ANAHTAR_EPOSTA = "eposta"
        private const val ANAHTAR_SIFRELI_JETON = "sifreli_yenileme_jetoni"
        private const val ANAHTAR_DERS_PAKETLERI = "ders_paketleri"
        private const val ANAHTAR_SON_BASARILI_MS = "son_basarili_ms"
        private const val ANAHTAR_SON_HATA = "son_hata"
        private const val ANAHTAR_SON_GONDERILEN = "son_gonderilen_sayisi"
        private const val ANAHTAR_OZEL_URL = "ozel_supabase_url"
        private const val ANAHTAR_OZEL_ANON_KEY = "ozel_supabase_anon_key"
    }
}
