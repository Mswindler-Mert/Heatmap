package io.github.mswindlermert.heatmap

import org.json.JSONArray
import java.time.Instant
import java.util.Locale

/**
 * Uzun cevrimdisi donemlerde Android `UsageStatsManager` ham olay budamasina karsi
 * toplanan `BulutOturumSatiri` kayitlarini yerel JSON kuyrugunda guvenceye alan saf JVM motoru.
 *
 * Kurallar:
 * - `(userId, id)` anahtariyla upsert/birlestirme yapar; ayni oturum uzadiginda (`bitis` buyudugunde)
 *   gunceller, daha kisa `bitis` ile asla ezmez.
 * - En cok `500` satir tutar; kapasite asilirsa en eski oturumlari budar.
 * - `simdiMs - 14 gun`den eski satirlari ve `Payload` / `DersUygulamalari` kurallarina uymayan
 *   (ornegin YouTube veya > 6 saat) satirlari otomatik eler.
 */
object CevrimdisiKuyruk {

    const val AZAMI_KAPASITE: Int = 500
    const val SAKLAMA_SURESI_GUN: Long = 14L
    const val SAKLAMA_SURESI_MS: Long = SAKLAMA_SURESI_GUN * 24L * 3600L * 1000L

    private val HEX_64_DESENI: Regex = Regex("^[0-9a-f]{64}$")

    /**
     * Bir `BulutOturumSatiri` kaydinin bulut sema ve gizlilik kurallarina tam uyup uymadigini dogrular.
     */
    fun satirGecerliMi(satir: BulutOturumSatiri): Boolean {
        if (!Payload.uuidGecerliMi(satir.userId) || !Payload.uuidGecerliMi(satir.cihazId)) {
            return false
        }
        if (!HEX_64_DESENI.matches(satir.id)) {
            return false
        }
        val temizTur = satir.cihazTuru.trim().lowercase(Locale.ROOT)
        if (temizTur !in Payload.GECERLI_CIHAZ_TURLERI) {
            return false
        }
        if (satir.kategori != Payload.KATEGORI_DERS) {
            return false
        }
        if (!DersUygulamalari.secilebilirMi(satir.uygulama)) {
            return false
        }
        if (satir.cihazAdi.isBlank() || satir.cihazAdi.length > Payload.EN_UZUN_CIHAZ_ADI) {
            return false
        }
        val baslangicAn = zamanCoz(satir.baslangic) ?: return false
        val bitisAn = zamanCoz(satir.bitis) ?: return false
        val sureSn = bitisAn.epochSecond - baslangicAn.epochSecond
        return sureSn in 1L..Payload.EN_UZUN_OTURUM_SN
    }

    /**
     * Yerel JSON dizisinden gecerli bekleyen satirlari okur. Bozuk JSON'da bos liste dondurur.
     * `simdiMs` verilirse 14 gunden eski kayitlar da elenir.
     */
    fun oku(hamJson: String?, simdiMs: Long? = null): List<BulutOturumSatiri> {
        val temiz = hamJson?.trim().orEmpty()
        if (temiz.isEmpty()) return emptyList()

        val dizi = try {
            JSONArray(temiz)
        } catch (_: Exception) {
            return emptyList()
        }

        val okunanlar = mutableListOf<BulutOturumSatiri>()
        for (i in 0 until dizi.length()) {
            val nesne = dizi.optJSONObject(i) ?: continue
            val satir = BulutOturumSatiri(
                userId = nesne.optString("user_id", "").trim(),
                id = nesne.optString("id", "").trim(),
                cihazId = nesne.optString("cihaz_id", "").trim(),
                cihazAdi = Payload.cihazAdiniTemizle(nesne.optString("cihaz_adi", "")),
                cihazTuru = nesne.optString("cihaz_turu", "").trim().lowercase(Locale.ROOT),
                kategori = nesne.optString("kategori", "").trim(),
                uygulama = nesne.optString("uygulama", "").trim(),
                baslangic = nesne.optString("baslangic", "").trim(),
                bitis = nesne.optString("bitis", "").trim()
            )
            if (satirGecerliMi(satir)) {
                okunanlar.add(satir)
            }
        }

        return temizleVeSinirla(okunanlar, simdiMs)
    }

    /**
     * Satir listesini yerel depoda saklanacak JSON dizisi metnine cevirir.
     * Bos listede bos metin (`""`) dondurur.
     */
    fun yaz(satirlar: List<BulutOturumSatiri>): String {
        val gecerliler = temizleVeSinirla(satirlar, simdiMs = null)
        if (gecerliler.isEmpty()) return ""
        return Payload.jsonDizisiOlustur(gecerliler)
    }

    /**
     * Mevcut kuyruk ile yeni toplanan satirlari `(userId, id)` anahtariyla birlestirir.
     * Ayni oturumun `bitis` zamani buyudugunde gunceller; daha kisa `bitis` ile ezmez.
     * 14 gunden eski, gecersiz/YouTube veya 500 kapasiteyi asan en eski kayitlari eler.
     */
    fun birlestir(
        mevcut: List<BulutOturumSatiri>,
        yeniler: List<BulutOturumSatiri>,
        simdiMs: Long
    ): List<BulutOturumSatiri> {
        val birlesik = ArrayList<BulutOturumSatiri>(mevcut.size + yeniler.size)
        birlesik.addAll(mevcut)
        birlesik.addAll(yeniler)
        return temizleVeSinirla(birlesik, simdiMs)
    }

    /**
     * Buluta basariyla gonderilen paket satirlarini mevcut kuyruktan dusurur.
     * Kuyruktaki ayni `(userId, id)` satiri daha yeni (daha buyuk) bir `bitis` tasiyorsa korunur.
     */
    fun gonderilenleriCikar(
        mevcut: List<BulutOturumSatiri>,
        gonderilenler: List<BulutOturumSatiri>
    ): List<BulutOturumSatiri> {
        if (mevcut.isEmpty() || gonderilenler.isEmpty()) return mevcut

        val gonderilenBitisler = HashMap<Pair<String, String>, Instant>(gonderilenler.size)
        for (satir in gonderilenler) {
            val bitisAn = zamanCoz(satir.bitis) ?: continue
            val anahtar = Pair(satir.userId, satir.id)
            val onceki = gonderilenBitisler[anahtar]
            if (onceki == null || bitisAn.isAfter(onceki)) {
                gonderilenBitisler[anahtar] = bitisAn
            }
        }

        val kalanlar = mutableListOf<BulutOturumSatiri>()
        for (satir in mevcut) {
            val anahtar = Pair(satir.userId, satir.id)
            val gonderilenBitis = gonderilenBitisler[anahtar]
            if (gonderilenBitis == null) {
                kalanlar.add(satir)
                continue
            }
            val mevcutBitis = zamanCoz(satir.bitis)
            if (mevcutBitis != null && mevcutBitis.isAfter(gonderilenBitis)) {
                kalanlar.add(satir)
            }
        }
        return kalanlar
    }

    /** JSON kuyrugundaki gecerli bekleyen oturum sayisini dondurur. */
    fun bekleyenSayisi(hamJson: String?, simdiMs: Long? = null): Int {
        return oku(hamJson, simdiMs).size
    }

    private fun temizleVeSinirla(
        satirlar: List<BulutOturumSatiri>,
        simdiMs: Long?
    ): List<BulutOturumSatiri> {
        val enEskiGecerliMs = simdiMs?.let { it - SAKLAMA_SURESI_MS }
        val harita = LinkedHashMap<Pair<String, String>, Pair<BulutOturumSatiri, Instant>>()

        for (satir in satirlar) {
            if (!satirGecerliMi(satir)) continue
            val bitisAn = zamanCoz(satir.bitis) ?: continue
            if (enEskiGecerliMs != null && bitisAn.toEpochMilli() < enEskiGecerliMs) {
                continue
            }

            val anahtar = Pair(satir.userId, satir.id)
            val onceki = harita[anahtar]
            if (onceki == null || bitisAn.isAfter(onceki.second)) {
                harita[anahtar] = Pair(satir, bitisAn)
            }
        }

        if (harita.isEmpty()) return emptyList()

        val enYeniler = if (harita.size > AZAMI_KAPASITE) {
            harita.values
                .sortedWith(
                    compareByDescending<Pair<BulutOturumSatiri, Instant>> { it.second }
                        .thenByDescending { zamanCoz(it.first.baslangic) ?: Instant.EPOCH }
                        .thenBy { it.first.id }
                )
                .take(AZAMI_KAPASITE)
                .map { it.first }
        } else {
            harita.values.map { it.first }
        }

        return enYeniler.sortedWith(
            compareBy<BulutOturumSatiri> { zamanCoz(it.baslangic) ?: Instant.EPOCH }
                .thenBy { zamanCoz(it.bitis) ?: Instant.EPOCH }
                .thenBy { it.id }
        )
    }

    private fun zamanCoz(isoMetin: String): Instant? {
        return try {
            Instant.parse(isoMetin.trim())
        } catch (_: Exception) {
            null
        }
    }
}
