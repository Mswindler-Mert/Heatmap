package app.heatmap.android

import android.app.usage.UsageEvents
import android.app.usage.UsageStatsManager
import android.content.Context
import android.os.Build

/**
 * Android `UsageStatsManager.queryEvents` uzerinden yalnizca ekran/yasam dongusu gecislerini okur.
 *
 * Gizlilik kurali:
 * - Ders listesinde OLMAYAN uygulamalarin paket adi bu sinifin disina dahi cikmaz.
 * - Ders disi bir uygulama on plana geldiginde `paket = null` ile `ON_PLANA` olayi uretilir;
 *   boylece acik ders oturumu o anda kapatilir fakat diger uygulamanin adi hafizada bile tasinmaz.
 */
class UsageOlayKaynagi(
    private val context: Context,
    private val dersPaketSaglayici: () -> Set<String>
) : OlayKaynagi {

    override fun izinVarMi(): Boolean = KullanimIzni.verildiMi(context)

    override fun olaylariOku(baslangicMs: Long, bitisMs: Long): List<KullanimOlayi> {
        if (bitisMs <= baslangicMs) return emptyList()
        if (!KullanimIzni.verildiMi(context)) return emptyList()

        val yonetici = context.getSystemService(UsageStatsManager::class.java) ?: return emptyList()
        val izinliler = DersUygulamalari.listeyiTemizle(dersPaketSaglayici())

        val hamOlaylar = try {
            yonetici.queryEvents(baslangicMs, bitisMs)
        } catch (_: SecurityException) {
            return emptyList()
        } ?: return emptyList()

        val sonuc = mutableListOf<KullanimOlayi>()
        val olay = UsageEvents.Event()

        while (hamOlaylar.hasNextEvent()) {
            hamOlaylar.getNextEvent(olay)
            val zaman = olay.timeStamp
            val tur = olay.eventType

            when {
                onPlanOlayiMi(tur) -> {
                    val hamPaket = olay.packageName
                    val guvenliPaket = if (hamPaket != null && hamPaket in izinliler) {
                        hamPaket
                    } else {
                        null
                    }
                    sonuc.add(
                        KullanimOlayi(
                            zamanMs = zaman,
                            paket = guvenliPaket,
                            tur = OlayTuru.ON_PLANA
                        )
                    )
                }

                arkaPlanOlayiMi(tur) -> {
                    val hamPaket = olay.packageName
                    if (hamPaket != null && hamPaket in izinliler) {
                        sonuc.add(
                            KullanimOlayi(
                                zamanMs = zaman,
                                paket = hamPaket,
                                tur = OlayTuru.ARKA_PLANA
                            )
                        )
                    }
                }

                tur == UsageEvents.Event.SCREEN_NON_INTERACTIVE -> {
                    sonuc.add(
                        KullanimOlayi(
                            zamanMs = zaman,
                            paket = null,
                            tur = OlayTuru.EKRAN_KAPANDI
                        )
                    )
                }

                cihazKapandiOlayiMi(tur) -> {
                    sonuc.add(
                        KullanimOlayi(
                            zamanMs = zaman,
                            paket = null,
                            tur = OlayTuru.CIHAZ_KAPANDI
                        )
                    )
                }
            }
        }

        return sonuc
    }

    private fun onPlanOlayiMi(tur: Int): Boolean {
        return if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            tur == UsageEvents.Event.ACTIVITY_RESUMED
        } else {
            @Suppress("DEPRECATION")
            tur == UsageEvents.Event.MOVE_TO_FOREGROUND
        }
    }

    private fun arkaPlanOlayiMi(tur: Int): Boolean {
        return if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            tur == UsageEvents.Event.ACTIVITY_PAUSED
        } else {
            @Suppress("DEPRECATION")
            tur == UsageEvents.Event.MOVE_TO_BACKGROUND
        }
    }

    private fun cihazKapandiOlayiMi(tur: Int): Boolean {
        return Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q &&
            tur == UsageEvents.Event.DEVICE_SHUTDOWN
    }
}
