package io.github.mswindlermert.heatmap

import android.app.PendingIntent
import android.appwidget.AppWidgetManager
import android.appwidget.AppWidgetProvider
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.widget.RemoteViews

/**
 * Ana ekran "Bugünkü ders süresi" widget'ı. Yalnızca cihazda hesaplanan mantıksal gün (varsayılan `04:00`)
 * toplamını, en uzun bloğu ve derin odak blok sayısını gösterir; buluta hiçbir şey göndermez.
 * Yenileme: sistem periyodu (30 dk), her arka plan eşitlemesi ve uygulama ana ekranı açıldığında.
 */
class DersSuresiWidget : AppWidgetProvider() {

    override fun onUpdate(
        context: Context,
        appWidgetManager: AppWidgetManager,
        appWidgetIds: IntArray
    ) {
        // UsageStats okuması ana iş parçacığında yapılmaz.
        val bekleyen = goAsync()
        Thread {
            try {
                ciz(context.applicationContext, appWidgetManager, appWidgetIds)
            } catch (_: Exception) {
                // Widget bir sonraki yenilemede toparlanır.
            } finally {
                bekleyen.finish()
            }
        }.start()
    }

    companion object {

        /**
         * Yerleştirilmiş tüm widget'ları yeniden çizer; widget yoksa hiçbir şey okumaz.
         * Arka plan iş parçacığından çağrılmalıdır (UsageStats okur).
         */
        fun yenile(context: Context) {
            try {
                val uygulama = context.applicationContext
                val yonetici = AppWidgetManager.getInstance(uygulama)
                val idler = yonetici.getAppWidgetIds(ComponentName(uygulama, DersSuresiWidget::class.java))
                if (idler.isEmpty()) return
                ciz(uygulama, yonetici, idler)
            } catch (_: Exception) {
                // Widget yenilemesi hiçbir zaman çağıran akışı bozmaz.
            }
        }

        private fun ciz(context: Context, yonetici: AppWidgetManager, idler: IntArray) {
            val depo = AyarDeposu(context)
            val simdi = System.currentTimeMillis()
            val girisVar = depo.girisYapildiMi
            val izinVar = KullanimIzni.verildiMi(context)
            val ozet = if (girisVar && izinVar) {
                YerelSureHesaplayici.bugunOdakOzeti(context, depo, simdi)
            } else {
                null
            }
            val icerik = OzetMetni.widgetIcerigi(
                girisYapildi = girisVar,
                kullanimIzniVar = izinVar,
                ozet = ozet,
                bekleyenSayisi = CevrimdisiKuyruk.bekleyenSayisi(depo.bekleyenOturumlarJson, simdi),
                sonBasariliMs = depo.sonBasariliMs,
                simdiMs = simdi
            )

            val acIntent = PendingIntent.getActivity(
                context,
                0,
                Intent(context, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK),
                PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
            )

            for (id in idler) {
                val gorunum = RemoteViews(context.packageName, R.layout.widget_ders_suresi)
                gorunum.setTextViewText(R.id.widget_sure, icerik.sure)
                gorunum.setTextViewText(R.id.widget_detay, icerik.detay)
                gorunum.setTextViewText(R.id.widget_alt, icerik.alt)
                gorunum.setOnClickPendingIntent(R.id.widget_kok, acIntent)
                yonetici.updateAppWidget(id, gorunum)
            }
        }
    }
}
