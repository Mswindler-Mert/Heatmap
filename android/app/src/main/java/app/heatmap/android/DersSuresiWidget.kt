package app.heatmap.android

import android.app.PendingIntent
import android.appwidget.AppWidgetManager
import android.appwidget.AppWidgetProvider
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.os.Bundle
import android.view.View
import android.widget.RemoteViews

/**
 * Ana ekran "Bugünkü ders süresi" widget'ı. Yalnızca cihazda hesaplanan mantıksal gün (varsayılan `04:00`)
 * toplamını ve günlük hedefin durumunu (hedef tutunca dolunay) gösterir; buluta hiçbir şey göndermez.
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

    /** Widget buyutulup kucultulunce sigan satirlar yeniden secilir. */
    override fun onAppWidgetOptionsChanged(
        context: Context,
        appWidgetManager: AppWidgetManager,
        appWidgetId: Int,
        newOptions: Bundle
    ) = onUpdate(context, appWidgetManager, intArrayOf(appWidgetId))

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
                simdiMs = simdi,
                hedefDk = depo.gunlukHedefDk
            )
            val yuzde = OzetMetni.hedefYuzdesi(ozet?.toplamSaniye ?: 0L, depo.gunlukHedefDk)

            val acIntent = PendingIntent.getActivity(
                context,
                0,
                Intent(context, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK),
                PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
            )

            fun gorunumOlustur(boyDp: Int): RemoteViews {
                val gorunum = RemoteViews(context.packageName, R.layout.widget_ders_suresi)
                gorunum.setTextViewText(R.id.widget_sure, icerik.sure)
                gorunum.setTextViewText(R.id.widget_detay, icerik.detay)
                gorunum.setTextViewText(R.id.widget_alt, icerik.alt)
                val satirlar = OzetMetni.widgetSatirlari(boyDp)
                gorunum.setViewVisibility(
                    R.id.widget_alt,
                    if (icerik.alt.isNotEmpty() && satirlar.altSatir) View.VISIBLE else View.GONE
                )
                gorunum.setProgressBar(R.id.widget_cubuk, 100, yuzde, false)
                gorunum.setViewVisibility(
                    R.id.widget_cubuk,
                    if (ozet != null && depo.gunlukHedefDk > 0 && satirlar.cubuk) View.VISIBLE else View.GONE
                )
                gorunum.setImageViewResource(
                    R.id.widget_ay,
                    if (yuzde >= 100) R.drawable.ay_dolunay else R.drawable.ay_yarim
                )
                gorunum.setOnClickPendingIntent(R.id.widget_kok, acIntent)
                return gorunum
            }

            for (id in idler) {
                // Dikey ekranda gecerli yukseklik MAX_HEIGHT, yatayda MIN_HEIGHT'tir; bildirilmezse 0 gelir.
                val secenekler = yonetici.getAppWidgetOptions(id)
                val enAz = secenekler.getInt(AppWidgetManager.OPTION_APPWIDGET_MIN_HEIGHT)
                val enCok = secenekler.getInt(AppWidgetManager.OPTION_APPWIDGET_MAX_HEIGHT)
                val yatay = gorunumOlustur(if (enAz > 0) enAz else enCok)
                val dikey = gorunumOlustur(if (enCok > 0) enCok else enAz)
                yonetici.updateAppWidget(id, RemoteViews(yatay, dikey))
            }
        }
    }
}
