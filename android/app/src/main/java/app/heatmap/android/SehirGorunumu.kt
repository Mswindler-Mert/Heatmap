package app.heatmap.android

import android.content.Context
import android.graphics.Canvas
import android.graphics.Paint
import android.graphics.Path
import android.graphics.RectF
import android.util.AttributeSet
import android.view.View

/** Binalarin boyunu ve yanan pencere sayisini hesaplar (saf JVM, test edilebilir). */
object SehirHesabi {

    const val PENCERE_SANIYE: Long = 5L * 60L   // Her yanan pencere 5 dakika
    const val SUTUN: Int = 3
    const val EN_COK_BINA: Int = 5

    /** Yanan pencere sayisi: 0 sure 0 pencere, 1 saniye bile olsa en az 1 pencere. */
    fun yananPencere(saniye: Long): Int {
        if (saniye <= 0L) return 0
        return ((saniye + PENCERE_SANIYE / 2) / PENCERE_SANIYE).toInt().coerceAtLeast(1)
    }

    /** Kat sayisi: pencereler sigacak kadar, en az 2, en cok [enCok]. */
    fun katSayisi(saniye: Long, enCok: Int): Int {
        val gereken = (yananPencere(saniye) + SUTUN - 1) / SUTUN
        return gereken.coerceIn(2, enCok.coerceAtLeast(2))
    }

    /** Ayin ne kadari dolu: 0..1. Hedef yoksa yarim ay. */
    fun ayOrani(toplamSaniye: Long, hedefDk: Int): Float {
        if (hedefDk <= 0) return 0.5f
        return (toplamSaniye / (hedefDk * 60f)).coerceIn(0f, 1f)
    }
}

/**
 * Ana ekrandaki sehir: her bina bugun kullanilan bir ders uygulamasi, her yanan pencere 5 dakika.
 * Ay, gunluk hedefle dolar. Olculer dp; yalnizca cizim yapar, veri okumaz.
 */
class SehirGorunumu @JvmOverloads constructor(
    context: Context,
    attrs: AttributeSet? = null
) : View(context, attrs) {

    private val boya = Paint(Paint.ANTI_ALIAS_FLAG)
    private val dikdortgen = RectF()
    private val yol = Path()

    private var sureler: List<Long> = emptyList()
    private var ayOrani: Float = 0.5f

    private val siluet1 = context.getColor(R.color.siluet_1)
    private val siluet2 = context.getColor(R.color.siluet_2)
    private val bina = context.getColor(R.color.bina)
    private val binaKenar = context.getColor(R.color.bina_kenar)
    private val yer = context.getColor(R.color.yer)
    private val yerCizgi = context.getColor(R.color.yer_cizgi)
    private val sonuk = context.getColor(R.color.isik_sonuk)
    private val isiklar = intArrayOf(
        context.getColor(R.color.isik_orta),
        context.getColor(R.color.isik_cok),
        context.getColor(R.color.isik_az),
        context.getColor(R.color.isik_orta)
    )
    private val tenteler = intArrayOf(
        context.getColor(R.color.tente_sari),
        context.getColor(R.color.tente_kirmizi),
        context.getColor(R.color.tente_yesil)
    )
    private val antenIsigi = context.getColor(R.color.uyari)
    private val yildiz = context.getColor(R.color.yildiz)
    private val ay = context.getColor(R.color.ay)
    private val ayKrater = context.getColor(R.color.ay_krater)
    private val ayGolge = context.getColor(R.color.ay_golge)

    /** [sureler]: uygulama basina saniye, coktan aza. */
    fun goster(sureler: List<Long>, ayOrani: Float) {
        this.sureler = sureler.take(SehirHesabi.EN_COK_BINA)
        this.ayOrani = ayOrani
        invalidate()
    }

    override fun onDraw(canvas: Canvas) {
        super.onDraw(canvas)
        // Genis ekranda (tablet) sehir de buyur; alcak ekranda binalar sigsin diye sinirli.
        val yogunluk = resources.displayMetrics.density
        val buyutme = minOf(width / yogunluk / 420f, height / yogunluk / 240f).coerceIn(1f, 1.8f)
        val olcek = yogunluk * buyutme
        canvas.save()
        canvas.scale(olcek, olcek)
        val en = width / olcek
        val zemin = height / olcek - 14f

        for ((x, y, r) in YILDIZLAR) daire(canvas, en * x, zemin * y, r, yildiz)
        ayiCiz(canvas, en - 74f, 46f, 36f)
        siluetCiz(canvas, en, zemin, SILUET_UZAK, siluet1)
        siluetCiz(canvas, en, zemin, SILUET_YAKIN, siluet2)

        // Hic sure yoksa isiklari sonuk uc bina: sehir bekliyor
        val cizilecek = sureler.ifEmpty { listOf(0L, 0L, 0L) }
        val aralik = minOf(74f, (en - 32f) / cizilecek.size)
        val sol = (en - aralik * cizilecek.size) / 2f
        val enCokKat = ((zemin - 62f) / KAT_BOYU).toInt()
        cizilecek.forEachIndexed { sira, saniye ->
            val kat = if (saniye <= 0L) 4 - sira % 3 else SehirHesabi.katSayisi(saniye, enCokKat)
            binaCiz(canvas, sol + aralik * sira + (aralik - BINA_ENI) / 2f, zemin, kat, saniye, sira)
        }

        kutu(canvas, 0f, zemin, en, zemin + 14f, yer)
        kutu(canvas, 0f, zemin, en, zemin + 4f, yerCizgi)
        canvas.restore()
    }

    private fun binaCiz(canvas: Canvas, x: Float, zemin: Float, kat: Int, saniye: Long, sira: Int) {
        val tepe = zemin - 30f - kat * KAT_BOYU
        kutu(canvas, x, tepe, x + BINA_ENI, zemin, bina)
        kutu(canvas, x, tepe, x + 6f, zemin, binaKenar)
        when (sira % 3) {
            0 -> {
                kutu(canvas, x + 26f, tepe - 7f, x + 46f, tepe, bina)
                kutu(canvas, x + 35f, tepe - 24f, x + 37f, tepe, bina)
                daire(canvas, x + 36f, tepe - 25f, 2.6f, antenIsigi)
            }
            1 -> kutu(canvas, x + 14f, tepe - 9f, x + 42f, tepe, bina)
            else -> {
                yol.reset()
                yol.moveTo(x - 3f, tepe)
                yol.lineTo(x + BINA_ENI / 2f, tepe - 17f)
                yol.lineTo(x + BINA_ENI + 3f, tepe)
                yol.close()
                boya.color = bina
                canvas.drawPath(yol, boya)
            }
        }
        val yanan = SehirHesabi.yananPencere(saniye)
        for (i in 0 until kat * SehirHesabi.SUTUN) {
            val px = x + 12f + (i % SehirHesabi.SUTUN) * 15f
            val py = zemin - 30f - (i / SehirHesabi.SUTUN + 1) * KAT_BOYU + 6f
            boya.color = if (i < yanan) isiklar[(i * 7 + sira) % isiklar.size] else sonuk
            dikdortgen.set(px, py, px + 10f, py + 13f)
            canvas.drawRoundRect(dikdortgen, 1.5f, 1.5f, boya)
        }
        yol.reset()
        yol.moveTo(x - 1f, zemin - 24f)
        yol.lineTo(x + BINA_ENI + 1f, zemin - 24f)
        yol.lineTo(x + BINA_ENI + 5f, zemin - 15f)
        yol.lineTo(x - 5f, zemin - 15f)
        yol.close()
        boya.color = tenteler[sira % tenteler.size]
        canvas.drawPath(yol, boya)
        kutu(canvas, x + BINA_ENI - 18f, zemin - 15f, x + BINA_ENI - 7f, zemin, yer)
    }

    private fun ayiCiz(canvas: Canvas, x: Float, y: Float, r: Float) {
        daire(canvas, x, y, r, ayGolge)
        if (ayOrani > 0.02f) {
            // Sag yari daire + icteki elips: oran buyudukce elips sola gecer
            val ic = r * kotlin.math.abs(1f - 2f * ayOrani)
            yol.reset()
            dikdortgen.set(x - r, y - r, x + r, y + r)
            yol.arcTo(dikdortgen, -90f, 180f, true)
            if (ic > 0.5f) {
                dikdortgen.set(x - ic, y - r, x + ic, y + r)
                yol.arcTo(dikdortgen, 90f, if (ayOrani < 0.5f) -180f else 180f)
            }
            yol.close()
            boya.color = ay
            canvas.drawPath(yol, boya)
            canvas.save()
            canvas.clipPath(yol)
            daire(canvas, x + r * 0.35f, y - r * 0.4f, r * 0.17f, ayKrater)
            daire(canvas, x + r * 0.55f, y + r * 0.2f, r * 0.11f, ayKrater)
            daire(canvas, x + r * 0.12f, y + r * 0.48f, r * 0.2f, ayKrater)
            daire(canvas, x - r * 0.45f, y - r * 0.1f, r * 0.14f, ayKrater)
            canvas.restore()
        }
    }

    private fun siluetCiz(canvas: Canvas, en: Float, zemin: Float, boylar: FloatArray, renk: Int) {
        val genislik = en / boylar.size
        boylar.forEachIndexed { i, boy ->
            kutu(canvas, i * genislik, zemin * (1f - boy), (i + 1) * genislik + 1f, zemin, renk)
        }
    }

    private fun kutu(canvas: Canvas, sol: Float, ust: Float, sag: Float, alt: Float, renk: Int) {
        boya.color = renk
        canvas.drawRect(sol, ust, sag, alt, boya)
    }

    private fun daire(canvas: Canvas, x: Float, y: Float, r: Float, renk: Int) {
        boya.color = renk
        canvas.drawCircle(x, y, r, boya)
    }

    private companion object {
        const val BINA_ENI = 58f
        const val KAT_BOYU = 20f
        val SILUET_UZAK = floatArrayOf(.42f, .56f, .38f, .62f, .47f, .34f, .58f, .44f, .52f)
        val SILUET_YAKIN = floatArrayOf(.3f, .24f, .4f, .33f, .22f, .37f, .27f)
        val YILDIZLAR = listOf(
            Triple(.06f, .12f, 1.6f), Triple(.17f, .3f, 1.1f), Triple(.24f, .08f, 1.3f),
            Triple(.36f, .2f, 1.7f), Triple(.47f, .07f, 1.1f), Triple(.55f, .27f, 1.3f),
            Triple(.64f, .12f, 1.1f), Triple(.95f, .34f, 1.4f), Triple(.1f, .42f, 1.1f)
        )
    }
}
