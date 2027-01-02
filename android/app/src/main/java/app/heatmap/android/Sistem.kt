package app.heatmap.android

import android.app.AppOpsManager
import android.content.Context
import android.net.ConnectivityManager
import android.net.NetworkCapabilities
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.os.PowerManager
import android.os.Process
import android.provider.Settings
import androidx.work.Constraints
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.ExistingWorkPolicy
import androidx.work.NetworkType
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.Worker
import androidx.work.WorkerParameters
import java.time.ZoneId
import java.util.Locale
import java.util.concurrent.TimeUnit

/**
 * Android sistem izinleri (`PACKAGE_USAGE_STATS`), pil kisitlamasi durumu, cihaz turu tespiti,
 * yerel gunluk sure ozeti ve WorkManager tabanli periyodik arka plan esitlemesi.
 */
object KullanimIzni {

    /** Kullanicinin Ayarlar > Kullanim erisimi ekranindan izin verip vermedigini kontrol eder. */
    fun verildiMi(context: Context): Boolean {
        val appOps = context.getSystemService(AppOpsManager::class.java) ?: return false
        val mod = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            appOps.unsafeCheckOpNoThrow(
                AppOpsManager.OPSTR_GET_USAGE_STATS,
                Process.myUid(),
                context.packageName
            )
        } else {
            @Suppress("DEPRECATION")
            appOps.checkOpNoThrow(
                AppOpsManager.OPSTR_GET_USAGE_STATS,
                Process.myUid(),
                context.packageName
            )
        }

        return if (mod == AppOpsManager.MODE_DEFAULT) {
            context.checkCallingOrSelfPermission(android.Manifest.permission.PACKAGE_USAGE_STATS) ==
                PackageManager.PERMISSION_GRANTED
        } else {
            mod == AppOpsManager.MODE_ALLOWED
        }
    }

    /** Paket hedefli Kullanim Erisimi ayarlari Intent'i (desteklemeyen ROM'lar icin yedekli). */
    fun paketAyarIntent(context: Context): Intent {
        return Intent(
            Settings.ACTION_USAGE_ACCESS_SETTINGS,
            Uri.fromParts("package", context.packageName, null)
        )
    }

    /** Tum Android 9+ cihazlarda calisan genel Kullanim Erisimi listesi Intent'i. */
    fun genelAyarIntent(): Intent {
        return Intent(Settings.ACTION_USAGE_ACCESS_SETTINGS)
    }
}

object PilKisitlamasi {

    /** Uygulamanin pil optimizasyonundan muaf ("Kisitlanmamis") olup olmadigini kontrol eder. */
    fun muafMi(context: Context): Boolean {
        val gucYoneticisi = context.getSystemService(PowerManager::class.java) ?: return false
        return gucYoneticisi.isIgnoringBatteryOptimizations(context.packageName)
    }

    /**
     * Samsung One UI dahil tum cihazlarda dogrudan uygulamanin "Pil > Kisitlanmamis"
     * secenegine ulasmayi saglayan Uygulama Bilgileri ekrani Intent'i.
     */
    fun uygulamaDetayIntent(context: Context): Intent {
        return Intent(
            Settings.ACTION_APPLICATION_DETAILS_SETTINGS,
            Uri.fromParts("package", context.packageName, null)
        )
    }

    /** Yedek genel pil optimizasyonu listesi Intent'i. */
    fun genelPilAyarIntent(): Intent {
        return Intent(Settings.ACTION_IGNORE_BATTERY_OPTIMIZATION_SETTINGS)
    }
}

object CihazBilgisi {

    /** `Build.MANUFACTURER` ve `Build.MODEL` bilgisinden temiz, <= 60 karakter cihaz adi uretir. */
    fun varsayilanCihazAdi(): String {
        val uretici = (Build.MANUFACTURER ?: "").trim()
        val model = (Build.MODEL ?: "").trim()
        val ham = when {
            uretici.isEmpty() -> model
            model.isEmpty() -> uretici
            model.lowercase(Locale.ROOT).startsWith(uretici.lowercase(Locale.ROOT)) -> model
            else -> "${ilkHarfiBuyut(uretici)} $model"
        }
        return Payload.cihazAdiniTemizle(ham)
    }

    /** En kucuk ekran genisligi `>= 600dp` ise `"tablet"`, degilse `"telefon"` dondurur. */
    fun cihazTuru(context: Context): String {
        val enKucukGenislikDp = context.resources.configuration.smallestScreenWidthDp
        return if (enKucukGenislikDp >= 600) "tablet" else "telefon"
    }

    private fun ilkHarfiBuyut(metin: String): String {
        if (metin.isEmpty()) return metin
        val ilk = metin.substring(0, 1).uppercase(Locale.ROOT)
        return ilk + metin.substring(1)
    }
}

object YerelSureHesaplayici {

    /**
     * Aktif mantiksal gun (`depo.gunBaslangici`, varsayilan `04:00`) icinde secili ders
     * uygulamalarinda gecen toplam sure, derin calisma bloklari ve paket dokumunu hesaplar.
     */
    fun bugunOdakOzeti(context: Context, depo: AyarDeposu, simdiMs: Long): GunlukOdakOzeti {
        val saatDilimi = ZoneId.systemDefault()
        val gunBaslangici = depo.gunBaslangici
        if (!KullanimIzni.verildiMi(context)) {
            return GunlukOzetHesabi.hesapla(
                oturumlar = emptyList(),
                simdiMs = simdiMs,
                saatDilimi = saatDilimi,
                gunBaslangici = gunBaslangici
            )
        }

        val pencere = GunlukOzetHesabi.mantiksalGunPenceresi(
            simdiMs = simdiMs,
            saatDilimi = saatDilimi,
            gunBaslangici = gunBaslangici
        )

        // Mantiksal gun sinirindan once baslayip bugune sarkan oturumu yakalamak icin 6 saat oncesinden oku.
        val okumaBaslangicMs =
            (pencere.gunBaslangicMs - OturumToplayici.EN_UZUN_OTURUM_MS).coerceAtLeast(0L)
        val kaynak = UsageOlayKaynagi(context) { depo.dersPaketleri }
        val olaylar = kaynak.olaylariOku(okumaBaslangicMs, pencere.bitisMs)
        val oturumlar = OturumToplayici.topla(olaylar, depo.dersPaketleri, pencere.bitisMs)

        return GunlukOzetHesabi.hesapla(
            oturumlar = oturumlar,
            simdiMs = pencere.bitisMs,
            saatDilimi = saatDilimi,
            gunBaslangici = gunBaslangici
        )
    }

    /**
     * Aktif mantiksal gun icinde secili ders uygulamalarinda gecen toplam sureyi milisaniye
     * cinsinden hesaplar.
     */
    fun bugunDersSuresiMs(context: Context, depo: AyarDeposu, simdiMs: Long): Long {
        return bugunOdakOzeti(context, depo, simdiMs).toplamMs
    }

    /** Milisaniye cinsinden sureyi okunakli Turkce metne (`1 sa 35 dk`, `24 dk`, `0 dk`) cevirir. */
    fun sureBicimle(sureMs: Long): String = OzetMetni.sure(sureMs)
}

/**
 * Arka plan WorkManager iscisi ile on plandaki "Simdi esitle" / "Bulut verisini sil"
 * islemlerinin ayni anda `refresh_token` yenileme yarisina girmesini engeller.
 */
object EsitlemeKilidi {
    val kilit = Any()
}

/**
 * WorkManager arka plan esitleme iscisi.
 * 15 dakikada bir veya kullanici tetiklediginde calisir; gonderim yalnizca ag varken yapilir.
 */
class EsitlemeIscisi(
    appContext: Context,
    workerParams: WorkerParameters
) : Worker(appContext, workerParams) {

    override fun doWork(): Result = synchronized(EsitlemeKilidi.kilit) {
        val depo = AyarDeposu(applicationContext)
        if (!depo.girisYapildiMi) {
            return@synchronized Result.success()
        }

        val olayKaynagi = UsageOlayKaynagi(applicationContext) { depo.dersPaketleri }
        val istemci = SupabaseIstemci(
            urlSaglayici = { depo.etkinSupabaseUrl },
            anonKeySaglayici = { depo.etkinSupabaseAnonKey }
        )
        val esitleyici = Esitleyici(
            olayKaynagi = olayKaynagi,
            bulutGonderici = istemci,
            depo = depo,
            saat = Saat { System.currentTimeMillis() }
        )

        // Ag yoksa da calisir: olaylar kuyruga alinir, uzun cevrimdisi donem kaybolmaz.
        val sonuc = if (agVarMi()) esitleyici.esitle() else esitleyici.kuyrugaTopla()
        // Ana ekran widget'i en son yerel olcumu gostersin (kendi hatasini yakalar).
        DersSuresiWidget.yenile(applicationContext)

        when (sonuc) {
            is EsitlemeSonucu.Basarili -> Result.success()
            is EsitlemeSonucu.Atlandi -> Result.success()
            is EsitlemeSonucu.Hata -> {
                if (sonuc.geciciMi && runAttemptCount < 3) {
                    Result.retry()
                } else {
                    Result.failure()
                }
            }
        }
    }

    private fun agVarMi(): Boolean {
        val yonetici = applicationContext.getSystemService(ConnectivityManager::class.java) ?: return true
        val ag = yonetici.activeNetwork ?: return false
        return yonetici.getNetworkCapabilities(ag)
            ?.hasCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET) == true
    }
}

object EsitlemePlanlayici {

    private const val PERIYODIK_IS_ADI = "heatmap_mobil_periyodik_esitleme"
    private const val ANLIK_IS_ADI = "heatmap_mobil_anlik_esitleme"

    /**
     * 15 dakikada bir arka plan esitlemesini planlar. Ag kosulu yoktur (bkz. [EsitlemeIscisi]);
     * `UPDATE`, eski surumun ag kosullu planini da degistirir.
     */
    fun periyodikPlanla(context: Context) {
        val istek = PeriodicWorkRequestBuilder<EsitlemeIscisi>(15, TimeUnit.MINUTES)
            .build()

        WorkManager.getInstance(context.applicationContext).enqueueUniquePeriodicWork(
            PERIYODIK_IS_ADI,
            ExistingPeriodicWorkPolicy.UPDATE,
            istek
        )
    }

    /** Tek seferlik anlik arka plan esitlemesi kuyruga ekler. */
    fun simdiTetikle(context: Context) {
        val kisitlar = Constraints.Builder()
            .setRequiredNetworkType(NetworkType.CONNECTED)
            .build()

        val istek = OneTimeWorkRequestBuilder<EsitlemeIscisi>()
            .setConstraints(kisitlar)
            .build()

        WorkManager.getInstance(context.applicationContext).enqueueUniqueWork(
            ANLIK_IS_ADI,
            ExistingWorkPolicy.REPLACE,
            istek
        )
    }

    /** Cikis yapildiginda planli arka plan islerini durdurur. */
    fun iptalEt(context: Context) {
        val yonetici = WorkManager.getInstance(context.applicationContext)
        yonetici.cancelUniqueWork(PERIYODIK_IS_ADI)
        yonetici.cancelUniqueWork(ANLIK_IS_ADI)
    }
}
