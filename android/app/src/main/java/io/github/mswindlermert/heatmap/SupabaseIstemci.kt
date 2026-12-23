package io.github.mswindlermert.heatmap

import org.json.JSONObject
import java.io.IOException
import java.net.HttpURLConnection
import java.net.URI
import java.net.URL
import java.net.URLEncoder
import java.nio.charset.StandardCharsets
import java.util.Locale

/**
 * Ek HTTP kutuphanesi gerektirmeyen, standart `HttpURLConnection` tabanli Supabase istemcisi.
 *
 * Masaustu `heatmap/bulut.py` ile uyumlu kurallar:
 * - Sunucu adresi yalnizca `https://` ile baslayabilir.
 * - Oturumsuz Auth isteklerinde (`girisYap`, `tokenYenile`) `apikey` her zaman gonderilir;
 *   `Authorization: Bearer <anonKey>` ise YALNIZCA `!anonKey.startsWith("sb_publishable_")` iken
 *   eklenir (`sb_publishable_...` JWT degildir).
 * - `cihaz_oturumlari` yazma isteginde `on_conflict=user_id,id` ve
 *   `Prefer: resolution=merge-duplicates,return=minimal` basligi kullanilir.
 */
class SupabaseIstemci(
    private val urlSaglayici: () -> String,
    private val anonKeySaglayici: () -> String
) : BulutGonderici {

    /** E-posta ve sifre ile giris yapar; sifre yalnizca bu istekte kullanilir ve saklanmaz. */
    fun girisYap(eposta: String, sifre: String): OturumBilgisi {
        val temizEposta = eposta.trim()
        if (temizEposta.isEmpty() || sifre.isEmpty()) {
            throw BulutIstemciHatasi("E-posta ve şifre alanları boş bırakılamaz.")
        }

        val govde = JSONObject()
            .put("email", temizEposta)
            .put("password", sifre)
            .toString()

        val basliklar = oturumsuzBasliklar(anonKeySaglayici())
        val yanitMetni = istekGonder(
            yontem = "POST",
            yol = "/auth/v1/token?grant_type=password",
            basliklar = basliklar,
            govde = govde
        )
        return authYanitiniCoz(yanitMetni, yedekYenilemeJetoni = "", yedekEposta = temizEposta)
    }

    /** Kayitli `refresh_token` ile taze `access_token` (ve donduyse yeni `refresh_token`) alir. */
    override fun tokenYenile(yenilemeJetoni: String): OturumBilgisi {
        val temizJeton = yenilemeJetoni.trim()
        if (temizJeton.isEmpty()) {
            throw BulutYetkiHatasi("Yenileme anahtarı bulunamadı; lütfen yeniden giriş yap.")
        }

        val govde = JSONObject()
            .put("refresh_token", temizJeton)
            .toString()

        val basliklar = oturumsuzBasliklar(anonKeySaglayici())
        val yanitMetni = istekGonder(
            yontem = "POST",
            yol = "/auth/v1/token?grant_type=refresh_token",
            basliklar = basliklar,
            govde = govde
        )
        return authYanitiniCoz(yanitMetni, yedekYenilemeJetoni = temizJeton, yedekEposta = "")
    }

    /** Hazirlanan ders oturumu satirlarini `public.cihaz_oturumlari` tablosuna upsert eder. */
    override fun oturumlariGonder(erisimJetoni: String, satirlar: List<BulutOturumSatiri>) {
        if (satirlar.isEmpty()) return

        val basliklar = oturumluBasliklar(
            anonKey = anonKeySaglayici(),
            erisimJetoni = erisimJetoni,
            ekBasliklar = mapOf("Prefer" to "resolution=merge-duplicates,return=minimal")
        )
        val govde = Payload.jsonDizisiOlustur(satirlar)
        istekGonder(
            yontem = "POST",
            yol = "/rest/v1/cihaz_oturumlari?on_conflict=user_id,id",
            basliklar = basliklar,
            govde = govde
        )
    }

    /** Kullanicinin buluttaki tum mobil/tablet ders oturumlarini siler. */
    fun bulutVerisiniSil(erisimJetoni: String, userId: String) {
        val temizUserId = userId.trim()
        if (!Payload.uuidGecerliMi(temizUserId)) {
            throw BulutIstemciHatasi("Geçerli kullanıcı kimliği bulunamadı.")
        }

        val kodluUserId = URLEncoder.encode(temizUserId, "UTF-8")
        val basliklar = oturumluBasliklar(
            anonKey = anonKeySaglayici(),
            erisimJetoni = erisimJetoni,
            ekBasliklar = mapOf("Prefer" to "return=minimal")
        )
        istekGonder(
            yontem = "DELETE",
            yol = "/rest/v1/cihaz_oturumlari?user_id=eq.$kodluUserId",
            basliklar = basliklar,
            govde = null
        )
    }

    private fun istekGonder(
        yontem: String,
        yol: String,
        basliklar: Map<String, String>,
        govde: String?
    ): String {
        val kokUrl = urlDogrula(urlSaglayici())
        val tamUrl = "$kokUrl$yol"
        val baglanti = try {
            URL(tamUrl).openConnection() as HttpURLConnection
        } catch (hata: IOException) {
            throw BulutIstemciHatasi("Sunucu bağlantısı açılamadı.", null, hata)
        }

        try {
            baglanti.requestMethod = yontem
            baglanti.connectTimeout = ZAMAN_ASIMI_MS
            baglanti.readTimeout = ZAMAN_ASIMI_MS
            baglanti.useCaches = false
            baglanti.instanceFollowRedirects = false

            for ((ad, deger) in basliklar) {
                baglanti.setRequestProperty(ad, deger)
            }

            if (govde != null) {
                val baytlar = govde.toByteArray(StandardCharsets.UTF_8)
                baglanti.doOutput = true
                baglanti.setRequestProperty("Content-Type", "application/json; charset=utf-8")
                baglanti.setFixedLengthStreamingMode(baytlar.size)
                baglanti.outputStream.use { akis ->
                    akis.write(baytlar)
                }
            }

            val durumKodu = baglanti.responseCode
            val akis = if (durumKodu in 200..299) {
                baglanti.inputStream
            } else {
                baglanti.errorStream
            }
            val yanitGovdesi = akis
                ?.bufferedReader(StandardCharsets.UTF_8)
                ?.use { it.readText() }
                .orEmpty()

            if (durumKodu in 200..299) {
                return yanitGovdesi
            }

            val turkceMesaj = hataMesajiCevir(durumKodu, yanitGovdesi)
            if (durumKodu == 401 || durumKodu == 403 || yetkiHatasiMi(yanitGovdesi)) {
                throw BulutYetkiHatasi(turkceMesaj, durumKodu)
            }
            throw BulutIstemciHatasi(turkceMesaj, durumKodu)
        } catch (hata: BulutIstemciHatasi) {
            throw hata
        } catch (agHatasi: IOException) {
            throw BulutIstemciHatasi(
                "İnternet bağlantısı kurulamadı; ağ erişimini kontrol et.",
                null,
                agHatasi
            )
        } finally {
            baglanti.disconnect()
        }
    }

    companion object {
        const val ZAMAN_ASIMI_MS: Int = 15_000

        /** Sunucu adresinin gecerli bir `https://` URL'si oldugunu dogrular. */
        internal fun urlDogrula(hamUrl: String): String {
            val temiz = hamUrl.trim().trimEnd('/')
            if (temiz.isEmpty()) {
                throw BulutIstemciHatasi("Supabase sunucu adresi ayarlanmamış.")
            }
            val ayrisim = try {
                URI(temiz)
            } catch (_: Exception) {
                throw BulutIstemciHatasi("Supabase sunucu adresi geçersiz.")
            }
            val sema = ayrisim.scheme?.lowercase(Locale.ROOT).orEmpty()
            val host = ayrisim.host?.lowercase(Locale.ROOT).orEmpty()
            if (sema != "https" || host.isBlank()) {
                throw BulutIstemciHatasi("Güvenlik için Supabase adresi https:// ile başlamalıdır.")
            }
            val yol = ayrisim.path?.trimEnd('/').orEmpty()
            return "https://${ayrisim.authority}$yol"
        }

        /**
         * Oturumsuz Auth istekleri icin basliklari uretir.
         * `sb_publishable_...` anahtarlarinda `Authorization` basligi GONDERILMEZ.
         */
        internal fun oturumsuzBasliklar(anonKey: String): Map<String, String> {
            val temizAnahtar = anonKey.trim()
            if (temizAnahtar.isEmpty()) {
                throw BulutIstemciHatasi("Supabase anon anahtarı ayarlanmamış.")
            }
            val basliklar = LinkedHashMap<String, String>()
            basliklar["apikey"] = temizAnahtar
            if (!temizAnahtar.startsWith("sb_publishable_")) {
                basliklar["Authorization"] = "Bearer $temizAnahtar"
            }
            basliklar["Accept"] = "application/json"
            return basliklar
        }

        /** Oturumlu PostgREST istekleri icin basliklari uretir. */
        internal fun oturumluBasliklar(
            anonKey: String,
            erisimJetoni: String,
            ekBasliklar: Map<String, String> = emptyMap()
        ): Map<String, String> {
            val temizAnahtar = anonKey.trim()
            val temizJeton = erisimJetoni.trim()
            if (temizAnahtar.isEmpty()) {
                throw BulutIstemciHatasi("Supabase anon anahtarı ayarlanmamış.")
            }
            if (temizJeton.isEmpty()) {
                throw BulutYetkiHatasi("Oturum anahtarı bulunamadı; lütfen yeniden giriş yap.")
            }
            val basliklar = LinkedHashMap<String, String>()
            basliklar["apikey"] = temizAnahtar
            basliklar["Authorization"] = "Bearer $temizJeton"
            basliklar["Accept"] = "application/json"
            basliklar.putAll(ekBasliklar)
            return basliklar
        }

        internal fun authYanitiniCoz(
            hamGovde: String,
            yedekYenilemeJetoni: String,
            yedekEposta: String
        ): OturumBilgisi {
            val nesne = try {
                JSONObject(hamGovde)
            } catch (_: Exception) {
                throw BulutIstemciHatasi("Bulut kimlik yanıtı okunamadı.")
            }
            val erisim = nesne.optString("access_token", "").trim()
            val yenileme = nesne.optString("refresh_token", "").trim()
                .ifEmpty { yedekYenilemeJetoni.trim() }
            val kullanici = nesne.optJSONObject("user")
            val userId = kullanici?.optString("id", "")?.trim().orEmpty()
            val eposta = kullanici?.optString("email", "")?.trim().orEmpty()
                .ifEmpty { yedekEposta.trim() }

            if (erisim.isEmpty() || yenileme.isEmpty()) {
                throw BulutIstemciHatasi("Sunucu geçerli oturum anahtarı döndürmedi.")
            }
            if (userId.isNotEmpty() && !Payload.uuidGecerliMi(userId)) {
                throw BulutIstemciHatasi("Sunucu geçersiz kullanıcı kimliği döndürdü.")
            }
            return OturumBilgisi(
                userId = userId,
                eposta = eposta,
                erisimJetoni = erisim,
                yenilemeJetoni = yenileme
            )
        }

        private fun yetkiHatasiMi(hamGovde: String): Boolean {
            val kucuk = hamGovde.lowercase(Locale.ROOT)
            return "invalid refresh token" in kucuk ||
                "refresh_token_not_found" in kucuk ||
                "invalid_grant" in kucuk
        }

        private fun metinOku(nesne: JSONObject, anahtar: String): String {
            if (!nesne.has(anahtar) || nesne.isNull(anahtar)) return ""
            return nesne.optString(anahtar, "").trim()
        }

        internal fun hataMesajiCevir(kod: Int, hamGovde: String): String {
            val mesaj = try {
                val nesne = JSONObject(hamGovde)
                metinOku(nesne, "msg").ifBlank {
                    metinOku(nesne, "error_description").ifBlank {
                        metinOku(nesne, "message").ifBlank {
                            metinOku(nesne, "error")
                        }
                    }
                }
            } catch (_: Exception) {
                ""
            }.trim()

            val kucuk = mesaj.lowercase(Locale.ROOT)
            return when {
                "invalid login credentials" in kucuk ->
                    "E-posta veya şifre hatalı."

                "email not confirmed" in kucuk ->
                    "E-posta adresi henüz doğrulanmamış. Gelen kutunu kontrol et."

                "invalid refresh token" in kucuk ||
                    "refresh_token_not_found" in kucuk ||
                    "invalid_grant" in kucuk ->
                    "Oturum süresi doldu; lütfen yeniden giriş yap."

                "rate limit" in kucuk || kod == 429 ->
                    "Çok sık istek gönderildi; lütfen biraz bekleyip tekrar dene."

                "row-level security" in kucuk || kod == 403 ->
                    "Bu işlem için hesabının yetkisi bulunmuyor (HTTP 403)."

                kod == 401 ->
                    "Oturum süresi doldu veya anahtar geçersiz; lütfen yeniden giriş yap."

                kod >= 500 ->
                    "Bulut sunucusu şu an yanıt veremiyor (HTTP $kod)."

                else ->
                    "Bulut isteği başarısız oldu (HTTP $kod)."
            }
        }
    }
}
