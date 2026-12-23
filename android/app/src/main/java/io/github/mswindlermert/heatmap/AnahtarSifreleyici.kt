package io.github.mswindlermert.heatmap

import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import java.nio.charset.StandardCharsets
import java.security.KeyStore
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

/**
 * Supabase `refresh_token` degerini donanim destekli Android Keystore (`AES-256-GCM`) ile sifreler.
 *
 * Gizlilik ve guvenlik kurallari:
 * - Kullanicinin sifresi HICBIR ZAMAN diske veya Keystore'a yazilmaz.
 * - Yalnizca `refresh_token`, her sifrelemede Keystore'un urettigi rastgele 12 bayt IV ile
 *   `AES/GCM/NoPadding` kullanilarak saklanir; `access_token` yalnizca bellekte tutulur.
 */
object AnahtarSifreleyici {

    private const val KEYSTORE_SAGLAYICI = "AndroidKeyStore"
    private const val ANAHTAR_TAKMA_ADI = "heatmap_mobil_oturum_anahtari_v1"
    private const val DONUSUM = "AES/GCM/NoPadding"
    private const val ANAHTAR_BIT = 256
    private const val GCM_IV_BAYT = 12
    private const val GCM_ETIKET_BIT = 128

    /** Acik metni sifreleyip `Base64(12 bayt IV + sifreli veri)` olarak dondurur. */
    @Synchronized
    fun sifrele(acikMetin: String): String {
        if (acikMetin.isEmpty()) return ""
        val anahtar = anahtarGetirVeyaOlustur()
        val sifreleyici = Cipher.getInstance(DONUSUM)
        sifreleyici.init(Cipher.ENCRYPT_MODE, anahtar)
        val iv = sifreleyici.iv
        if (iv == null || iv.size != GCM_IV_BAYT) {
            throw IllegalStateException("Android Keystore beklenmeyen IV boyutu uretti.")
        }
        val sifreliBaytlar = sifreleyici.doFinal(acikMetin.toByteArray(StandardCharsets.UTF_8))
        val birlesik = ByteArray(iv.size + sifreliBaytlar.size)
        System.arraycopy(iv, 0, birlesik, 0, iv.size)
        System.arraycopy(sifreliBaytlar, 0, birlesik, iv.size, sifreliBaytlar.size)
        return Base64.encodeToString(birlesik, Base64.NO_WRAP)
    }

    /** Sifreli Base64 metnini cozer; anahtar gecersizlesmis veya veri bozulmussa `""` doner. */
    @Synchronized
    fun coz(sifreliBase64: String?): String {
        val temiz = sifreliBase64?.trim().orEmpty()
        if (temiz.isEmpty()) return ""
        return try {
            val birlesik = Base64.decode(temiz, Base64.NO_WRAP)
            if (birlesik.size <= GCM_IV_BAYT) return ""
            val anahtar = mevcutAnahtarGetir() ?: return ""
            val iv = birlesik.copyOfRange(0, GCM_IV_BAYT)
            val sifreliVeri = birlesik.copyOfRange(GCM_IV_BAYT, birlesik.size)
            val cozucu = Cipher.getInstance(DONUSUM)
            cozucu.init(Cipher.DECRYPT_MODE, anahtar, GCMParameterSpec(GCM_ETIKET_BIT, iv))
            String(cozucu.doFinal(sifreliVeri), StandardCharsets.UTF_8)
        } catch (_: Exception) {
            ""
        }
    }

    private fun mevcutAnahtarGetir(): SecretKey? {
        val depo = KeyStore.getInstance(KEYSTORE_SAGLAYICI).apply { load(null) }
        val kayit = depo.getEntry(ANAHTAR_TAKMA_ADI, null) as? KeyStore.SecretKeyEntry
        return kayit?.secretKey
    }

    private fun anahtarGetirVeyaOlustur(): SecretKey {
        mevcutAnahtarGetir()?.let { return it }
        val uretici = KeyGenerator.getInstance(
            KeyProperties.KEY_ALGORITHM_AES,
            KEYSTORE_SAGLAYICI
        )
        val kurallar = KeyGenParameterSpec.Builder(
            ANAHTAR_TAKMA_ADI,
            KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT
        )
            .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
            .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
            .setKeySize(ANAHTAR_BIT)
            .build()
        uretici.init(kurallar)
        return uretici.generateKey()
    }
}
