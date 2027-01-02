package app.heatmap.android

import android.app.Activity
import android.app.AlertDialog
import android.content.ActivityNotFoundException
import android.content.Intent
import android.content.pm.PackageManager
import android.content.res.Configuration
import android.graphics.Typeface
import android.os.Build
import android.os.Bundle
import android.provider.Settings
import android.text.Editable
import android.text.TextUtils
import android.text.TextWatcher
import android.util.TypedValue
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.widget.Button
import android.widget.CheckBox
import android.widget.EditText
import android.widget.FrameLayout
import android.widget.ImageButton
import android.widget.LinearLayout
import android.widget.ProgressBar
import android.widget.TextView
import android.widget.Toast
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.util.Locale
import java.util.concurrent.ExecutorService
import java.util.concurrent.Executors
import kotlin.math.min

/**
 * Heatmap Mobil arayuzu. Tek ekranda gorunen gorunumler:
 * 1) Giris: e-posta ve sifre (sunucu ayarlari kapali durur)
 * 2) Ana ekran: bugunku sure, sehir, uygulamalar, son esitleme; sorun varsa tek satir uyari
 * 3) Ayarlar: ders uygulamalari, hedef, gun baslangici, izinler, hesap ve gizlilik
 * 4) Ders uygulamalari secici (YouTube kilitli, tarayici secilirse acik uyari)
 * 5) Ne gonderiliyor?  6) Bugun olculenler ve bekleyenler  7) Esitleme gunlugu (yalnizca cihazda)
 */
class MainActivity : Activity() {

    private enum class Ekran {
        GIRIS,
        ANA,
        AYARLAR,
        DERS_UYGULAMALARI,
        GIZLILIK,
        FILTRE,
        GUNLUK
    }

    private data class KuruluUygulama(
        val ad: String,
        val paket: String,
        val yasakli: Boolean,
        val tarayici: Boolean
    )

    private lateinit var depo: AyarDeposu
    private val arkaPlanHavuzu: ExecutorService = Executors.newSingleThreadExecutor()

    private var aktifEkran: Ekran = Ekran.GIRIS
    private var gizliliktenDonulecekEkran: Ekran = Ekran.AYARLAR
    private var derstenDonulecekEkran: Ekran = Ekran.AYARLAR
    private var islemSuruyor: Boolean = false

    private var tumKuruluUygulamalar: List<KuruluUygulama> = emptyList()
    private val seciliPaketler: MutableSet<String> = LinkedHashSet()

    // Kok gorunumler
    private lateinit var gorunumGiris: View
    private lateinit var gorunumAna: View
    private lateinit var gorunumAyarlar: View
    private lateinit var gorunumDersUygulamalari: View
    private lateinit var gorunumGizlilik: View
    private lateinit var gorunumFiltre: View
    private lateinit var gorunumGunluk: View

    // 1) Giris bilesenleri
    private lateinit var girdiEposta: EditText
    private lateinit var girdiSifre: EditText
    private lateinit var dugmeGelismisAc: Button
    private lateinit var kutuGelismis: View
    private lateinit var metinGelismisIpucu: TextView
    private lateinit var girdiSupabaseUrl: EditText
    private lateinit var girdiSupabaseKey: EditText
    private lateinit var metinGirisHata: TextView
    private lateinit var dugmeGirisYap: Button
    private lateinit var dugmeGirisGizlilik: Button

    // 2) Ana ekran bilesenleri
    private lateinit var metinHesapOzeti: TextView
    private lateinit var metinBugunSure: TextView
    private lateinit var metinSonEsitleme: TextView
    private lateinit var metinGun: TextView
    private lateinit var metinHedef: TextView
    private lateinit var cubukHedef: ProgressBar
    private lateinit var sehirAna: SehirGorunumu
    private lateinit var kutuUyari: View
    private lateinit var metinUyari: TextView
    private lateinit var dugmeUyari: Button
    private lateinit var listeBugunUygulamalar: LinearLayout
    private lateinit var dugmeAyarlar: ImageButton

    // 3) Ayarlar bilesenleri
    private lateinit var dugmeAyarlarGeri: Button
    private lateinit var metinHedefDurum: TextView
    private lateinit var dugmeHedefDegistir: Button
    private lateinit var metinOdakDetay: TextView
    private lateinit var metinGunBaslangiciDurum: TextView
    private lateinit var dugmeGunBaslangiciDegistir: Button
    private lateinit var dugmeSimdiEsitle: Button
    private lateinit var metinKullanimIzniDurum: TextView
    private lateinit var dugmeKullanimIzniAc: Button
    private lateinit var metinPilDurum: TextView
    private lateinit var dugmePilAyarlariAc: Button
    private lateinit var metinSeciliUygulamalar: TextView
    private lateinit var dugmeUygulamalariDuzenle: Button
    private lateinit var dugmeNeGonderiliyor: Button
    private lateinit var dugmeYerelFiltre: Button
    private lateinit var dugmeEsitlemeGunlugu: Button
    private lateinit var dugmeBulutVerisiniSil: Button
    private lateinit var dugmeCikisYap: Button

    // 4) Ders uygulamalari bilesenleri
    private lateinit var dugmeDersGeri: Button
    private lateinit var metinDersSayac: TextView
    private lateinit var girdiUygulamaAra: EditText
    private lateinit var metinTarayiciUyarisi: TextView
    private lateinit var listeKuruluUygulamalar: LinearLayout

    // 5) Gizlilik bilesenleri
    private lateinit var dugmeGizlilikGeri: Button

    // 6) Yerel filtre bilesenleri
    private lateinit var dugmeFiltreGeri: Button
    private lateinit var listeFiltreSatirlari: LinearLayout
    private lateinit var metinFiltreBos: TextView
    private lateinit var metinFiltreKuyruk: TextView
    private lateinit var dugmeKuyruguTemizle: Button
    private lateinit var dugmeFiltreUygulamalariDuzenle: Button

    // 7) Esitleme gunlugu bilesenleri
    private lateinit var dugmeGunlukGeri: Button
    private lateinit var listeGunlukSatirlari: LinearLayout
    private lateinit var metinGunlukBos: TextView
    private lateinit var dugmeGunlukTemizle: Button

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_main)

        depo = AyarDeposu(this)
        bilesenleriBagla()
        olaylariBagla()
        tabletGenisliginiSinirla()

        if (depo.girisYapildiMi) {
            EsitlemePlanlayici.periyodikPlanla(this)
            ekraniGoster(Ekran.ANA)
        } else {
            girisAlanlariniHazirla()
            ekraniGoster(Ekran.GIRIS)
        }
    }

    override fun onResume() {
        super.onResume()
        // Izin ya da pil ayarindan donunce durum hemen tazelensin.
        if ((aktifEkran == Ekran.ANA || aktifEkran == Ekran.AYARLAR) && depo.girisYapildiMi) {
            anaEkraniYenile()
        } else if (aktifEkran == Ekran.FILTRE) {
            filtreEkraniniDoldur()
        }
    }

    /**
     * Manifest dondurme ve pencere boyutu degisimini buraya yonlendirir: ekran yeniden kurulmaz,
     * acik sayfa ve suren giris islemi korunur. Yalnizca tablet sutun genisligi yeniden hesaplanir.
     */
    override fun onConfigurationChanged(newConfig: Configuration) {
        super.onConfigurationChanged(newConfig)
        tabletGenisliginiSinirla()
    }

    @Suppress("DEPRECATION")
    override fun onBackPressed() {
        when (aktifEkran) {
            Ekran.DERS_UYGULAMALARI -> {
                depo.dersPaketleri = seciliPaketler
                ekraniGoster(derstenDonulecekEkran)
            }
            Ekran.GIZLILIK -> {
                ekraniGoster(gizliliktenDonulecekEkran)
            }
            Ekran.FILTRE,
            Ekran.GUNLUK -> {
                ekraniGoster(Ekran.AYARLAR)
            }
            Ekran.AYARLAR -> {
                ekraniGoster(Ekran.ANA)
            }
            Ekran.GIRIS,
            Ekran.ANA -> super.onBackPressed()
        }
    }

    override fun onDestroy() {
        arkaPlanHavuzu.shutdown()
        super.onDestroy()
    }

    private fun bilesenleriBagla() {
        gorunumGiris = findViewById(R.id.gorunum_giris)
        gorunumAna = findViewById(R.id.gorunum_ana)
        gorunumAyarlar = findViewById(R.id.gorunum_ayarlar)
        gorunumDersUygulamalari = findViewById(R.id.gorunum_ders_uygulamalari)
        gorunumGizlilik = findViewById(R.id.gorunum_gizlilik)
        gorunumFiltre = findViewById(R.id.gorunum_filtre)
        gorunumGunluk = findViewById(R.id.gorunum_gunluk)

        girdiEposta = findViewById(R.id.girdi_eposta)
        girdiSifre = findViewById(R.id.girdi_sifre)
        dugmeGelismisAc = findViewById(R.id.dugme_gelismis_ac)
        kutuGelismis = findViewById(R.id.kutu_gelismis)
        metinGelismisIpucu = findViewById(R.id.metin_gelismis_ipucu)
        girdiSupabaseUrl = findViewById(R.id.girdi_supabase_url)
        girdiSupabaseKey = findViewById(R.id.girdi_supabase_key)
        metinGirisHata = findViewById(R.id.metin_giris_hata)
        dugmeGirisYap = findViewById(R.id.dugme_giris_yap)
        dugmeGirisGizlilik = findViewById(R.id.dugme_giris_gizlilik)

        metinHesapOzeti = findViewById(R.id.metin_hesap_ozeti)
        metinBugunSure = findViewById(R.id.metin_bugun_sure)
        metinSonEsitleme = findViewById(R.id.metin_son_esitleme)
        metinGun = findViewById(R.id.metin_gun)
        metinHedef = findViewById(R.id.metin_hedef)
        cubukHedef = findViewById(R.id.cubuk_hedef)
        sehirAna = findViewById(R.id.sehir_ana)
        kutuUyari = findViewById(R.id.kutu_uyari)
        metinUyari = findViewById(R.id.metin_uyari)
        dugmeUyari = findViewById(R.id.dugme_uyari)
        listeBugunUygulamalar = findViewById(R.id.liste_bugun_uygulamalar)
        dugmeAyarlar = findViewById(R.id.dugme_ayarlar)
        dugmeAyarlarGeri = findViewById(R.id.dugme_ayarlar_geri)
        metinHedefDurum = findViewById(R.id.metin_hedef_durum)
        dugmeHedefDegistir = findViewById(R.id.dugme_hedef_degistir)
        metinOdakDetay = findViewById(R.id.metin_odak_detay)
        metinGunBaslangiciDurum = findViewById(R.id.metin_gun_baslangici_durum)
        dugmeGunBaslangiciDegistir = findViewById(R.id.dugme_gun_baslangici_degistir)
        dugmeSimdiEsitle = findViewById(R.id.dugme_simdi_esitle)
        metinKullanimIzniDurum = findViewById(R.id.metin_kullanim_izni_durum)
        dugmeKullanimIzniAc = findViewById(R.id.dugme_kullanim_izni_ac)
        metinPilDurum = findViewById(R.id.metin_pil_durum)
        dugmePilAyarlariAc = findViewById(R.id.dugme_pil_ayarlari_ac)
        metinSeciliUygulamalar = findViewById(R.id.metin_secili_uygulamalar)
        dugmeUygulamalariDuzenle = findViewById(R.id.dugme_uygulamalari_duzenle)
        dugmeNeGonderiliyor = findViewById(R.id.dugme_ne_gonderiliyor)
        dugmeYerelFiltre = findViewById(R.id.dugme_yerel_filtre)
        dugmeEsitlemeGunlugu = findViewById(R.id.dugme_esitleme_gunlugu)
        dugmeBulutVerisiniSil = findViewById(R.id.dugme_bulut_verisini_sil)
        dugmeCikisYap = findViewById(R.id.dugme_cikis_yap)

        dugmeDersGeri = findViewById(R.id.dugme_ders_geri)
        metinDersSayac = findViewById(R.id.metin_ders_sayac)
        girdiUygulamaAra = findViewById(R.id.girdi_uygulama_ara)
        metinTarayiciUyarisi = findViewById(R.id.metin_tarayici_uyarisi)
        listeKuruluUygulamalar = findViewById(R.id.liste_kurulu_uygulamalar)

        dugmeGizlilikGeri = findViewById(R.id.dugme_gizlilik_geri)

        dugmeFiltreGeri = findViewById(R.id.dugme_filtre_geri)
        listeFiltreSatirlari = findViewById(R.id.liste_filtre_satirlari)
        metinFiltreBos = findViewById(R.id.metin_filtre_bos)
        metinFiltreKuyruk = findViewById(R.id.metin_filtre_kuyruk)
        dugmeKuyruguTemizle = findViewById(R.id.dugme_kuyrugu_temizle)
        dugmeFiltreUygulamalariDuzenle = findViewById(R.id.dugme_filtre_uygulamalari_duzenle)

        dugmeGunlukGeri = findViewById(R.id.dugme_gunluk_geri)
        listeGunlukSatirlari = findViewById(R.id.liste_gunluk_satirlari)
        metinGunlukBos = findViewById(R.id.metin_gunluk_bos)
        dugmeGunlukTemizle = findViewById(R.id.dugme_gunluk_temizle)
    }

    /**
     * Tablet (`sw600dp`) ekranlarda icerigi `kart_azami_genislik` ile sinirlayip yatayda ortalar;
     * telefonda (`0dp`) hicbir sey degismez.
     */
    private fun tabletGenisliginiSinirla() {
        val azami = resources.getDimensionPixelSize(R.dimen.kart_azami_genislik)
        val genislik = if (azami > 0) {
            min(azami, resources.displayMetrics.widthPixels)
        } else {
            ViewGroup.LayoutParams.MATCH_PARENT
        }
        val kimlikler = intArrayOf(
            R.id.icerik_giris,
            R.id.icerik_ayarlar,
            R.id.icerik_gizlilik,
            R.id.icerik_filtre,
            R.id.icerik_gunluk
        )
        for (kimlik in kimlikler) {
            val icerik = findViewById<View>(kimlik)
            val parametre = icerik.layoutParams
            parametre.width = genislik
            when (parametre) {
                is FrameLayout.LayoutParams -> parametre.gravity = Gravity.CENTER_HORIZONTAL
                is LinearLayout.LayoutParams -> parametre.gravity = Gravity.CENTER_HORIZONTAL
            }
            icerik.layoutParams = parametre
        }
        // Ana ekranda sehir kenardan kenara kalir; yalnizca yazilar ortadaki sutuna toplanir.
        val kenar = resources.getDimensionPixelSize(R.dimen.ekran_yatay_bosluk)
        val yan = if (azami > 0) kenar + (resources.displayMetrics.widthPixels - genislik) / 2 else kenar
        for (kimlik in intArrayOf(R.id.kutu_ana_ust, R.id.kutu_ana_alt)) {
            val kutu = findViewById<View>(kimlik)
            kutu.setPadding(yan, kutu.paddingTop, yan, kutu.paddingBottom)
        }
    }

    private fun olaylariBagla() {
        dugmeGelismisAc.setOnClickListener {
            kutuGelismis.visibility = if (kutuGelismis.visibility == View.VISIBLE) {
                View.GONE
            } else {
                View.VISIBLE
            }
        }

        dugmeGirisYap.setOnClickListener {
            girisIsleminiBaslat()
        }

        dugmeGirisGizlilik.setOnClickListener {
            gizliliktenDonulecekEkran = Ekran.GIRIS
            ekraniGoster(Ekran.GIZLILIK)
        }

        dugmeKullanimIzniAc.setOnClickListener { kullanimIzniEkraniniAc() }

        dugmePilAyarlariAc.setOnClickListener { pilAyariniAc() }

        dugmeAyarlar.setOnClickListener { ekraniGoster(Ekran.AYARLAR) }
        dugmeAyarlarGeri.setOnClickListener { ekraniGoster(Ekran.ANA) }
        dugmeHedefDegistir.setOnClickListener { hedefSecenekleriniGoster() }

        dugmeSimdiEsitle.setOnClickListener {
            simdiEsitleIsleminiBaslat()
        }

        dugmeUygulamalariDuzenle.setOnClickListener {
            dersUygulamalariEkraniniAc(Ekran.AYARLAR)
        }

        dugmeNeGonderiliyor.setOnClickListener {
            gizliliktenDonulecekEkran = Ekran.AYARLAR
            ekraniGoster(Ekran.GIZLILIK)
        }

        dugmeYerelFiltre.setOnClickListener {
            ekraniGoster(Ekran.FILTRE)
        }

        dugmeEsitlemeGunlugu.setOnClickListener {
            ekraniGoster(Ekran.GUNLUK)
        }

        dugmeGunBaslangiciDegistir.setOnClickListener {
            gunBaslangiciSecenekleriniGoster()
        }

        dugmeBulutVerisiniSil.setOnClickListener {
            bulutVerisiSilmeOnayiGoster()
        }

        dugmeCikisYap.setOnClickListener {
            cikisYapOnayiGoster()
        }

        dugmeDersGeri.setOnClickListener {
            depo.dersPaketleri = seciliPaketler
            ekraniGoster(derstenDonulecekEkran)
        }

        girdiUygulamaAra.addTextChangedListener(object : TextWatcher {
            override fun beforeTextChanged(s: CharSequence?, start: Int, count: Int, after: Int) = Unit
            override fun onTextChanged(s: CharSequence?, start: Int, before: Int, count: Int) = Unit
            override fun afterTextChanged(s: Editable?) {
                uygulamaListesiniCiz(s?.toString().orEmpty())
            }
        })

        dugmeGizlilikGeri.setOnClickListener {
            ekraniGoster(gizliliktenDonulecekEkran)
        }

        dugmeFiltreGeri.setOnClickListener { ekraniGoster(Ekran.AYARLAR) }
        dugmeGunlukGeri.setOnClickListener { ekraniGoster(Ekran.AYARLAR) }

        dugmeFiltreUygulamalariDuzenle.setOnClickListener {
            dersUygulamalariEkraniniAc(Ekran.FILTRE)
        }

        dugmeKuyruguTemizle.setOnClickListener {
            kuyrukTemizlemeOnayiGoster()
        }

        dugmeGunlukTemizle.setOnClickListener {
            depo.esitlemeGunluguJson = ""
            gunlukEkraniniDoldur()
        }
    }

    private fun ekraniGoster(hedef: Ekran) {
        aktifEkran = hedef
        gorunumGiris.visibility = if (hedef == Ekran.GIRIS) View.VISIBLE else View.GONE
        gorunumAna.visibility = if (hedef == Ekran.ANA) View.VISIBLE else View.GONE
        gorunumAyarlar.visibility = if (hedef == Ekran.AYARLAR) View.VISIBLE else View.GONE
        gorunumDersUygulamalari.visibility =
            if (hedef == Ekran.DERS_UYGULAMALARI) View.VISIBLE else View.GONE
        gorunumGizlilik.visibility = if (hedef == Ekran.GIZLILIK) View.VISIBLE else View.GONE
        gorunumFiltre.visibility = if (hedef == Ekran.FILTRE) View.VISIBLE else View.GONE
        gorunumGunluk.visibility = if (hedef == Ekran.GUNLUK) View.VISIBLE else View.GONE

        when (hedef) {
            Ekran.ANA,
            Ekran.AYARLAR -> anaEkraniYenile()
            Ekran.FILTRE -> filtreEkraniniDoldur()
            Ekran.GUNLUK -> gunlukEkraniniDoldur()
            else -> Unit
        }
    }

    private fun girisAlanlariniHazirla() {
        girdiEposta.setText(depo.eposta)
        girdiSifre.setText("")
        girdiSifre.typeface = Typeface.DEFAULT   // Android sifre kutusuna daktilo yazisi koyuyor
        girdiSupabaseUrl.setText(depo.ozelSupabaseUrl)
        girdiSupabaseKey.setText(depo.ozelSupabaseAnonKey)
        metinGirisHata.visibility = View.GONE

        val gomuluHazir = BuildConfig.SUPABASE_URL.isNotBlank() &&
            BuildConfig.SUPABASE_ANON_KEY.isNotBlank()
        if (gomuluHazir) {
            metinGelismisIpucu.text =
                "Boş bırakabilirsin. Yalnızca kendi Supabase sunucunu kullanıyorsan doldur."
            kutuGelismis.visibility =
                if (depo.ozelSupabaseUrl.isNotBlank()) View.VISIBLE else View.GONE
        } else {
            metinGelismisIpucu.text =
                "Bilgisayardaki config.toml dosyasındaki supabase_url ve supabase_anon_key değerlerini gir."
            kutuGelismis.visibility = View.VISIBLE
        }
    }

    private fun girisIsleminiBaslat() {
        if (islemSuruyor) return

        val eposta = girdiEposta.text?.toString()?.trim().orEmpty()
        val sifre = girdiSifre.text?.toString().orEmpty()
        val girilenUrl = girdiSupabaseUrl.text?.toString()?.trim().orEmpty()
        val girilenKey = girdiSupabaseKey.text?.toString()?.trim().orEmpty()

        depo.ozelSupabaseUrl = girilenUrl
        depo.ozelSupabaseAnonKey = girilenKey

        if (eposta.isEmpty() || sifre.isEmpty()) {
            girisHatasiGoster("Lütfen e-posta ve şifreni gir.")
            return
        }
        if (!depo.baglantiHazirMi) {
            kutuGelismis.visibility = View.VISIBLE
            girisHatasiGoster("Önce aşağıdaki sunucu adresini ve anahtarını gir.")
            return
        }

        islemSuruyor = true
        dugmeGirisYap.isEnabled = false
        dugmeGirisYap.text = "Giriş yapılıyor..."
        metinGirisHata.visibility = View.GONE

        val istemci = SupabaseIstemci(
            urlSaglayici = { depo.etkinSupabaseUrl },
            anonKeySaglayici = { depo.etkinSupabaseAnonKey }
        )

        arkaPlanHavuzu.execute {
            try {
                val oturum = istemci.girisYap(eposta = eposta, sifre = sifre)
                if (oturum.userId.isEmpty()) {
                    throw BulutIstemciHatasi("Sunucu kullanıcı kimliği döndürmedi.")
                }
                depo.oturumKaydet(oturum, System.currentTimeMillis())
                EsitlemePlanlayici.periyodikPlanla(applicationContext)

                runOnUiThread {
                    if (isFinishing || isDestroyed) return@runOnUiThread
                    islemSuruyor = false
                    dugmeGirisYap.isEnabled = true
                    dugmeGirisYap.setText(R.string.giris_yap_dugme)
                    // Sifre bellekte/girdide tutulmaz:
                    girdiSifre.setText("")
                    ekraniGoster(Ekran.ANA)
                }
            } catch (hata: BulutIstemciHatasi) {
                runOnUiThread {
                    if (isFinishing || isDestroyed) return@runOnUiThread
                    islemSuruyor = false
                    dugmeGirisYap.isEnabled = true
                    dugmeGirisYap.setText(R.string.giris_yap_dugme)
                    girisHatasiGoster(Esitleyici.hataMesajiniTemizle(hata.kullaniciMesaji))
                }
            } catch (_: Exception) {
                runOnUiThread {
                    if (isFinishing || isDestroyed) return@runOnUiThread
                    islemSuruyor = false
                    dugmeGirisYap.isEnabled = true
                    dugmeGirisYap.setText(R.string.giris_yap_dugme)
                    girisHatasiGoster("Giriş sırasında beklenmeyen bağlantı hatası oluştu.")
                }
            }
        }
    }

    private fun girisHatasiGoster(mesaj: String) {
        metinGirisHata.text = mesaj
        metinGirisHata.visibility = View.VISIBLE
    }

    private fun anaEkraniYenile() {
        val epostaGosterim = depo.eposta.ifEmpty { "Bulut hesabı bağlı" }
        metinHesapOzeti.text = "$epostaGosterim · ${depo.cihazAdi} (${depo.cihazTuru})"

        val kullanimAcik = KullanimIzni.verildiMi(this)
        if (kullanimAcik) {
            metinKullanimIzniDurum.text = "Verildi, süre ölçülüyor"
            metinKullanimIzniDurum.setTextColor(getColor(R.color.metin_ikincil))
        } else {
            metinKullanimIzniDurum.text = "Verilmedi, süre ölçülemiyor"
            metinKullanimIzniDurum.setTextColor(getColor(R.color.uyari_turuncu))
        }

        val pilMuaf = PilKisitlamasi.muafMi(this)
        if (pilMuaf) {
            metinPilDurum.text = "Kısıtlanmamış, sorun yok"
            metinPilDurum.setTextColor(getColor(R.color.metin_ikincil))
        } else {
            metinPilDurum.text = "Kısıtlı. Eşitleme gecikirse Pil > Kısıtlanmamış seç."
            metinPilDurum.setTextColor(getColor(R.color.uyari_turuncu))
        }

        val paketler = depo.dersPaketleri
        metinSeciliUygulamalar.text = seciliUygulamaOzetiOlustur(paketler)

        metinGunBaslangiciDurum.text = "Gün saat ${depo.gunBaslangici} olunca başlar. Bilgisayardakiyle aynı olsun."
        val hedefDk = depo.gunlukHedefDk
        metinHedefDurum.text = if (hedefDk > 0) OzetMetni.sure(hedefDk * 60_000L) else "Kapalı"

        val simdi = System.currentTimeMillis()
        val bekleyen = CevrimdisiKuyruk.bekleyenSayisi(depo.bekleyenOturumlarJson, simdi)
        metinSonEsitleme.text = OzetMetni.esitlemeSatiri(depo.sonBasariliMs, bekleyen, simdi)
        uyariyiGoster(
            OzetMetni.uyariSec(
                kullanimIzniVar = kullanimAcik,
                uygulamaSecili = paketler.isNotEmpty(),
                sonHata = depo.sonHata,
                pilMuaf = pilMuaf,
                sonBasariliMs = depo.sonBasariliMs,
                simdiMs = simdi
            )
        )

        arkaPlanHavuzu.execute {
            val ozet = YerelSureHesaplayici.bugunOdakOzeti(
                context = applicationContext,
                depo = depo,
                simdiMs = System.currentTimeMillis()
            )
            val satirlar = ozet.paketSureleriSaniye.entries
                .sortedByDescending { it.value }
                .take(SehirHesabi.EN_COK_BINA)
                .map { Pair(uygulamaAdiniBul(packageManager, it.key), it.value) }
            // Ana ekran widget'i de ayni yerel olcumle tazelensin.
            DersSuresiWidget.yenile(applicationContext)
            runOnUiThread {
                if (isFinishing || isDestroyed) return@runOnUiThread
                metinGun.text = ozet.gunTarihi.format(GUN_BICIMI)
                metinBugunSure.text = OzetMetni.sure(ozet.toplamMs)
                metinOdakDetay.text = OzetMetni.odakDetay(ozet)
                metinHedef.text = OzetMetni.hedefMetni(ozet.toplamSaniye, hedefDk).orEmpty()
                metinHedef.visibility = if (hedefDk > 0) View.VISIBLE else View.GONE
                cubukHedef.visibility = metinHedef.visibility
                cubukHedef.progress = OzetMetni.hedefYuzdesi(ozet.toplamSaniye, hedefDk)
                sehirAna.goster(satirlar.map { it.second }, SehirHesabi.ayOrani(ozet.toplamSaniye, hedefDk))
                bugunUygulamalariniCiz(satirlar, kullanimAcik)
            }
        }
    }

    /** Ana ekrandaki tek uyari: kisa cumle ve cozen dugme. Sorun yoksa kutu hic gorunmez. */
    private fun uyariyiGoster(uyari: UyariTuru?) {
        kutuUyari.visibility = if (uyari == null) View.GONE else View.VISIBLE
        when (uyari) {
            null -> Unit
            UyariTuru.IZIN_YOK -> uyariyiDoldur("Süre ölçmek için izin gerekiyor.", "İzin ver") {
                kullanimIzniEkraniniAc()
            }
            UyariTuru.UYGULAMA_YOK -> uyariyiDoldur("Hangi uygulamalarda çalışıyorsun?", "Seç") {
                dersUygulamalariEkraniniAc(Ekran.ANA)
            }
            UyariTuru.ESITLEME_HATASI -> uyariyiDoldur(depo.sonHata, "Yeniden dene") {
                simdiEsitleIsleminiBaslat()
            }
            UyariTuru.PIL_KISITLI -> uyariyiDoldur("Pil ayarı eşitlemeyi geciktiriyor.", "Düzelt") {
                pilAyariniAc()
            }
        }
    }

    private fun uyariyiDoldur(mesaj: String, dugmeYazisi: String, tiklaninca: () -> Unit) {
        metinUyari.text = mesaj
        dugmeUyari.text = dugmeYazisi
        dugmeUyari.setOnClickListener { tiklaninca() }
    }

    private fun kullanimIzniEkraniniAc() {
        guvenliAyarAc(
            birincil = KullanimIzni.paketAyarIntent(this),
            ikincil = KullanimIzni.genelAyarIntent()
        )
    }

    private fun pilAyariniAc() {
        guvenliAyarAc(
            birincil = PilKisitlamasi.uygulamaDetayIntent(this),
            ikincil = PilKisitlamasi.genelPilAyarIntent()
        )
    }

    /** Bugun hangi uygulamalarda calisildi: ad, sure ve en uzuna gore oran cubugu. */
    private fun bugunUygulamalariniCiz(satirlar: List<Pair<String, Long>>, izinVar: Boolean) {
        listeBugunUygulamalar.removeAllViews()
        if (satirlar.isEmpty()) {
            listeBugunUygulamalar.addView(
                TextView(this).apply {
                    text = if (izinVar) {
                        "Ders uygulamalarından birini açınca süre burada birikir."
                    } else {
                        "İzin verince bugünkü süren burada görünür."
                    }
                    setTextColor(getColor(R.color.metin_ikincil))
                    setTextSize(TypedValue.COMPLEX_UNIT_SP, 17f)
                }
            )
            return
        }
        val enUzun = satirlar.maxOf { it.second }.coerceAtLeast(1L)
        for ((ad, saniye) in satirlar) {
            val ust = LinearLayout(this).apply {
                orientation = LinearLayout.HORIZONTAL
                setPadding(0, dp(6), 0, dp(4))
            }
            ust.addView(
                TextView(this).apply {
                    text = ad
                    maxLines = 1
                    ellipsize = TextUtils.TruncateAt.END
                    layoutParams = LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f)
                    setTextColor(getColor(R.color.metin_ana))
                    setTextSize(TypedValue.COMPLEX_UNIT_SP, 18f)
                    setTypeface(typeface, Typeface.BOLD)
                }
            )
            ust.addView(
                TextView(this).apply {
                    text = OzetMetni.sure(saniye * 1000L)
                    setPadding(dp(12), 0, 0, 0)
                    setTextColor(getColor(R.color.metin_ana))
                    setTextSize(TypedValue.COMPLEX_UNIT_SP, 18f)
                    setTypeface(typeface, Typeface.BOLD)
                }
            )
            listeBugunUygulamalar.addView(ust)
            listeBugunUygulamalar.addView(
                ProgressBar(this, null, android.R.attr.progressBarStyleHorizontal).apply {
                    max = 100
                    progress = (saniye * 100L / enUzun).toInt().coerceAtLeast(3)
                    progressDrawable = getDrawable(R.drawable.cubuk)
                    importantForAccessibility = View.IMPORTANT_FOR_ACCESSIBILITY_NO
                    layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, dp(12)).apply {
                        bottomMargin = dp(6)
                    }
                }
            )
        }
    }

    private fun hedefSecenekleriniGoster() {
        val adlar = HEDEF_SECENEKLERI.map { if (it == 0) "Kapalı" else OzetMetni.sure(it * 60_000L) }
        AlertDialog.Builder(this)
            .setTitle("Günlük hedef (bu cihaz)")
            .setSingleChoiceItems(adlar.toTypedArray(), HEDEF_SECENEKLERI.indexOf(depo.gunlukHedefDk)) { pencere, sira ->
                depo.gunlukHedefDk = HEDEF_SECENEKLERI[sira]
                pencere.dismiss()
                anaEkraniYenile()
            }
            .setNegativeButton("Vazgeç", null)
            .show()
    }

    private fun gunBaslangiciSecenekleriniGoster() {
        val secenekler = GunlukOzetHesabi.SECENEK_SAATLER
        val mevcut = depo.gunBaslangici
        val secili = secenekler.indexOf(mevcut).coerceAtLeast(0)
        AlertDialog.Builder(this)
            .setTitle("Gün başlangıcı")
            .setSingleChoiceItems(secenekler.toTypedArray(), secili) { dialog, indeks ->
                depo.gunBaslangici = secenekler[indeks]
                dialog.dismiss()
                anaEkraniYenile()
            }
            .setNegativeButton("Vazgeç", null)
            .show()
    }

    private fun filtreEkraniniDoldur() {
        val paketler = depo.dersPaketleri
        val bekleyen = CevrimdisiKuyruk.bekleyenSayisi(depo.bekleyenOturumlarJson, System.currentTimeMillis())
        metinFiltreKuyruk.text = OzetMetni.bekleyenMetni(bekleyen)
            ?: "Bekleyen oturum yok; ölçülen her şey buluta eşitlendi."
        dugmeKuyruguTemizle.isEnabled = bekleyen > 0

        listeFiltreSatirlari.removeAllViews()
        metinFiltreBos.visibility = View.GONE
        if (paketler.isEmpty()) {
            metinOdakDetay.text = OzetMetni.odakDetay(
                GunlukOzetHesabi.hesapla(
                    oturumlar = emptyList(),
                    simdiMs = System.currentTimeMillis(),
                    saatDilimi = ZoneId.systemDefault(),
                    gunBaslangici = depo.gunBaslangici
                )
            )
            metinFiltreBos.text = "Hiç ders uygulaması seçili değil; hiçbir uygulama okunmuyor."
            metinFiltreBos.visibility = View.VISIBLE
            return
        }

        arkaPlanHavuzu.execute {
            val ozet = YerelSureHesaplayici.bugunOdakOzeti(
                context = applicationContext,
                depo = depo,
                simdiMs = System.currentTimeMillis()
            )
            val satirlar = OzetMetni.filtreSatirlari(paketler, ozet.paketSureleriSaniye)
            val adlar = satirlar.associate { it.paket to uygulamaAdiniBul(packageManager, it.paket) }
            runOnUiThread {
                if (isFinishing || isDestroyed || aktifEkran != Ekran.FILTRE) return@runOnUiThread
                metinOdakDetay.text = OzetMetni.odakDetay(ozet)
                listeFiltreSatirlari.removeAllViews()
                if (satirlar.isEmpty()) {
                    metinFiltreBos.text = "Seçili uygulamalar geçerli değil; hiçbir uygulama okunmuyor."
                    metinFiltreBos.visibility = View.VISIBLE
                    return@runOnUiThread
                }
                for (satir in satirlar) {
                    listeFiltreSatirlari.addView(
                        filtreSatiriOlustur(adlar[satir.paket] ?: satir.paket, satir)
                    )
                }
            }
        }
    }

    private fun filtreSatiriOlustur(ad: String, satir: FiltreSatiri): View {
        val kap = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(0, dp(6), 0, dp(6))
        }
        val sol = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            layoutParams = LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f)
        }
        sol.addView(
            TextView(this).apply {
                text = ad
                setTextColor(getColor(R.color.metin_ana))
                setTextSize(TypedValue.COMPLEX_UNIT_SP, 15f)
            }
        )
        sol.addView(
            TextView(this).apply {
                text = satir.paket
                setTextColor(getColor(R.color.metin_ikincil))
                setTextSize(TypedValue.COMPLEX_UNIT_SP, 12f)
            }
        )
        kap.addView(sol)
        kap.addView(
            TextView(this).apply {
                text = OzetMetni.sure(satir.sureSaniye * 1000L)
                setTextColor(
                    getColor(if (satir.sureSaniye > 0L) R.color.vurgu else R.color.metin_ikincil)
                )
                setTextSize(TypedValue.COMPLEX_UNIT_SP, 15f)
            }
        )
        return kap
    }

    private fun kuyrukTemizlemeOnayiGoster() {
        AlertDialog.Builder(this)
            .setTitle("Bekleyen kuyruğu temizle")
            .setMessage(
                "Henüz buluta gönderilmemiş oturumlar bu cihazdan silinecek ve bir daha gönderilmeyecek. " +
                    "Bu işlem geri alınamaz. Devam edilsin mi?"
            )
            .setPositiveButton("Evet, temizle") { _, _ ->
                // Eşitleme kilidi ağ çağrısı boyunca tutulabilir: ana iş parçacığını bekletme.
                arkaPlanHavuzu.execute {
                    synchronized(EsitlemeKilidi.kilit) {
                        depo.bekleyenKuyruguTemizle(System.currentTimeMillis())
                    }
                    runOnUiThread {
                        if (isFinishing || isDestroyed) return@runOnUiThread
                        if (aktifEkran == Ekran.FILTRE) filtreEkraniniDoldur()
                    }
                }
            }
            .setNegativeButton("Vazgeç", null)
            .show()
    }

    private fun gunlukEkraniniDoldur() {
        listeGunlukSatirlari.removeAllViews()
        val kayitlar = EsitlemeGunlugu.oku(depo.esitlemeGunluguJson)
        metinGunlukBos.visibility = if (kayitlar.isEmpty()) View.VISIBLE else View.GONE
        dugmeGunlukTemizle.isEnabled = kayitlar.isNotEmpty()
        for (kayit in kayitlar) {
            listeGunlukSatirlari.addView(
                TextView(this).apply {
                    text = EsitlemeGunlugu.satirMetni(kayit)
                    setTextColor(
                        getColor(
                            when (kayit.tur) {
                                GunlukTuru.BASARILI -> R.color.vurgu
                                GunlukTuru.HATA -> R.color.hata_kirmizi
                                GunlukTuru.ATLANDI -> R.color.metin_ikincil
                            }
                        )
                    )
                    setTextSize(TypedValue.COMPLEX_UNIT_SP, 13f)
                    setPadding(0, dp(6), 0, dp(6))
                }
            )
        }
    }

    private fun seciliUygulamaOzetiOlustur(paketler: Set<String>): String {
        if (paketler.isEmpty()) {
            return "Henüz ders uygulaması seçilmedi."
        }
        val pm = packageManager
        val adlar = paketler.map { paket ->
            uygulamaAdiniBul(pm, paket)
        }.sortedBy { turkceKucult(it) }

        return "${adlar.size} uygulama seçili: ${adlar.joinToString(", ")}"
    }

    private fun simdiEsitleIsleminiBaslat() {
        if (islemSuruyor) return
        islemSuruyor = true
        dugmeSimdiEsitle.isEnabled = false
        dugmeSimdiEsitle.text = "Eşitleniyor..."

        // Periyodik planin aktif oldugundan da emin ol.
        EsitlemePlanlayici.periyodikPlanla(this)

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

        arkaPlanHavuzu.execute {
            val sonuc = synchronized(EsitlemeKilidi.kilit) { esitleyici.esitle() }
            runOnUiThread {
                if (isFinishing || isDestroyed) return@runOnUiThread
                islemSuruyor = false
                dugmeSimdiEsitle.isEnabled = true
                dugmeSimdiEsitle.setText(R.string.simdi_esitle_dugme)
                anaEkraniYenile()

                val bildirim = when (sonuc) {
                    is EsitlemeSonucu.Basarili ->
                        "Eşitleme tamamlandı (${sonuc.gonderilenSayisi} oturum)."
                    is EsitlemeSonucu.Atlandi ->
                        sonuc.neden
                    is EsitlemeSonucu.Hata ->
                        sonuc.mesaj
                }
                Toast.makeText(this, bildirim, Toast.LENGTH_SHORT).show()
            }
        }
    }

    private fun bulutVerisiSilmeOnayiGoster() {
        if (islemSuruyor) return
        AlertDialog.Builder(this)
            .setTitle("Buluttaki mobil veriyi sil")
            .setMessage(
                "Bulut hesabındaki tüm tablet/telefon ders oturumların kalıcı olarak silinecek. " +
                    "Bilgisayarındaki yerel Heatmap veritabanı bu işlemden etkilenmez. Devam edilsin mi?"
            )
            .setPositiveButton("Evet, sil") { _, _ ->
                bulutVerisiniSilIsleminiBaslat()
            }
            .setNegativeButton("Vazgeç", null)
            .show()
    }

    private fun bulutVerisiniSilIsleminiBaslat() {
        if (islemSuruyor) return
        val kayitliJeton = depo.yenilemeJetoni.trim()
        val kayitliUserId = depo.userId.trim()
        if (kayitliJeton.isEmpty() || kayitliUserId.isEmpty()) {
            Toast.makeText(this, "Önce bulut hesabına giriş yapmalısın.", Toast.LENGTH_SHORT).show()
            return
        }

        islemSuruyor = true
        dugmeBulutVerisiniSil.isEnabled = false
        val nesil = depo.oturumNesli   // kilit beklenirken yapilan cikisi da yakalar

        val istemci = SupabaseIstemci(
            urlSaglayici = { depo.etkinSupabaseUrl },
            anonKeySaglayici = { depo.etkinSupabaseAnonKey }
        )

        arkaPlanHavuzu.execute {
            try {
                synchronized(EsitlemeKilidi.kilit) {
                    val guncelJeton = depo.yenilemeJetoni.trim().ifEmpty { kayitliJeton }
                    val yeniOturum = istemci.tokenYenile(guncelJeton)
                    synchronized(OturumKilidi) {
                        if (depo.oturumNesli == nesil && yeniOturum.yenilemeJetoni.isNotBlank() &&
                            yeniOturum.yenilemeJetoni != guncelJeton
                        ) {
                            depo.yenilemeJetoni = yeniOturum.yenilemeJetoni
                        }
                    }
                    val hedefUserId = yeniOturum.userId.ifBlank { kayitliUserId }
                    istemci.bulutVerisiniSil(
                        erisimJetoni = yeniOturum.erisimJetoni,
                        userId = hedefUserId
                    )
                    synchronized(OturumKilidi) {
                        // Arada cikis yapildiysa silme tamamlanir ama yerel duruma dokunulmaz.
                        if (depo.oturumNesli != nesil) return@synchronized
                        depo.sonBasariliMs = null
                        depo.sonGonderilenSayisi = 0
                        depo.sonHata = ""
                        // Silinen veri ne kuyruktan ne de yeniden taramadan geri yuklensin.
                        depo.bekleyenKuyruguTemizle(System.currentTimeMillis())
                    }
                }

                runOnUiThread {
                    if (isFinishing || isDestroyed) return@runOnUiThread
                    islemSuruyor = false
                    dugmeBulutVerisiniSil.isEnabled = true
                    anaEkraniYenile()
                    Toast.makeText(
                        this,
                        "Buluttaki tüm mobil ders oturumların silindi.",
                        Toast.LENGTH_LONG
                    ).show()
                }
            } catch (hata: BulutIstemciHatasi) {
                val temiz = Esitleyici.hataMesajiniTemizle(hata.kullaniciMesaji)
                depo.hataKaydet(temiz)
                runOnUiThread {
                    if (isFinishing || isDestroyed) return@runOnUiThread
                    islemSuruyor = false
                    dugmeBulutVerisiniSil.isEnabled = true
                    anaEkraniYenile()
                    Toast.makeText(this, temiz, Toast.LENGTH_LONG).show()
                }
            } catch (_: Exception) {
                runOnUiThread {
                    if (isFinishing || isDestroyed) return@runOnUiThread
                    islemSuruyor = false
                    dugmeBulutVerisiniSil.isEnabled = true
                    Toast.makeText(
                        this,
                        "Silme işlemi sırasında bağlantı hatası oluştu.",
                        Toast.LENGTH_LONG
                    ).show()
                }
            }
        }
    }

    private fun cikisYapOnayiGoster() {
        AlertDialog.Builder(this)
            .setTitle("Çıkış yap")
            .setMessage("Arka plan eşitlemesi durdurulacak ve bu cihazdaki oturum anahtarı silinecek.")
            .setPositiveButton("Çıkış yap") { _, _ ->
                EsitlemePlanlayici.iptalEt(this)
                depo.cikisYap()
                // Widget cikis yapan hesabin suresini gostermeye devam etmesin.
                val uygulama = applicationContext
                Thread { DersSuresiWidget.yenile(uygulama) }.start()
                girisAlanlariniHazirla()
                ekraniGoster(Ekran.GIRIS)
            }
            .setNegativeButton("Vazgeç", null)
            .show()
    }

    private fun dersUygulamalariEkraniniAc(donus: Ekran) {
        derstenDonulecekEkran = donus
        seciliPaketler.clear()
        seciliPaketler.addAll(depo.dersPaketleri)
        girdiUygulamaAra.setText("")
        ekraniGoster(Ekran.DERS_UYGULAMALARI)
        dersSayacVeTarayiciUyarisiniGuncelle()

        val seciliKopya = HashSet(seciliPaketler)
        arkaPlanHavuzu.execute {
            val liste = kuruluUygulamalariOku(seciliKopya)
            runOnUiThread {
                if (isFinishing || isDestroyed) return@runOnUiThread
                tumKuruluUygulamalar = liste
                uygulamaListesiniCiz(girdiUygulamaAra.text?.toString().orEmpty())
            }
        }
    }

    private fun kuruluUygulamalariOku(seciliKopya: Set<String>): List<KuruluUygulama> {
        val pm = packageManager
        val sorgu = Intent(Intent.ACTION_MAIN, null).apply {
            addCategory(Intent.CATEGORY_LAUNCHER)
        }
        val cozumler = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            pm.queryIntentActivities(sorgu, PackageManager.ResolveInfoFlags.of(0L))
        } else {
            @Suppress("DEPRECATION")
            pm.queryIntentActivities(sorgu, 0)
        }

        val harita = LinkedHashMap<String, KuruluUygulama>()
        for (cozum in cozumler) {
            val paket = cozum.activityInfo?.packageName?.trim().orEmpty()
            if (paket.isEmpty() || paket == packageName || !DersUygulamalari.paketGecerliMi(paket)) {
                continue
            }
            if (harita.containsKey(paket)) continue

            val gorunenAd = cozum.loadLabel(pm)?.toString()?.trim().orEmpty().ifEmpty { paket }
            harita[paket] = KuruluUygulama(
                ad = gorunenAd,
                paket = paket,
                yasakli = DersUygulamalari.yasakliMi(paket),
                tarayici = DersUygulamalari.tarayiciMi(paket)
            )
        }

        // Onceden secili olan (ornegin varsayilan Samsung Notes) listede yoksa yine de goster.
        for (secili in seciliKopya) {
            if (!harita.containsKey(secili) && DersUygulamalari.secilebilirMi(secili)) {
                harita[secili] = KuruluUygulama(
                    ad = uygulamaAdiniBul(pm, secili),
                    paket = secili,
                    yasakli = false,
                    tarayici = DersUygulamalari.tarayiciMi(secili)
                )
            }
        }

        return harita.values.sortedWith(
            compareBy<KuruluUygulama> { it.yasakli }
                .thenByDescending { it.paket in seciliKopya }
                .thenBy { turkceKucult(it.ad) }
        )
    }

    private fun uygulamaListesiniCiz(aramaMetni: String) {
        listeKuruluUygulamalar.removeAllViews()
        val aranan = turkceKucult(aramaMetni.trim())

        val suzulmus = if (aranan.isEmpty()) {
            tumKuruluUygulamalar
        } else {
            tumKuruluUygulamalar.filter { uyg ->
                turkceKucult(uyg.ad).contains(aranan) ||
                    turkceKucult(uyg.paket).contains(aranan)
            }
        }

        if (suzulmus.isEmpty()) {
            val bosMetin = TextView(this).apply {
                text = "Eşleşen uygulama bulunamadı."
                setTextColor(getColor(R.color.metin_ikincil))
                setTextSize(TypedValue.COMPLEX_UNIT_SP, 14f)
                setPadding(dp(8), dp(12), dp(8), dp(12))
            }
            listeKuruluUygulamalar.addView(bosMetin)
            return
        }

        for (uyg in suzulmus) {
            listeKuruluUygulamalar.addView(uygulamaSatiriOlustur(uyg))
        }
    }

    private fun uygulamaSatiriOlustur(uyg: KuruluUygulama): View {
        val satir = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            layoutParams = LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.WRAP_CONTENT
            )
            setPadding(dp(8), dp(10), dp(8), dp(10))
        }

        val metinKutusu = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            layoutParams = LinearLayout.LayoutParams(
                0,
                ViewGroup.LayoutParams.WRAP_CONTENT,
                1f
            )
        }

        val baslik = TextView(this).apply {
            text = uyg.ad
            setTextColor(
                getColor(if (uyg.yasakli) R.color.metin_ikincil else R.color.metin_ana)
            )
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 15f)
        }

        val altBilgi = TextView(this).apply {
            text = if (uyg.yasakli) {
                "${uyg.paket}\nYouTube hiçbir zaman ders sayılmaz"
            } else if (uyg.tarayici) {
                "${uyg.paket} · Web tarayıcısı"
            } else {
                uyg.paket
            }
            setTextColor(
                getColor(if (uyg.yasakli) R.color.uyari_turuncu else R.color.metin_ikincil)
            )
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 12f)
        }

        metinKutusu.addView(baslik)
        metinKutusu.addView(altBilgi)

        val onayKutusu = CheckBox(this).apply {
            isEnabled = !uyg.yasakli
            isChecked = !uyg.yasakli && (uyg.paket in seciliPaketler)
        }

        if (!uyg.yasakli) {
            onayKutusu.setOnCheckedChangeListener { _, isaretli ->
                if (isaretli) {
                    seciliPaketler.add(uyg.paket)
                } else {
                    seciliPaketler.remove(uyg.paket)
                }
                depo.dersPaketleri = seciliPaketler
                dersSayacVeTarayiciUyarisiniGuncelle()
            }
            satir.setOnClickListener {
                onayKutusu.isChecked = !onayKutusu.isChecked
            }
        }

        satir.addView(metinKutusu)
        satir.addView(onayKutusu)
        return satir
    }

    private fun dersSayacVeTarayiciUyarisiniGuncelle() {
        metinDersSayac.text = "${seciliPaketler.size} ders uygulaması seçili"
        val tarayiciSecili = seciliPaketler.any { DersUygulamalari.tarayiciMi(it) }
        metinTarayiciUyarisi.visibility = if (tarayiciSecili) View.VISIBLE else View.GONE
    }

    private fun uygulamaAdiniBul(pm: PackageManager, paket: String): String {
        if (paket == DersUygulamalari.SAMSUNG_NOTES_PAKETI) {
            return try {
                val bilgi = uygulamaBilgisiAl(pm, paket)
                pm.getApplicationLabel(bilgi).toString().trim().ifEmpty { "Samsung Notes" }
            } catch (_: PackageManager.NameNotFoundException) {
                "Samsung Notes"
            }
        }
        return try {
            val bilgi = uygulamaBilgisiAl(pm, paket)
            pm.getApplicationLabel(bilgi).toString().trim().ifEmpty { paket }
        } catch (_: PackageManager.NameNotFoundException) {
            paket
        }
    }

    private fun uygulamaBilgisiAl(
        pm: PackageManager,
        paket: String
    ): android.content.pm.ApplicationInfo {
        return if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            pm.getApplicationInfo(paket, PackageManager.ApplicationInfoFlags.of(0L))
        } else {
            @Suppress("DEPRECATION")
            pm.getApplicationInfo(paket, 0)
        }
    }

    private fun guvenliAyarAc(birincil: Intent, ikincil: Intent) {
        try {
            startActivity(birincil)
        } catch (_: ActivityNotFoundException) {
            try {
                startActivity(ikincil)
            } catch (_: ActivityNotFoundException) {
                startActivity(Intent(Settings.ACTION_SETTINGS))
            }
        }
    }

    private fun turkceKucult(metin: String): String {
        return metin
            .replace('İ', 'i')
            .replace('I', 'ı')
            .lowercase(Locale.forLanguageTag("tr-TR"))
    }

    private fun dp(deger: Int): Int {
        return TypedValue.applyDimension(
            TypedValue.COMPLEX_UNIT_DIP,
            deger.toFloat(),
            resources.displayMetrics
        ).toInt()
    }

    private companion object {
        /** `2 Ocak Cumartesi` */
        val GUN_BICIMI: DateTimeFormatter =
            DateTimeFormatter.ofPattern("d MMMM EEEE", Locale.forLanguageTag("tr-TR"))
        val HEDEF_SECENEKLERI: List<Int> = listOf(0, 30, 45, 60, 90, 120, 180, 240)
    }
}
