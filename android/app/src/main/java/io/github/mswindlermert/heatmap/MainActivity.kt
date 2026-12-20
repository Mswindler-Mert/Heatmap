package io.github.mswindlermert.heatmap

import android.app.Activity
import android.app.AlertDialog
import android.content.ActivityNotFoundException
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import android.os.Bundle
import android.provider.Settings
import android.text.Editable
import android.text.TextWatcher
import android.util.TypedValue
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.widget.Button
import android.widget.CheckBox
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.TextView
import android.widget.Toast
import java.time.Instant
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.util.Locale
import java.util.concurrent.ExecutorService
import java.util.concurrent.Executors

/**
 * Heatmap Mobil tek ekranli yalin arayuzu (4 gorunum):
 * 1) Giris (+ katlanabilir Gelismis Supabase URL / Anon Key)
 * 2) Ana ekran (Kullanim erisimi, Pil kisitlamasi, Ders uygulamalari, Bugun suresi, Simdi esitle,
 *    Ne gonderiliyor?, Buluttaki tablet verimi sil, Cikis yap)
 * 3) Ders uygulamalari secici (YouTube kilitli, tarayici secilirse acik uyari)
 * 4) Ne gonderiliyor? (Acik Turkce gizlilik metni)
 */
class MainActivity : Activity() {

    private enum class Ekran {
        GIRIS,
        ANA,
        DERS_UYGULAMALARI,
        GIZLILIK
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
    private var gizliliktenDonulecekEkran: Ekran = Ekran.ANA
    private var islemSuruyor: Boolean = false

    private var tumKuruluUygulamalar: List<KuruluUygulama> = emptyList()
    private val seciliPaketler: MutableSet<String> = LinkedHashSet()

    // Kok gorunumler
    private lateinit var gorunumGiris: View
    private lateinit var gorunumAna: View
    private lateinit var gorunumDersUygulamalari: View
    private lateinit var gorunumGizlilik: View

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
    private lateinit var metinSonHata: TextView
    private lateinit var dugmeSimdiEsitle: Button
    private lateinit var metinKullanimIzniDurum: TextView
    private lateinit var dugmeKullanimIzniAc: Button
    private lateinit var metinPilDurum: TextView
    private lateinit var dugmePilAyarlariAc: Button
    private lateinit var metinSeciliUygulamalar: TextView
    private lateinit var dugmeUygulamalariDuzenle: Button
    private lateinit var dugmeNeGonderiliyor: Button
    private lateinit var dugmeBulutVerisiniSil: Button
    private lateinit var dugmeCikisYap: Button

    // 3) Ders uygulamalari bilesenleri
    private lateinit var dugmeDersGeri: Button
    private lateinit var metinDersSayac: TextView
    private lateinit var girdiUygulamaAra: EditText
    private lateinit var metinTarayiciUyarisi: TextView
    private lateinit var listeKuruluUygulamalar: LinearLayout

    // 4) Gizlilik bilesenleri
    private lateinit var dugmeGizlilikGeri: Button

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_main)

        depo = AyarDeposu(this)
        bilesenleriBagla()
        olaylariBagla()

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
        if (aktifEkran == Ekran.ANA && depo.girisYapildiMi) {
            anaEkraniYenile()
        }
    }

    @Suppress("DEPRECATION")
    override fun onBackPressed() {
        when (aktifEkran) {
            Ekran.DERS_UYGULAMALARI -> {
                depo.dersPaketleri = seciliPaketler
                ekraniGoster(Ekran.ANA)
            }
            Ekran.GIZLILIK -> {
                ekraniGoster(gizliliktenDonulecekEkran)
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
        gorunumDersUygulamalari = findViewById(R.id.gorunum_ders_uygulamalari)
        gorunumGizlilik = findViewById(R.id.gorunum_gizlilik)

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
        metinSonHata = findViewById(R.id.metin_son_hata)
        dugmeSimdiEsitle = findViewById(R.id.dugme_simdi_esitle)
        metinKullanimIzniDurum = findViewById(R.id.metin_kullanim_izni_durum)
        dugmeKullanimIzniAc = findViewById(R.id.dugme_kullanim_izni_ac)
        metinPilDurum = findViewById(R.id.metin_pil_durum)
        dugmePilAyarlariAc = findViewById(R.id.dugme_pil_ayarlari_ac)
        metinSeciliUygulamalar = findViewById(R.id.metin_secili_uygulamalar)
        dugmeUygulamalariDuzenle = findViewById(R.id.dugme_uygulamalari_duzenle)
        dugmeNeGonderiliyor = findViewById(R.id.dugme_ne_gonderiliyor)
        dugmeBulutVerisiniSil = findViewById(R.id.dugme_bulut_verisini_sil)
        dugmeCikisYap = findViewById(R.id.dugme_cikis_yap)

        dugmeDersGeri = findViewById(R.id.dugme_ders_geri)
        metinDersSayac = findViewById(R.id.metin_ders_sayac)
        girdiUygulamaAra = findViewById(R.id.girdi_uygulama_ara)
        metinTarayiciUyarisi = findViewById(R.id.metin_tarayici_uyarisi)
        listeKuruluUygulamalar = findViewById(R.id.liste_kurulu_uygulamalar)

        dugmeGizlilikGeri = findViewById(R.id.dugme_gizlilik_geri)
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

        dugmeKullanimIzniAc.setOnClickListener {
            guvenliAyarAc(
                birincil = KullanimIzni.paketAyarIntent(this),
                ikincil = KullanimIzni.genelAyarIntent()
            )
        }

        dugmePilAyarlariAc.setOnClickListener {
            guvenliAyarAc(
                birincil = PilKisitlamasi.uygulamaDetayIntent(this),
                ikincil = PilKisitlamasi.genelPilAyarIntent()
            )
        }

        dugmeSimdiEsitle.setOnClickListener {
            simdiEsitleIsleminiBaslat()
        }

        dugmeUygulamalariDuzenle.setOnClickListener {
            dersUygulamalariEkraniniAc()
        }

        dugmeNeGonderiliyor.setOnClickListener {
            gizliliktenDonulecekEkran = Ekran.ANA
            ekraniGoster(Ekran.GIZLILIK)
        }

        dugmeBulutVerisiniSil.setOnClickListener {
            bulutVerisiSilmeOnayiGoster()
        }

        dugmeCikisYap.setOnClickListener {
            cikisYapOnayiGoster()
        }

        dugmeDersGeri.setOnClickListener {
            depo.dersPaketleri = seciliPaketler
            ekraniGoster(Ekran.ANA)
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
    }

    private fun ekraniGoster(hedef: Ekran) {
        aktifEkran = hedef
        gorunumGiris.visibility = if (hedef == Ekran.GIRIS) View.VISIBLE else View.GONE
        gorunumAna.visibility = if (hedef == Ekran.ANA) View.VISIBLE else View.GONE
        gorunumDersUygulamalari.visibility =
            if (hedef == Ekran.DERS_UYGULAMALARI) View.VISIBLE else View.GONE
        gorunumGizlilik.visibility = if (hedef == Ekran.GIZLILIK) View.VISIBLE else View.GONE

        if (hedef == Ekran.ANA) {
            anaEkraniYenile()
        }
    }

    private fun girisAlanlariniHazirla() {
        girdiEposta.setText(depo.eposta)
        girdiSifre.setText("")
        girdiSupabaseUrl.setText(depo.ozelSupabaseUrl)
        girdiSupabaseKey.setText(depo.ozelSupabaseAnonKey)
        metinGirisHata.visibility = View.GONE

        val gomuluHazir = BuildConfig.SUPABASE_URL.isNotBlank() &&
            BuildConfig.SUPABASE_ANON_KEY.isNotBlank()
        if (gomuluHazir) {
            metinGelismisIpucu.text =
                "Bu derlemede varsayılan Supabase bağlantı bilgisi tanımlı. Yalnızca kendi özel projeni kullanacaksan doldur."
            kutuGelismis.visibility =
                if (depo.ozelSupabaseUrl.isNotBlank()) View.VISIBLE else View.GONE
        } else {
            metinGelismisIpucu.text =
                "Masaüstü Heatmap config.toml dosyasındaki supabase_url ve supabase_anon_key değerlerini gir."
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
            girisHatasiGoster("Önce Gelişmiş bölümünden Supabase URL ve Anon anahtarını gir.")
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
                depo.oturumKaydet(oturum)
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
            metinKullanimIzniDurum.text = "Verildi — ders süresi ölçülüyor"
            metinKullanimIzniDurum.setTextColor(getColor(R.color.yesil_acik))
        } else {
            metinKullanimIzniDurum.text = "Verilmedi — ölçüm için izin gerekli"
            metinKullanimIzniDurum.setTextColor(getColor(R.color.uyari_turuncu))
        }

        val pilMuaf = PilKisitlamasi.muafMi(this)
        if (pilMuaf) {
            metinPilDurum.text = "Kısıtlanmamış (önerilen)"
            metinPilDurum.setTextColor(getColor(R.color.yesil_acik))
        } else {
            metinPilDurum.text = "Kısıtlı — Pil > Kısıtlanmamış seçilmesi önerilir"
            metinPilDurum.setTextColor(getColor(R.color.uyari_turuncu))
        }

        val sonZaman = depo.sonBasariliMs
        if (sonZaman != null) {
            val tarihMetni = zamanBicimle(sonZaman)
            metinSonEsitleme.text =
                "Son eşitleme: $tarihMetni (${depo.sonGonderilenSayisi} oturum gönderildi)"
        } else {
            metinSonEsitleme.text = "Henüz bulut eşitlemesi yapılmadı."
        }

        val hata = depo.sonHata
        if (hata.isNotBlank()) {
            metinSonHata.text = "Son hata: $hata"
            metinSonHata.visibility = View.VISIBLE
        } else {
            metinSonHata.visibility = View.GONE
        }

        val paketler = depo.dersPaketleri
        metinSeciliUygulamalar.text = seciliUygulamaOzetiOlustur(paketler)

        arkaPlanHavuzu.execute {
            val bugunMs = YerelSureHesaplayici.bugunDersSuresiMs(
                context = applicationContext,
                depo = depo,
                simdiMs = System.currentTimeMillis()
            )
            val sureMetni = YerelSureHesaplayici.sureBicimle(bugunMs)
            runOnUiThread {
                if (isFinishing || isDestroyed) return@runOnUiThread
                metinBugunSure.text = sureMetni
            }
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

        val istemci = SupabaseIstemci(
            urlSaglayici = { depo.etkinSupabaseUrl },
            anonKeySaglayici = { depo.etkinSupabaseAnonKey }
        )

        arkaPlanHavuzu.execute {
            try {
                synchronized(EsitlemeKilidi.kilit) {
                    val guncelJeton = depo.yenilemeJetoni.trim().ifEmpty { kayitliJeton }
                    val yeniOturum = istemci.tokenYenile(guncelJeton)
                    if (yeniOturum.yenilemeJetoni.isNotBlank() && yeniOturum.yenilemeJetoni != guncelJeton) {
                        depo.yenilemeJetoni = yeniOturum.yenilemeJetoni
                    }
                    val hedefUserId = yeniOturum.userId.ifBlank { kayitliUserId }
                    istemci.bulutVerisiniSil(
                        erisimJetoni = yeniOturum.erisimJetoni,
                        userId = hedefUserId
                    )
                    depo.sonBasariliMs = null
                    depo.sonGonderilenSayisi = 0
                    depo.sonHata = ""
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
                girisAlanlariniHazirla()
                ekraniGoster(Ekran.GIRIS)
            }
            .setNegativeButton("Vazgeç", null)
            .show()
    }

    private fun dersUygulamalariEkraniniAc() {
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

    private fun zamanBicimle(epochMs: Long): String {
        val bicimleyici = DateTimeFormatter.ofPattern("dd.MM.yyyy HH:mm", Locale.forLanguageTag("tr-TR"))
        return Instant.ofEpochMilli(epochMs)
            .atZone(ZoneId.systemDefault())
            .format(bicimleyici)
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
}
