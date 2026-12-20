package io.github.mswindlermert.heatmap

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent

/**
 * Cihaz yeniden basladiginda veya uygulama guncellendiginde 15 dakikalik WorkManager
 * periyodik esitleme gorevini guvence altina alan sistem alicisi.
 */
class CihazAcilisAlicisi : BroadcastReceiver() {

    override fun onReceive(context: Context?, intent: Intent?) {
        val ctx = context ?: return
        val eylem = intent?.action ?: return
        if (eylem == Intent.ACTION_BOOT_COMPLETED || eylem == Intent.ACTION_MY_PACKAGE_REPLACED) {
            val depo = AyarDeposu(ctx)
            if (depo.girisYapildiMi) {
                EsitlemePlanlayici.periyodikPlanla(ctx)
            }
        }
    }
}
