"""Faz 2 (v0.9.0) testleri: Arkadaş ekleme/liste, profil ısı haritası & haftalık kıyas ve süreli odak yarışları."""

from datetime import date, datetime, timedelta, timezone
import io
import json
from pathlib import Path
import re
import tempfile
import unittest
import urllib.error
import urllib.parse

from fastapi.testclient import TestClient

from heatmap.bulut import (
    BulutHatasi,
    BulutIstemci,
    BulutSenkronlayici,
    BulutYetkiHatasi,
    YARIS_AKTIF_SENKRON_SN,
    arkadas_canli_durum_coz,
    gecmis_gunluk_ozetleri_hazirla,
    iso_zaman_coz,
    yaris_araligi_hesapla,
    yerel_arkadas_kodu_uret,
)
from heatmap.depo import Depo
from heatmap.gun import takvim_gunu
from heatmap.motor import Durum, KararMotoru
from heatmap.sinyal import DERS, Dedektor, Sinyal
from heatmap.takipci import Takipci
from heatmap.web.api import uygulama_olustur
from tests.yardimci import SABIT_SIMDI

BASLIK = {"X-Heatmap": "1"}
ORNEK_URL = "https://sosyaltest.supabase.co"
ORNEK_ANON = "sb_publishable_sosyal_test"

BEN_ID = "11111111-1111-1111-1111-111111111111"
ALI_ID = "22222222-2222-2222-2222-222222222222"
ZEYNEP_ID = "33333333-3333-3333-3333-333333333333"
YABANCI_ID = "44444444-4444-4444-4444-444444444444"
ISTEK_GELEN_ID = "aaaaaaaa-1111-2222-3333-444444444444"
ISTEK_YENI_ID = "bbbbbbbb-1111-2222-3333-444444444444"
YARIS_ID = "cccccccc-1111-2222-3333-444444444444"


class _JsonYanit:
    def __init__(self, veri):
        ham = b"" if veri is None else json.dumps(veri, ensure_ascii=False).encode("utf-8")
        self._tampon = io.BytesIO(ham)

    def read(self, boyut: int = -1) -> bytes:
        return self._tampon.read(boyut)

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class _SahteSosyalSupabase:
    """Faz 2 arkadaşlık, profil ısı haritası ve süreli yarış uçlarını bellekte taklit eder."""

    def __init__(self, simdi_iso: str):
        self.profiller = {
            BEN_ID: {
                "id": BEN_ID,
                "username": "mert",
                "display_name": "Mert",
                "friend_code": "MERT-4821",
                "role": "admin",
                "share_live_status": True,
                "current_activity": "Çalışıyor · Heatmap",
                "last_seen_at": simdi_iso,
            },
            ALI_ID: {
                "id": ALI_ID,
                "username": "ali",
                "display_name": "Ali",
                "friend_code": "ALI-3910",
                "role": "tester",
                "share_live_status": True,
                "current_activity": "Çalışıyor · Veri Yapıları",
                "last_seen_at": simdi_iso,
            },
            ZEYNEP_ID: {
                "id": ZEYNEP_ID,
                "username": "zeynep",
                "display_name": "Zeynep",
                "friend_code": "ZEYNEP-7712",
                "role": "user",
                "share_live_status": False,
                "current_activity": "Çalışıyor · Gizli Kalmalı",
                "last_seen_at": simdi_iso,
            },
            YABANCI_ID: {
                "id": YABANCI_ID,
                "username": "yabanci",
                "display_name": "Yabancı",
                "friend_code": "YABAN-1020",
                "role": "user",
                "share_live_status": True,
                "current_activity": "",
                "last_seen_at": simdi_iso,
            },
        }
        self.arkadasliklar = [
            {
                "id": "99999999-1111-2222-3333-444444444444",
                "requester_id": BEN_ID,
                "addressee_id": ALI_ID,
                "status": "accepted",
                "created_at": simdi_iso,
                "updated_at": simdi_iso,
            },
            {
                "id": ISTEK_GELEN_ID,
                "requester_id": ZEYNEP_ID,
                "addressee_id": BEN_ID,
                "status": "pending",
                "created_at": simdi_iso,
                "updated_at": simdi_iso,
            },
        ]
        self.gunluk_ozetler: dict[tuple[str, str], dict] = {}
        self.yarislar: dict[str, dict] = {}
        self.katilimcilar: dict[tuple[str, str], dict] = {}
        # Gelen her isteğin (yöntem, yol+sorgu, gövde) kaydı: testler neyin gönderildiğine bakar
        self.istekler: list[tuple[str, str, object]] = []
        self.yaris_adlari_rpc_hata_versin = False

    def profil_okunabilir_mi(self, uid: str) -> bool:
        """Yeni RLS kuralını taklit eder: profilin tamamını yalnızca ben ve KABUL EDİLMİŞ arkadaşlarım okur."""
        if uid == BEN_ID:
            return True
        return any(
            f["status"] == "accepted" and {f["requester_id"], f["addressee_id"]} == {BEN_ID, uid}
            for f in self.arkadasliklar
        )

    def gonderilen(self, yontem: str, yol_parcasi: str) -> list[tuple[str, object]]:
        """Belirtilen yönteme ve yol parçasına uyan isteklerin (yol+sorgu, gövde) listesi."""
        return [(y, g) for (m, y, g) in self.istekler if m == yontem and yol_parcasi in y]

    def ozet_ekle(self, uid: str, gun: date, sure_sn: int, seri: int = 1):
        self.gunluk_ozetler[(uid, gun.isoformat())] = {
            "user_id": uid,
            "day": gun.isoformat(),
            "total_seconds": sure_sn,
            "streak_days": seri,
            "project_breakdown_json": {"Veri Yapıları": sure_sn},
        }

    def __call__(self, istek, timeout=10):
        yontem = istek.get_method()
        tam_url = istek.full_url
        yol_ve_sorgu = tam_url[len(ORNEK_URL):]
        ayrisim = urllib.parse.urlsplit(yol_ve_sorgu)
        yol = ayrisim.path
        sorgu = urllib.parse.parse_qs(ayrisim.query)
        govde = json.loads(istek.data.decode("utf-8")) if istek.data else None
        self.istekler.append((yontem, urllib.parse.unquote(yol_ve_sorgu), govde))

        if yol == "/auth/v1/token":
            return _JsonYanit({
                "access_token": "sosyal_jeton",
                "refresh_token": "sosyal_yenileme",
                "expires_in": 3600,
                "user": {"id": BEN_ID, "email": "mert@ornek.com"},
            })

        if yol == "/rest/v1/profiles":
            if yontem == "GET":
                id_filtre = sorgu.get("id", [""])[0]
                if id_filtre.startswith("eq."):
                    aranan = id_filtre[3:]
                    p = self.profiller.get(aranan)
                    return _JsonYanit([dict(p)] if p else [])
                if id_filtre.startswith("in.(") and id_filtre.endswith(")"):
                    idler = id_filtre[4:-1].split(",")
                    return _JsonYanit([
                        dict(self.profiller[i]) for i in idler
                        if i in self.profiller and self.profil_okunabilir_mi(i)
                    ])
                return _JsonYanit(list(self.profiller.values()))
            if yontem == "PATCH":
                for k in ("display_name", "share_live_status", "current_activity", "last_seen_at"):
                    if isinstance(govde, dict) and k in govde:
                        self.profiller[BEN_ID][k] = govde[k]
                return _JsonYanit([dict(self.profiller[BEN_ID])])

        if yol == "/rest/v1/daily_summaries":
            if yontem == "POST":
                satirlar = govde if isinstance(govde, list) else [govde]
                for s in satirlar:
                    self.gunluk_ozetler[(s["user_id"], s["day"])] = dict(s)
                return _JsonYanit(None)
            if yontem == "GET":
                uid_filtre = sorgu.get("user_id", [""])[0]
                day_filtre = sorgu.get("day", [""])[0]
                sonuc = []
                for (uid, gun_str), kayit in self.gunluk_ozetler.items():
                    if uid_filtre.startswith("eq.") and uid != uid_filtre[3:]:
                        continue
                    if uid_filtre.startswith("in.(") and uid not in uid_filtre[4:-1].split(","):
                        continue
                    if day_filtre.startswith("eq.") and gun_str != day_filtre[3:]:
                        continue
                    sonuc.append(dict(kayit))
                sonuc.sort(key=lambda x: x["day"])
                return _JsonYanit(sonuc)

        if yol == "/rest/v1/friendships":
            if yontem == "GET":
                durum_filtre = sorgu.get("status", [""])[0]
                or_filtre = sorgu.get("or", [""])[0]
                sonuc = []
                for f in self.arkadasliklar:
                    if durum_filtre == "eq.accepted" and f["status"] != "accepted":
                        continue
                    if YABANCI_ID in or_filtre and YABANCI_ID not in (f["requester_id"], f["addressee_id"]):
                        continue
                    sonuc.append(dict(f))
                return _JsonYanit(sonuc)
            if yontem == "PATCH":
                istek_id = sorgu.get("id", [""])[0].replace("eq.", "")
                for f in self.arkadasliklar:
                    if f["id"] == istek_id:
                        f["status"] = govde["status"]
                        return _JsonYanit([dict(f)])
                return _JsonYanit([])
            if yontem == "DELETE":
                istek_id = sorgu.get("id", [""])[0].replace("eq.", "")
                or_filtre = sorgu.get("or", [""])[0]
                if istek_id:
                    self.arkadasliklar = [f for f in self.arkadasliklar if f["id"] != istek_id]
                else:
                    self.arkadasliklar = [
                        f for f in self.arkadasliklar
                        if not (f["requester_id"] in or_filtre and f["addressee_id"] in or_filtre)
                    ]
                return _JsonYanit(None)

        if yol == "/rest/v1/rpc/arkadas_istegi_gonder":
            kod = govde["girilen_kod"].strip().upper()
            hedef = next((p for p in self.profiller.values() if p["friend_code"].upper() == kod), None)
            if hedef is None:
                raise AssertionError("Bilinmeyen kod testi beklenmiyordu")
            yeni = {
                "id": ISTEK_YENI_ID,
                "requester_id": BEN_ID,
                "addressee_id": hedef["id"],
                "status": "pending",
                "created_at": "2026-12-07T23:00:00Z",
                "updated_at": "2026-12-07T23:00:00Z",
            }
            self.arkadasliklar.append(yeni)
            return _JsonYanit({
                "id": ISTEK_YENI_ID,
                "durum": "pending",
                "otomatik_kabul": False,
                "kullanici": {
                    "id": hedef["id"],
                    "username": hedef["username"],
                    "display_name": hedef["display_name"],
                    "friend_code": hedef["friend_code"],
                },
            })

        if yol == "/rest/v1/competitions":
            if yontem == "POST":
                yeni = {
                    "id": YARIS_ID,
                    "creator_id": govde["creator_id"],
                    "title": govde["title"],
                    "duration_preset": govde["duration_preset"],
                    "invite_code": govde["invite_code"],
                    "starts_at": govde["starts_at"],
                    "ends_at": govde["ends_at"],
                    "status": "active",
                    "winner_user_id": None,
                    "summary_json": {},
                    "created_at": govde["starts_at"],
                }
                self.yarislar[YARIS_ID] = yeni
                return _JsonYanit([dict(yeni)])
            if yontem == "GET":
                # İstemci artık katılımcı profillerini sorguya gömmüyor; gömerse test yakalasın
                if "profiles(" in sorgu.get("select", [""])[0]:
                    raise AssertionError("Yarış sorgusu profilleri gömmemeli (adlar RPC'den gelir)")
                sonuc = []
                for yid, y in self.yarislar.items():
                    kat_listesi = [dict(kat) for (cid, _uid), kat in self.katilimcilar.items() if cid == yid]
                    sonuc.append({**y, "competition_participants": kat_listesi})
                return _JsonYanit(sonuc)

        if yol == "/rest/v1/rpc/yaris_katilimci_adlari":
            if self.yaris_adlari_rpc_hata_versin:
                raise urllib.error.HTTPError(istek.full_url, 404, "Not Found", {}, io.BytesIO(b"{}"))
            istenen = set(govde["yaris_idler"])
            return _JsonYanit([
                {
                    "competition_id": cid,
                    "user_id": uid,
                    "username": self.profiller[uid]["username"],
                    "display_name": self.profiller[uid]["display_name"],
                }
                for (cid, uid) in self.katilimcilar
                if cid in istenen and uid in self.profiller
            ])

        if yol == "/rest/v1/rpc/bekleyen_istek_profilleri":
            sonuc = []
            for f in self.arkadasliklar:
                if f["status"] != "pending" or BEN_ID not in (f["requester_id"], f["addressee_id"]):
                    continue
                diger = f["addressee_id"] if f["requester_id"] == BEN_ID else f["requester_id"]
                p = self.profiller[diger]
                # Gerçek RPC gibi YALNIZCA ad alanları döner
                sonuc.append({"id": diger, "username": p["username"], "display_name": p["display_name"]})
            return _JsonYanit(sonuc)

        if yol == "/rest/v1/competition_participants":
            if yontem == "POST":
                anahtar = (govde["competition_id"], govde["user_id"])
                self.katilimcilar[anahtar] = {
                    "competition_id": govde["competition_id"],
                    "user_id": govde["user_id"],
                    "focused_seconds": govde.get("focused_seconds", 0),
                    "session_count": govde.get("session_count", 0),
                    "joined_at": "2026-12-07T20:00:00Z",
                    "updated_at": "2026-12-07T20:00:00Z",
                }
                return _JsonYanit(None)
            if yontem == "PATCH":
                cid = sorgu["competition_id"][0].replace("eq.", "")
                uid = sorgu["user_id"][0].replace("eq.", "")
                kayit = self.katilimcilar[(cid, uid)]
                kayit["focused_seconds"] = govde["focused_seconds"]
                kayit["session_count"] = govde["session_count"]
                return _JsonYanit(None)

        if yol == "/rest/v1/rpc/yarisa_katil":
            kod = govde["girilen_kod"].strip().upper()
            yaris = next((y for y in self.yarislar.values() if y["invite_code"].upper() == kod), None)
            self.katilimcilar.setdefault((yaris["id"], BEN_ID), {
                "competition_id": yaris["id"],
                "user_id": BEN_ID,
                "focused_seconds": 0,
                "session_count": 0,
                "joined_at": "2026-12-07T20:05:00Z",
                "updated_at": "2026-12-07T20:05:00Z",
            })
            return _JsonYanit(dict(yaris))

        if yol == "/rest/v1/rpc/yarisi_sonuclandir":
            yid = govde["hedef_yaris_id"]
            yaris = self.yarislar[yid]
            adaylar = [
                (kat["focused_seconds"], uid, kat["session_count"])
                for (cid, uid), kat in self.katilimcilar.items()
                if cid == yid
            ]
            adaylar.sort(reverse=True)
            en_yuksek, kazanan_uid, _ = adaylar[0]
            kazanan_p = self.profiller[kazanan_uid]
            siralama = [
                {
                    "sira": idx + 1,
                    "user_id": uid,
                    "username": self.profiller[uid]["username"],
                    "display_name": self.profiller[uid]["display_name"],
                    "focused_seconds": sn,
                    "session_count": adet,
                }
                for idx, (sn, uid, adet) in enumerate(adaylar)
            ]
            ozet = {
                "toplam_odak_sn": sum(a[0] for a in adaylar),
                "katilimci_sayisi": len(adaylar),
                "kazanan_id": kazanan_uid,
                "kazanan_username": kazanan_p["username"],
                "kazanan_display_name": kazanan_p["display_name"],
                "kazanan_odak_sn": en_yuksek,
                "berabere": False,
                "siralama": siralama,
            }
            yaris["status"] = "completed"
            yaris["winner_user_id"] = kazanan_uid
            yaris["summary_json"] = ozet
            return _JsonYanit(ozet)

        raise AssertionError(f"Beklenmeyen istek: {yontem} {yol_ve_sorgu}")


class SosyalVeYarisTesti(unittest.TestCase):
    def setUp(self):
        self.gecici = tempfile.TemporaryDirectory()
        self.kok = Path(self.gecici.name)
        self.simdi = SABIT_SIMDI   # Gerçek saate bakılmaz: test günün hangi saatinde çalışırsa çalışsın aynı
        self.depo = Depo(self.kok / "sosyal.db", saat=lambda: self.simdi)
        self.bugun = takvim_gunu(self.simdi)
        simdi_iso = datetime.fromtimestamp(self.simdi, tz=timezone.utc).isoformat(timespec="seconds")
        self.sahte = _SahteSosyalSupabase(simdi_iso=simdi_iso)
        self.bulut = BulutIstemci(
            ORNEK_URL,
            ORNEK_ANON,
            self.kok / "oturum.json",
            http_acici=self.sahte,
            saat_kaynagi=lambda: self.simdi,
        )
        self.bulut.giris_yap("mert@ornek.com", "123456")

    def tearDown(self):
        self.gecici.cleanup()

    def test_arkadas_kodu_bicimi_ve_canli_durum_gizliligi(self):
        kod = yerel_arkadas_kodu_uret("mert_cs")
        self.assertRegex(kod, r"^MERTCS-\d{4}$")

        # Gizlilik kapalıysa current_activity ve last_seen_at kesinlikle gizlenmeli
        gizli = arkadas_canli_durum_coz(
            {
                "share_live_status": False,
                "current_activity": "Çalışıyor · Çok Gizli",
                "last_seen_at": datetime.fromtimestamp(self.simdi, tz=timezone.utc).isoformat(),
            },
            simdi_epoch=self.simdi,
        )
        self.assertFalse(gizli["paylasiliyor"])
        self.assertFalse(gizli["calisiyor"])
        self.assertEqual(gizli["etiket"], "Canlı durum gizli")

        # Gizlilik açıksa ve aktif çalışıyorsa
        aktif = arkadas_canli_durum_coz(
            {
                "share_live_status": True,
                "current_activity": "Çalışıyor · Algoritmalar",
                "last_seen_at": datetime.fromtimestamp(self.simdi - 45, tz=timezone.utc).isoformat(),
            },
            simdi_epoch=self.simdi,
        )
        self.assertTrue(aktif["calisiyor"])
        self.assertEqual(aktif["etiket"], "Şu an çalışıyor · Algoritmalar")

        # Gizlilik açık ama 25 dk önce görülmüşse 'Son görülme 25 dk önce' olmalı
        gecmis = arkadas_canli_durum_coz(
            {
                "share_live_status": True,
                "current_activity": "Çalışıyor · Algoritmalar",
                "last_seen_at": datetime.fromtimestamp(self.simdi - 25 * 60, tz=timezone.utc).isoformat(),
            },
            simdi_epoch=self.simdi,
        )
        self.assertFalse(gecmis["calisiyor"])
        self.assertEqual(gecmis["etiket"], "Son görülme 25 dk önce")

    def test_yillik_gecmis_ozet_hazirlama_ve_gizlilik(self):
        gizli_sekme = "GIZLI_SEKME_ADI_999"
        gizli_url = "ozel.ornek.org"
        dun = self.bugun - timedelta(days=1)
        for gun in (dun, self.bugun):
            bas = datetime.combine(gun, datetime.min.time()).timestamp() + 3600
            oid = self.depo.oturum_baslat(
                Durum(DERS, "brave.exe", "baslik", "", "brave.exe", gizli_sekme, gizli_url, proje="Ağlar"),
                bas,
            )
            self.depo.oturum_bitisini_guncelle(oid, bas + 7200)

        ozetler = gecmis_gunluk_ozetleri_hazirla(self.depo, hedef_sn=7200, bugun=self.bugun)
        self.assertEqual(len(ozetler), 2)
        self.assertEqual(ozetler[-1]["streak_days"], 2)
        self.assertEqual(ozetler[-1]["project_breakdown_json"], {"Ağlar": 7200})
        ham = json.dumps(ozetler, ensure_ascii=False)
        self.assertNotIn(gizli_sekme, ham)
        self.assertNotIn(gizli_url, ham)

    def test_arkadas_listesi_kabul_ekleme_ve_profil_isi_haritasi(self):
        # Ali için son 3 güne çalışma özeti ekle; kendi yerel depomuza da bugünkü oturumu ekle
        for fark, sn in ((2, 5400), (1, 7200), (0, 9000)):
            self.sahte.ozet_ekle(ALI_ID, self.bugun - timedelta(days=fark), sn, seri=3 - fark if fark == 2 else 3)

        bas = datetime.combine(self.bugun, datetime.min.time()).timestamp() + 7200
        oid = self.depo.oturum_baslat(Durum(DERS, "Code.exe", "pencere", "", "Code.exe", "main.py"), bas)
        self.depo.oturum_bitisini_guncelle(oid, bas + 3600)

        liste = self.bulut.arkadas_listesi_getir(simdi=self.simdi, bugun=self.bugun)
        self.assertEqual(liste["arkadas_kodum"], "MERT-4821")
        self.assertEqual(len(liste["arkadaslar"]), 1)
        self.assertEqual(liste["arkadaslar"][0]["username"], "ali")
        self.assertTrue(liste["arkadaslar"][0]["canli_durum"]["calisiyor"])
        self.assertEqual(liste["arkadaslar"][0]["bugun_sn"], 9000)
        self.assertEqual(len(liste["gelen_istekler"]), 1)
        self.assertEqual(liste["gelen_istekler"][0]["username"], "zeynep")
        self.assertEqual(liste["gelen_istekler"][0]["display_name"], "Zeynep")
        # Bekleyen istekteki kişinin profil satırı istenmez; adı yalnızca ad döndüren RPC'den gelir
        self.assertEqual(liste["gelen_istekler"][0]["friend_code"], "")
        for yol, _ in self.sahte.gonderilen("GET", "/rest/v1/profiles?"):
            self.assertNotIn(ZEYNEP_ID, yol)
        self.assertEqual(len(self.sahte.gonderilen("POST", "/rest/v1/rpc/bekleyen_istek_profilleri")), 1)

        # Gelen isteği (Zeynep) kabul et -> Zeynep'in share_live_status=False olduğu için durumu gizli görünmeli
        self.bulut.arkadas_istegi_yanitla(ISTEK_GELEN_ID, kabul=True)
        liste2 = self.bulut.arkadas_listesi_getir(simdi=self.simdi, bugun=self.bugun)
        self.assertEqual(len(liste2["arkadaslar"]), 2)
        zeynep_satir = next(a for a in liste2["arkadaslar"] if a["id"] == ZEYNEP_ID)
        self.assertEqual(zeynep_satir["canli_durum"]["etiket"], "Canlı durum gizli")

        # Arkadaş olmayan yabancı profil reddedilmeli
        with self.assertRaises(BulutYetkiHatasi):
            self.bulut.arkadas_profil_detayi(YABANCI_ID, self.depo, hedef_sn=7200, bugun=self.bugun, simdi=self.simdi)

        # Ali'nin profil kartı: 53 haftalık ısı haritası (53 * 7 = 371 hücre), seri ve Sen vs Ali haftalık kıyası
        profil = self.bulut.arkadas_profil_detayi(ALI_ID, self.depo, hedef_sn=7200, bugun=self.bugun, simdi=self.simdi)
        self.assertEqual(len(profil["isi_haritasi"]["gunler"]), 53 * 7)
        self.assertEqual(profil["isi_haritasi"]["aktif_gun"], 3)
        self.assertGreaterEqual(profil["seri"]["mevcut_seri"], 3)
        self.assertEqual(len(profil["haftalik_kiyas"]["gunler"]), 7)
        self.assertEqual(profil["haftalik_kiyas"]["sen_toplam_sn"], 3600)
        self.assertGreaterEqual(profil["haftalik_kiyas"]["arkadas_toplam_sn"], 9000)

        # Kodla yeni arkadaşlık isteği gönderme
        istek_sonuc = self.bulut.arkadas_istegi_gonder("yaban-1020")
        self.assertTrue(istek_sonuc["tamam"])
        liste3 = self.bulut.arkadas_listesi_getir(simdi=self.simdi, bugun=self.bugun)
        self.assertEqual(len(liste3["giden_istekler"]), 1)
        self.assertEqual(liste3["giden_istekler"][0]["display_name"], "Yabancı")

    def test_istek_kabulu_yalnizca_durum_alanini_gonderir(self):
        self.bulut.arkadas_istegi_yanitla(ISTEK_GELEN_ID, kabul=True)
        patchler = self.sahte.gonderilen("PATCH", "/rest/v1/friendships?")
        self.assertEqual(len(patchler), 1)
        # Sütun yetkisi yalnızca `status` için; istemci başka alan göndermemeli
        self.assertEqual(patchler[0][1], {"status": "accepted"})
        self.assertIn(f"addressee_id=eq.{BEN_ID}", patchler[0][0])

    def test_bekleyen_istek_adlari_rpc_hata_verirse_liste_yine_gelir(self):
        asil = self.sahte.__call__

        def hatali(istek, timeout=10):
            if "/rpc/bekleyen_istek_profilleri" in istek.full_url:
                raise urllib.error.HTTPError(istek.full_url, 404, "Not Found", {}, io.BytesIO(b"{}"))
            return asil(istek, timeout)

        self.bulut._http_acici = hatali
        liste = self.bulut.arkadas_listesi_getir(simdi=self.simdi, bugun=self.bugun)
        self.assertEqual(len(liste["gelen_istekler"]), 1)
        self.assertEqual(liste["gelen_istekler"][0]["display_name"], "Kullanıcı")
        self.assertEqual(liste["arkadaslar"][0]["username"], "ali")

    def test_canli_paylasim_kapaliyken_son_gorulme_gonderilmez(self):
        ozet = {"day": self.bugun.isoformat(), "total_seconds": 600, "project_breakdown_json": {}, "streak_days": 1}

        # Paylaşım açık (sahte profilde share_live_status=True): son görülme gönderilir
        self.bulut.gunluk_ozet_esitle(ozet, canli_aktivite="Çalışıyor", simdi=self.simdi)
        son = self.sahte.gonderilen("PATCH", "/rest/v1/profiles?")[-1][1]
        self.assertIn("last_seen_at", son)

        # Paylaşım kapatılınca: ne profil güncellemesinde ne de sonraki eşitlemelerde son görülme gider
        self.bulut.profil_guncelle(canli_durum_paylas=False)
        self.bulut.gunluk_ozet_esitle(ozet, canli_aktivite="", simdi=self.simdi)
        son = self.sahte.gonderilen("PATCH", "/rest/v1/profiles?")[-1][1]
        self.assertNotIn("last_seen_at", son)
        self.assertEqual(son["current_activity"], "")

        # Tercih çağrıda açıkça kapalı verilirse de gönderilmez
        self.bulut.gunluk_ozet_esitle(ozet, paylas_acik=False, simdi=self.simdi)
        son = self.sahte.gonderilen("PATCH", "/rest/v1/profiles?")[-1][1]
        self.assertNotIn("last_seen_at", son)
        self.assertIs(son["share_live_status"], False)

        # Profil bilinmiyorsa (ilk eşitleme) paylaşım kapalı sayılır
        self.bulut._profil = None
        self.sahte.profiller[BEN_ID]["share_live_status"] = False
        self.bulut.gunluk_ozet_esitle(ozet, simdi=self.simdi)
        son = self.sahte.gonderilen("PATCH", "/rest/v1/profiles?")[-1][1]
        self.assertNotIn("last_seen_at", son)

    def test_sureli_odak_yarisi_kur_canli_skor_ve_sonuc_karti(self):
        # 4 yarış süresi seçeneğinin tamamı geçerli aralık üretmeli
        for secim in ("1h", "2h", "today", "week"):
            bas_dt, bit_dt = yaris_araligi_hesapla(secim, self.simdi)
            self.assertGreater(bit_dt, bas_dt)

        # Yarış başlamadan ÖNCE yapılmış sabah çalışması 1 saatlik yeni düelloya sayılmamalı!
        sabah_bas = self.simdi - 7200
        oid_sabah = self.depo.oturum_baslat(Durum(DERS, "Code.exe", "pencere", "", "Code.exe", "sabah.py"), sabah_bas)
        self.depo.oturum_bitisini_guncelle(oid_sabah, sabah_bas + 3600)

        class _CanliDedektor(Dedektor):
            ad = "pencere"

            def oku(self, onceki):
                return Sinyal("pencere", DERS, "", {"uygulama": "Code.exe"})

        ayarlar = {"genel": {"tarama_araligi_sn": 1}, "hedef": {"gunluk_dk": 120}, "bulut": {"senkron_araligi_dk": 5}}
        takipci = Takipci(ayarlar, self.depo, [_CanliDedektor()], KararMotoru(baslatma_sn=0, durdurma_sn=15))
        senkron = BulutSenkronlayici(self.bulut, self.depo, takipci, lambda: ayarlar, saat=lambda: self.simdi)
        self.assertEqual(senkron._aralik_sn(), 300.0)

        app = uygulama_olustur(takipci, self.depo, ayarlar, bulut_istemci=self.bulut, bulut_senkron=senkron)
        istemci = TestClient(app, base_url="http://127.0.0.1")
        try:
            # CSRF koruması kontrolü
            self.assertEqual(istemci.post("/api/sosyal/yarislar", json={"baslik": "Düello"}).status_code, 403)

            # 1 saatlik yeni yarış kur
            kur = istemci.post(
                "/api/sosyal/yarislar",
                json={"baslik": "Algoritma Düellosu", "sure_secimi": "1h"},
                headers=BASLIK,
            )
            self.assertEqual(kur.status_code, 200, kur.text)
            kur_veri = kur.json()
            davet_kodu = kur_veri["yaris"]["invite_code"]
            self.assertTrue(davet_kodu.startswith("ODAK-"))
            # Aktif yarış varken arka plan senkron aralığı 75 saniyeye (1-2 dk) inmeli!
            self.assertEqual(senkron._aralik_sn(), YARIS_AKTIF_SENKRON_SN)
            # Sabah oturumu bu 1 saatlik yarışa dahil edilmemiş olmalı (0 sn)
            self.assertEqual(kur_veri["aktif_yarislar"][0]["katilimcilar"][0]["focused_seconds"], 0)
            # Kurucu kendini düz INSERT ile ekler (upsert kimlik sütunlarında UPDATE yetkisi isterdi)
            kurucu_ekleme = self.sahte.gonderilen("POST", "/rest/v1/competition_participants")
            self.assertEqual(len(kurucu_ekleme), 1)
            self.assertNotIn("on_conflict", kurucu_ekleme[0][0])
            # Katılımcı adları ad döndüren RPC'den gelir
            self.assertEqual(kur_veri["aktif_yarislar"][0]["katilimcilar"][0]["display_name"], "Mert")
            self.assertTrue(self.sahte.gonderilen("POST", "/rest/v1/rpc/yaris_katilimci_adlari"))

            # Ali de yarışa katılsın ve 25 dakika (1500 sn) odaklanmış olsun
            self.sahte.katilimcilar[(YARIS_ID, ALI_ID)] = {
                "competition_id": YARIS_ID,
                "user_id": ALI_ID,
                "focused_seconds": 1500,
                "session_count": 1,
                "joined_at": "2026-12-07T20:01:00Z",
                "updated_at": "2026-12-07T20:25:00Z",
            }

            # Mert yarış aralığı içinde 40 dakika (2400 sn) çalışsın
            yaris_bas = iso_zaman_coz(kur_veri["yaris"]["starts_at"])
            oid_yaris = self.depo.oturum_baslat(
                Durum(DERS, "Code.exe", "pencere", "", "Code.exe", "duello.py"),
                yaris_bas + 10,
            )
            self.depo.oturum_bitisini_guncelle(oid_yaris, yaris_bas + 2410)
            self.simdi = yaris_bas + 2500

            canli = self.bulut.yarislari_listele_ve_guncelle(
                aralik_hesaplayici=lambda b, s: takipci.aralik_ders_ozeti(b, s, simdi=self.simdi),
                simdi=self.simdi,
            )
            aktif = canli["aktif_yarislar"][0]
            self.assertEqual(aktif["katilimcilar"][0]["username"], "mert")
            self.assertEqual(aktif["katilimcilar"][0]["focused_seconds"], 2400)
            self.assertEqual(aktif["katilimcilar"][1]["username"], "ali")
            self.assertEqual(aktif["katilimcilar"][1]["focused_seconds"], 1500)

            # Yarış süresi dolduğunda otomatik sonuçlandırılıp kazanan ve özet sonuç kartı saklanmalı!
            self.simdi = yaris_bas + 3700
            bitmis = self.bulut.yarislari_listele_ve_guncelle(
                aralik_hesaplayici=lambda b, s: takipci.aralik_ders_ozeti(b, s, simdi=self.simdi),
                simdi=self.simdi,
            )
            self.assertEqual(len(bitmis["aktif_yarislar"]), 0)
            self.assertEqual(len(bitmis["tamamlanan_yarislar"]), 1)
            sonuc_karti = bitmis["tamamlanan_yarislar"][0]["ozet"]
            self.assertEqual(sonuc_karti["kazanan_username"], "mert")
            self.assertEqual(sonuc_karti["kazanan_odak_sn"], 2400)
            self.assertEqual(sonuc_karti["toplam_odak_sn"], 3900)
            # Skor güncellemesi yalnızca iki skor alanını gönderir
            for _yol, govde in self.sahte.gonderilen("PATCH", "/rest/v1/competition_participants?"):
                self.assertEqual(set(govde), {"focused_seconds", "session_count"})
        finally:
            istemci.close()

    def test_yaris_adlari_rpc_hata_verirse_siralama_yine_gelir(self):
        self.bulut.yaris_kur("Hızlı Düello", "1h", simdi=self.simdi)
        self.sahte.katilimcilar[(YARIS_ID, ALI_ID)] = {
            "competition_id": YARIS_ID, "user_id": ALI_ID, "focused_seconds": 900, "session_count": 1,
            "joined_at": "2026-12-07T20:01:00Z", "updated_at": "2026-12-07T20:15:00Z",
        }
        self.sahte.yaris_adlari_rpc_hata_versin = True
        veri = self.bulut.yarislari_listele_ve_guncelle(simdi=self.simdi + 60)
        katilimcilar = veri["aktif_yarislar"][0]["katilimcilar"]
        self.assertEqual([k["focused_seconds"] for k in katilimcilar], [900, 0])
        self.assertEqual({k["display_name"] for k in katilimcilar}, {"Kullanıcı"})
        self.assertTrue(katilimcilar[1]["ben_mi"])

    def test_sosyal_arayuz_kimlikleri_ve_guvenlik(self):
        statik = Path(__file__).resolve().parent.parent / "heatmap" / "web" / "static"
        html = (statik / "index.html").read_text(encoding="utf-8")
        js = (statik / "uygulama.js").read_text(encoding="utf-8")
        for kimlik in (
            "menu-sosyal",
            "sayfa-sosyal",
            "sosyal-kendi-kodum",
            "arkadas-ekle-form",
            "arkadas-profil-karti",
            "vs-gunluk-cubuklar",
            "arkadas-isi-izgara",
            "yaris-kur-form",
            "yaris-katil-form",
            "aktif-yarislar",
            "tamamlanan-yarislar",
        ):
            self.assertIn(f'id="{kimlik}"', html)

        js_yorumsuz = re.sub(r"//.*|/\*[\s\S]*?\*/", "", js)
        self.assertNotIn("innerHTML", js_yorumsuz)
        self.assertNotIn("outerHTML", js_yorumsuz)
        self.assertNotIn("insertAdjacentHTML", js_yorumsuz)


# ----------------------------------------------------------------------------------------------
#  TEST_PLANI.md: yarış sonuçlandırma toleransı (T-Y1), bozuk sunucu sayıları (T-H3),
#  yarış aralığı kuralları (T-Y2) ve iki adımlı yarış kurulumu (T-Y3)
# ----------------------------------------------------------------------------------------------
class SosyalKenarDurumTesti(unittest.TestCase):
    def setUp(self):
        self.gecici = tempfile.TemporaryDirectory()
        self.addCleanup(self.gecici.cleanup)
        self.kok = Path(self.gecici.name)
        self.simdi = SABIT_SIMDI
        self.depo = Depo(self.kok / "sosyal.db", saat=lambda: self.simdi)
        self.bugun = takvim_gunu(self.simdi)
        self.simdi_iso = datetime.fromtimestamp(self.simdi, tz=timezone.utc).isoformat(timespec="seconds")
        self.sahte = _SahteSosyalSupabase(simdi_iso=self.simdi_iso)
        self.bulut = BulutIstemci(ORNEK_URL, ORNEK_ANON, self.kok / "oturum.json", http_acici=self.sahte,
                                  saat_kaynagi=lambda: self.simdi)
        self.bulut.giris_yap("mert@ornek.com", "123456")

    def _yaris_ekle(self, bitis_farki_sn: float, durum: str = "active", katilimcilar=((BEN_ID, 600),)):
        """Fake sunucuya, `simdi + bitis_farki_sn` anında biten bir yarış (ve katılımcılarını) ekler."""
        bit = datetime.fromtimestamp(self.simdi + bitis_farki_sn, tz=timezone.utc).isoformat(timespec="seconds")
        bas = datetime.fromtimestamp(self.simdi - 3600, tz=timezone.utc).isoformat(timespec="seconds")
        self.sahte.yarislar[YARIS_ID] = {
            "id": YARIS_ID, "creator_id": BEN_ID, "title": "Deneme", "duration_preset": "1h",
            "invite_code": "ODAK-TEST1", "starts_at": bas, "ends_at": bit, "status": durum,
            "winner_user_id": None, "summary_json": {}, "created_at": bas,
        }
        for uid, sn in katilimcilar:
            self.sahte.katilimcilar[(YARIS_ID, uid)] = {
                "competition_id": YARIS_ID, "user_id": uid, "focused_seconds": sn, "session_count": 1,
                "joined_at": bas, "updated_at": bas,
            }

    # --- T-Y1: sonuçlandırma toleransı --------------------------------------------------------
    @unittest.expectedFailure   # O2: bitişten 5 sn sonra bile RPC çağrılıyor (saat farkı toleransı yok)
    def test_yaris_bitisinden_hemen_sonra_sonuclandirilmaz(self):
        self._yaris_ekle(bitis_farki_sn=-5)
        self.bulut.yarislari_listele_ve_guncelle(simdi=self.simdi)
        self.assertEqual(self.sahte.gonderilen("POST", "/rpc/yarisi_sonuclandir"), [])

    def test_yaris_bitisinden_10_dk_sonra_sonuclandirilir(self):
        self._yaris_ekle(bitis_farki_sn=-600)
        veri = self.bulut.yarislari_listele_ve_guncelle(simdi=self.simdi)
        self.assertEqual(len(self.sahte.gonderilen("POST", "/rpc/yarisi_sonuclandir")), 1)
        self.assertEqual(self.sahte.yarislar[YARIS_ID]["status"], "completed")
        self.assertEqual([y["status"] for y in veri["tamamlanan_yarislar"]], ["completed"])
        self.assertEqual(veri["aktif_yarislar"], [])

    def test_suren_yaris_sonuclandirilmaz(self):
        self._yaris_ekle(bitis_farki_sn=1800)
        veri = self.bulut.yarislari_listele_ve_guncelle(simdi=self.simdi)
        self.assertEqual(self.sahte.gonderilen("POST", "/rpc/yarisi_sonuclandir"), [])
        self.assertEqual(len(veri["aktif_yarislar"]), 1)
        self.assertEqual(veri["aktif_yarislar"][0]["kalan_sn"], 1800)

    def test_aktif_yaris_gorulunce_senkron_araligi_75_sn_veya_altina_iner(self):
        self._yaris_ekle(bitis_farki_sn=1800)
        ayarlar = {"genel": {"tarama_araligi_sn": 1}, "hedef": {"gunluk_dk": 120}, "bulut": {"senkron_araligi_dk": 5}}
        takipci = Takipci(ayarlar, self.depo, [], KararMotoru(5, 15))
        senkron = BulutSenkronlayici(self.bulut, self.depo, takipci, lambda: ayarlar, saat=lambda: self.simdi)
        self.assertEqual(senkron._aralik_sn(), 300.0)   # Açılışta: aktif yarış henüz bilinmiyor
        senkron.simdi_esitle()
        self.assertLessEqual(senkron._aralik_sn(), 75)

    # --- T-H3: sunucudan gelen bozuk sayılar ---------------------------------------------------
    BOZUK_DEGERLER = ("abc", None, -5, 999_999)

    def _arkadas_ozetlerini_boz(self):
        for fark, bozuk in enumerate(self.BOZUK_DEGERLER):
            self.sahte.ozet_ekle(ALI_ID, self.bugun - timedelta(days=fark), 0)
            self.sahte.gunluk_ozetler[(ALI_ID, (self.bugun - timedelta(days=fark)).isoformat())]["total_seconds"] = bozuk

    @unittest.expectedFailure   # "abc" -> ValueError (API 400); 999999 de 86400'e kırpılmıyor
    def test_bozuk_arkadas_ozeti_listeyi_cokertmez_ve_kirpilir(self):
        self.sahte.ozet_ekle(ALI_ID, self.bugun, 0)
        for bozuk, beklenen in (("abc", 0), (None, 0), (-5, 0), (999_999, 86_400)):
            with self.subTest(bozuk=bozuk):
                self.sahte.gunluk_ozetler[(ALI_ID, self.bugun.isoformat())]["total_seconds"] = bozuk
                liste = self.bulut.arkadas_listesi_getir(simdi=self.simdi, bugun=self.bugun)
                self.assertEqual(liste["arkadaslar"][0]["bugun_sn"], beklenen)

    @unittest.expectedFailure   # Isı haritası "abc" ile çöküyor; negatif/aşırı değerler kırpılmıyor
    def test_bozuk_arkadas_gunleri_profil_detayini_cokertmez_ve_kirpilir(self):
        self._arkadas_ozetlerini_boz()
        profil = self.bulut.arkadas_profil_detayi(ALI_ID, self.depo, hedef_sn=7200, bugun=self.bugun, simdi=self.simdi)
        for gun in profil["isi_haritasi"]["gunler"]:
            self.assertTrue(0 <= gun["ders_sn"] <= 86_400, gun)
        for gun in profil["haftalik_kiyas"]["gunler"]:
            self.assertTrue(0 <= gun["arkadas_sn"] <= 86_400, gun)

    @unittest.expectedFailure   # focused_seconds "x" -> ValueError
    def test_bozuk_yaris_skoru_listeyi_cokertmez(self):
        self._yaris_ekle(bitis_farki_sn=1800, katilimcilar=((BEN_ID, 600), (ALI_ID, "x")))
        veri = self.bulut.yarislari_listele_ve_guncelle(simdi=self.simdi)
        skorlar = {k["username"]: k["focused_seconds"] for k in veri["aktif_yarislar"][0]["katilimcilar"]}
        self.assertEqual(skorlar["ali"], 0)   # Bozuk değer 0 sayılır; yarışın geri kalanı görünür
        self.assertEqual(skorlar["mert"], 600)

    # --- T-Y3: iki adımlı yarış kurulumu ------------------------------------------------------
    def _katilimci_ekleme_500(self):
        asil = self.sahte

        def http(istek, timeout=10):
            if istek.get_method() == "POST" and istek.full_url.startswith(f"{ORNEK_URL}/rest/v1/competition_participants"):
                raise urllib.error.HTTPError(istek.full_url, 500, "Server Error", {}, io.BytesIO(b"{}"))
            return asil(istek, timeout)

        self.bulut._http_acici = http

    def test_yaris_kur_ikinci_adimda_hata_verirse_hata_firlatir(self):
        # BELGELENEN davranış: kurucu eklenemezse BulutHatasi yükselir (kullanıcı hatayı görür).
        self._katilimci_ekleme_500()
        with self.assertRaises(BulutHatasi):
            self.bulut.yaris_kur("Düello", "1h", simdi=self.simdi)

    @unittest.expectedFailure   # Bugün: yarış satırı kalıyor ve kurucu katılımcı değil ("sahipsiz yarış")
    def test_yaris_kur_ikinci_adimda_hata_verirse_sahipsiz_yaris_kalmaz(self):
        self._katilimci_ekleme_500()
        with self.assertRaises(BulutHatasi):
            self.bulut.yaris_kur("Düello", "1h", simdi=self.simdi)
        geri_alindi = YARIS_ID not in self.sahte.yarislar
        kurucu_ekli = (YARIS_ID, BEN_ID) in self.sahte.katilimcilar
        self.assertTrue(geri_alindi or kurucu_ekli, "Yarış kaldı ama kurucu katılımcı değil")


class YarisAraligiKurallariTesti(unittest.TestCase):
    """T-Y2: yaris_araligi_hesapla kuralları. Saat dilimi yerel makineden gelir; tarihler DST dışındadır
    ve karşılaştırmalar yerel duvar saatiyle yapıldığı için sonuç makinenin saat diliminden bağımsızdır.
    (Saat dilimi enjeksiyonu eklenince DST geçiş günleri de test edilmeli.)"""

    @staticmethod
    def _yerel(*parcalar) -> datetime:
        return datetime(*parcalar).astimezone()

    def _aralik(self, secim: str, yerel_an: datetime):
        bas, bit = yaris_araligi_hesapla(secim, yerel_an.timestamp())
        return bas.astimezone(), bit.astimezone()

    def test_bugun_ertesi_gun_gece_yarisinda_biter(self):
        bas, bit = self._aralik("today", self._yerel(2026, 11, 18, 14, 30))
        self.assertEqual(bas, self._yerel(2026, 11, 18, 0, 0))
        self.assertEqual(bit, self._yerel(2026, 11, 19, 0, 0))

    def test_gece_yarisina_30_sn_kala_bugun_yarisi_15_dk_uzar(self):
        an = self._yerel(2026, 11, 18, 23, 59, 30)
        _bas, bit = self._aralik("today", an)
        self.assertEqual(bit - an, timedelta(minutes=15))

    def test_hafta_pazartesi_baslar_ve_7_gun_surer(self):
        bas, bit = self._aralik("week", self._yerel(2026, 11, 18, 14, 30))   # Çarşamba
        self.assertEqual(bas, self._yerel(2026, 11, 16, 0, 0))
        self.assertEqual(bit, self._yerel(2026, 11, 23, 0, 0))

    def test_pazar_gece_yarisina_30_sn_kala_hafta_yarisi_15_dk_uzar(self):
        an = self._yerel(2026, 11, 22, 23, 59, 30)   # Pazar
        _bas, bit = self._aralik("week", an)
        self.assertEqual(bit - an, timedelta(minutes=15))

    def test_pazartesi_tam_gece_yarisi_yeni_hafta_tam_7_gundur(self):
        an = self._yerel(2026, 11, 23, 0, 0, 0)
        bas, bit = self._aralik("week", an)
        self.assertEqual(bas, an)
        self.assertEqual(bit, self._yerel(2026, 11, 30, 0, 0))

    def test_1_ve_2_saatlik_yarislar_tam_sure_surer(self):
        an = self._yerel(2026, 11, 18, 14, 30)
        for secim, saat in (("1h", 1), ("2h", 2)):
            bas, bit = self._aralik(secim, an)
            self.assertEqual((bas, bit - bas), (an, timedelta(hours=saat)))

    def test_gecersiz_sure_secimi_reddedilir(self):
        with self.assertRaises(ValueError):
            yaris_araligi_hesapla("month", SABIT_SIMDI)


if __name__ == "__main__":
    unittest.main()
