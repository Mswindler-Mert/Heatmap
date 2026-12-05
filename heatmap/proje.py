"""IDE ve editör pencere başlıklarından ders/proje/klasör adını ayrıştırma.

Desteklenen editörler:
  * VS Code, VS Code Insiders, VSCodium, Antigravity, Cursor, Windsurf
    Örnek başlıklar:
      "main.py - ders-takip - Visual Studio Code"      -> "ders-takip"
      "● ayar.py - ders-takip (Workspace) - Cursor"    -> "ders-takip"
      "ders-takip - Antigravity"                       -> "ders-takip"
      "Welcome - Visual Studio Code"                   -> None
      "notlar.txt - Visual Studio Code"                -> None (tekil dosya, proje klasörü yok)
  * JetBrains IDE'leri (PyCharm, IntelliJ IDEA, CLion, WebStorm, GoLand, Rider, DataGrip...)
    Örnek: "ders-takip – main.py"                      -> "ders-takip"
  * Microsoft Visual Studio (devenv.exe)
    Örnek: "Heatmap (Running) - Microsoft Visual Studio" -> "Heatmap"

GİZLİLİK / DOĞRULUK: Proje açık değilse (hoş geldiniz ekranı, ayarlar, adsız dosya,
boş editör penceresi) yanlış/boş isim yerine None döner.
"""

import re

PROJE_EN_UZUN = 120
ETIKETSIZ_PROJE = "Etiketsiz"

_VSCODE_SURECLERI = {
    "code.exe",
    "code - insiders.exe",
    "vscodium.exe",
    "antigravity.exe",
    "cursor.exe",
    "windsurf.exe",
}

_JETBRAINS_SURECLERI = {
    "pycharm64.exe",
    "pycharm.exe",
    "idea64.exe",
    "idea.exe",
    "clion64.exe",
    "clion.exe",
    "webstorm64.exe",
    "goland64.exe",
    "rider64.exe",
    "datagrip64.exe",
    "phpstorm64.exe",
    "rubymine64.exe",
}

_VSCODE_SONEKI = re.compile(
    r"^(?:Visual Studio Code(?:\s+-\s+Insiders)?|VSCodium|Antigravity|Cursor|Windsurf)"
    r"(?:\s+[\[(](?:Administrator|Yönetici)[\])])?$",
    re.IGNORECASE,
)
_AYIRICI = re.compile(r"\s+[-–—]\s+")
_KIRLI_ISARET = re.compile(r"^[●•*]\s*")
_CALISMA_ALANI_EKI = re.compile(r"\s*\((?:Workspace|Çalışma Alanı)\)\s*$", re.IGNORECASE)
_UZAK_EKI = re.compile(r"\s*\[(?:WSL|SSH|Dev Container|Codespaces|Remote)[^\]]*\]\s*$", re.IGNORECASE)

_YOKSAYILAN_EKRANLAR = {
    "welcome",
    "get started",
    "getting started",
    "hoş geldiniz",
    "settings",
    "ayarlar",
    "keyboard shortcuts",
    "klavye kısayolları",
    "extensions",
    "uzantılar",
    "release notes",
    "sürüm notları",
    "keybindings",
    "about",
    "hakkında",
    "walkthrough",
    "start page",
    "output",
    "terminal",
}

_YOKSAYILAN_ONEKLER = (
    "extension:",
    "extensions:",
    "untitled-",
    "adsız-",
    "walkthrough:",
    "settings:",
    "ayarlar:",
    "diff ",
    "welcome to ",
)

# Tek başına açılmış uzantılı dosyalar (örn. "notlar.txt - Visual Studio Code") klasör sayılmaz.
_TEKIL_DOSYA = re.compile(
    r"\.(?:py|pyw|js|mjs|cjs|ts|tsx|jsx|txt|md|json|toml|html|htm|css|scss|c|cpp|cc|h|hpp|"
    r"java|cs|rs|go|rb|php|sql|sh|bat|cmd|ps1|yaml|yml|xml|csv|log|ipynb|env|ini|cfg|conf)$",
    re.IGNORECASE,
)

_VS_SONEKI = re.compile(
    r"\s+[-–—]\s+Microsoft Visual Studio(?:\s*\([^)]*\))?(?:\s*\[[^\]]*\])?\s*$",
    re.IGNORECASE,
)
_VS_DURUM_EKI = re.compile(r"\s*\((?:Running|Debugging|Break|Design)\)\s*$", re.IGNORECASE)


def proje_temizle(ad: str | None) -> str | None:
    """Kullanıcının girdiği manuel ders/proje etiketini temizler; boşsa None döndürür."""
    if not ad:
        return None
    temiz = " ".join(ad.split()).strip()
    if not temiz:
        return None
    return temiz[:PROJE_EN_UZUN]


def _kucult(metin: str) -> str:
    # Türkçe I/İ ve ı/i farkının büyük/küçük harfte eşleşmeyi bozmaması için ikisini de 'i' yap
    return metin.replace("İ", "i").lower().replace("ı", "i")


def proje_kurali_eslestir(kurallar: dict[str, list[str]] | None, baslik: str = "",
                          alan_adi: str = "", ide_proje: str | None = None) -> str | None:
    """[proje_kurallari] tablosuna göre başlık, alan adı veya IDE klasöründen ders/proje seçer.

    Birden fazla anahtar kelime eşleşirse en uzun (en özgül) anahtar kelime kazanır;
    eşit uzunlukta ilk tanımlı kural seçilir.
    """
    if not kurallar:
        return None
    aday_metinler = [_kucult(m) for m in (baslik, ide_proje, alan_adi) if m]
    if not aday_metinler:
        return None

    en_iyi_proje: str | None = None
    en_iyi_uzunluk = 0
    for proje_adi, kelimeler in kurallar.items():
        temiz_ad = proje_temizle(proje_adi)
        if not temiz_ad or not isinstance(kelimeler, (list, tuple)):
            continue
        for ham_kelime in kelimeler:
            if not isinstance(ham_kelime, str):
                continue
            kelime = _kucult(ham_kelime.strip())
            if not kelime:
                continue
            if any(kelime in metin for metin in aday_metinler) and len(kelime) > en_iyi_uzunluk:
                en_iyi_uzunluk = len(kelime)
                en_iyi_proje = temiz_ad
    return en_iyi_proje


def _gecerli_proje_parcasi(parca: str, tekil_dosya_ele: bool = False) -> str | None:
    temiz = _KIRLI_ISARET.sub("", parca).strip()
    temiz = _UZAK_EKI.sub("", temiz).strip()
    temiz = _CALISMA_ALANI_EKI.sub("", temiz).strip()
    temiz = _UZAK_EKI.sub("", temiz).strip()
    if not temiz or len(temiz) > PROJE_EN_UZUN:
        return None

    kucuk = temiz.replace("İ", "i").lower()
    if kucuk in _YOKSAYILAN_EKRANLAR or _VSCODE_SONEKI.match(temiz):
        return None
    if any(kucuk.startswith(onek) for onek in _YOKSAYILAN_ONEKLER):
        return None
    if tekil_dosya_ele and _TEKIL_DOSYA.search(temiz):
        return None
    return temiz


def _vscode_ayristir(baslik: str) -> str | None:
    parcalar = [p.strip() for p in _AYIRICI.split(baslik.strip()) if p.strip()]
    if len(parcalar) < 2:
        return None
    if not _VSCODE_SONEKI.match(parcalar[-1]):
        return None

    govde = parcalar[:-1]
    if len(govde) >= 2:
        # "dosya - proje - Visual Studio Code" -> sondan ikinci parça proje/klasördür
        return _gecerli_proje_parcasi(govde[-1], tekil_dosya_ele=False)

    # "proje - Antigravity" veya "notlar.txt - Visual Studio Code" (2 parça)
    return _gecerli_proje_parcasi(govde[0], tekil_dosya_ele=True)


def _jetbrains_ayristir(baslik: str) -> str | None:
    temiz = baslik.strip()
    if not temiz:
        return None
    kucuk = temiz.lower()
    if kucuk.startswith("welcome to ") or kucuk in {"pycharm", "intellij idea", "clion", "webstorm", "goland", "rider"}:
        return None
    parcalar = [p.strip() for p in _AYIRICI.split(temiz) if p.strip()]
    if not parcalar:
        return None
    # "proje – dosya.py [modül]" -> ilk parça proje adıdır
    aday = re.sub(r"\s*\[[^\]]*\]\s*$", "", parcalar[0]).strip()
    return _gecerli_proje_parcasi(aday, tekil_dosya_ele=(len(parcalar) == 1))


def _visual_studio_ayristir(baslik: str) -> str | None:
    temiz = baslik.strip()
    if not temiz or temiz.lower() == "microsoft visual studio":
        return None
    govde = _VS_SONEKI.sub("", temiz).strip()
    if govde == temiz:
        return None
    govde = _VS_DURUM_EKI.sub("", govde).strip()
    return _gecerli_proje_parcasi(govde, tekil_dosya_ele=False)


def proje_ayristir(surec: str, baslik: str) -> str | None:
    """Desteklenen bir IDE/editör pencere başlığından proje/klasör adını çıkarır; yoksa None."""
    if not surec or not baslik:
        return None
    kucuk = surec.strip().lower()
    if kucuk in _VSCODE_SURECLERI:
        return _vscode_ayristir(baslik)
    if kucuk in _JETBRAINS_SURECLERI:
        return _jetbrains_ayristir(baslik)
    if kucuk == "devenv.exe":
        return _visual_studio_ayristir(baslik)
    return None
