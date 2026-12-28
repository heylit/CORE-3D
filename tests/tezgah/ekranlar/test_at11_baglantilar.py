"""
SPEC AT11 — Tezgah bağlantıları: gerçekçi süre (`cycle_time`), soğutma seçimi, parça altı boşluk.

Kabul kriterleri (specs/AT11-tezgah-baglantilari.md, ONAYLANDI 2026-12-28):
    K1  Örnek iş için `sure_gercekci` = `cycle_time(...)` toplamı (tam eşitlik) ve ≥ `sure`.
    K2  Soğutma "M8" seçilince indirilen programda M8 sayısı iş mili başlatma sayısına eşit (AT3 K2).
    K3  `alt_bosluk = 3` girilen planda AT2 K1 sonucu (kısılma notu yok, tam taşma).
    K4  Seçim yapılmazsa indirilen G-code bugünküyle aynı; mevcut ekran testleri yeşil (bütün paket).

Bu testlerin sabitlediği arayüz (SPEC dosya ve alan adını vermediği yerlerde test oturumunun seçimi):
    - `tezgah.kopru.IsTanimi.zaman_profili: TimeProfile | None = None` — işin zaman profili (SPEC 72).
      `is_json` → üst düzey `"sure_gercekci"`: `cycle_time([isl.op ...], zaman_profili).total` ya da None.
      Örnek freze işi ("flans-plakasi") bir zaman profili taşır.
    - Freze: `GET /api/ekran/freze/{ad}/gcode?sogutma=yok|M8|M7` → `{"sema", "satirlar": [str]}`.
      Parametre yok ≡ "yok" ≡ bugünkü program (`is_json(...)["gcode"]` metinleri). Başka değer → 422.
    - Plan: mevcut `GET /api/ekran/plan/{ad}/gcode/{program}` uca `sogutma=` sorgu parametresi.
    - Plan: `alt_bosluk` bir plan seçeneğidir (`secenekler`, `POST /{ad}/ne_olurdu`); AT2'nin
      `MillOptions.alt_bosluk` alanına gider. Arayüz alanı "Parça altı boşluk (mm)".
    - Karar K1 (Tezgah varsayılanı M8) arayüzün seçili değeridir; API'de parametresiz istek bugünkü
      çıktıyı verir (K4). Arayüzün varsayılan seçimi bu dosyada denetlenmez.

xfail işaretleri AT11 kodu (9c45d59) üstünde kaldırıldı.
"""

from __future__ import annotations

import dataclasses
import importlib
import math
import re
import sys
from pathlib import Path

import pytest

pytest.importorskip("fastapi", reason="[web] kurulu değil (pip install -e .[web])")
pytest.importorskip("httpx", reason="[web] kurulu değil (pip install -e .[web])")

from cam.sim.cevrim import TimeProfile, cycle_time  # noqa: E402
from cam.sim.zaman_profili import load_time_profile  # noqa: E402
from tezgah import depo, kopru  # noqa: E402

KOK = Path(__file__).resolve().parents[3]
ZAMAN = KOK / "cam" / "post" / "profiles" / "zaman"
ARAYUZ = KOK / "tezgah" / "arayuz" / "src"
FREZE = "/api/ekran/freze"
PLAN = "/api/ekran/plan"
ORNEK_IS = "flans-plakasi"  # tek örnek freze işi: 4 takım (T1..T4), 4 iş mili başlatma


# ---------------------------------------------------------------- yardımcılar


@pytest.fixture
def istemci():
    """Keşifle kurulan kabuk; her test başlangıç durumundan (`POST /api/sifirla`)."""
    from fastapi.testclient import TestClient

    from tezgah.sunucu import uygulama

    onceki = set(sys.modules)
    try:
        c = TestClient(uygulama(dist=None))
        assert c.post("/api/sifirla").status_code == 200
        yield c
        c.post("/api/sifirla")
    finally:
        for k in list(sys.modules):
            if k.startswith("tezgah.ekranlar.") and k not in onceki:
                del sys.modules[k]
        importlib.invalidate_caches()


_YORUM = re.compile(r"\([^)]*\)|;.*$")
_SOZCUK = re.compile(r"([A-Z])\s*([-+]?\d*\.?\d+)")


def _sozcukler(satir: str) -> list[tuple[str, float]]:
    """Satırın adres sözcükleri (yorumlar atılır): [("N", 10), ("G", 1), ("X", 5.0), ...]."""
    return [(a, float(v)) for a, v in _SOZCUK.findall(_YORUM.sub("", satir.upper()))]


def _m(satir: str) -> set[int]:
    return {int(v) for a, v in _sozcukler(satir) if a == "M"}


def _soguk_sayim(satirlar: list[str]) -> dict[str, int]:
    """M7 / M8 / M9 sözcük sayısı ve iş mili başlatma sayısı (durmuşken gelen M3/M4)."""
    say = {"M7": 0, "M8": 0, "M9": 0, "baslatma": 0}
    donuyor = False
    for s in satirlar:
        m = _m(s)
        for k in (7, 8, 9):
            say[f"M{k}"] += k in m
        if m & {3, 4} and not donuyor:
            say["baslatma"] += 1
        if m & {3, 4}:
            donuyor = True
        if m & {5, 2, 30}:
            donuyor = False
    return say


def _sira_denetle(satirlar: list[str], kod: int) -> None:
    """AT3 K3: soğutma kapalıyken kesme (modal G1/G2/G3 ile eksen sözcüğü) yok; soğutma açıkken M5/M30
    yok (M9 önce gelir); her M`kod` iş mili dönerken gelir.
    Aynı satırda M9, M5'ten önce; M8, M3'ten sonra sayılır."""
    hareket = 0
    donuyor = soguk = False
    for no, s in enumerate(satirlar):
        w = _sozcukler(s)
        m = {int(v) for a, v in w if a == "M"}
        if m & {3, 4}:
            donuyor = True
        if kod in m:
            assert donuyor, f"satır {no}: M{kod} iş mili dönmezken: {s!r}"
            soguk = True
        if 9 in m:
            soguk = False
        if m & {5, 2, 30}:
            assert not soguk, f"satır {no}: soğutma açıkken iş mili / program durdu: {s!r}"
            donuyor = False
        for a, v in w:
            if a == "G" and v in (0, 1, 2, 3):
                hareket = int(v)
        if hareket in (1, 2, 3) and any(a in "XYZ" for a, _ in w):
            assert soguk, f"satır {no}: soğutma kapalıyken kesme hareketi: {s!r}"


def _freze_gcode(istemci, ad: str, sogutma: str | None = None) -> list[str]:
    q = {} if sogutma is None else {"sogutma": sogutma}
    r = istemci.get(f"{FREZE}/{ad}/gcode", params=q)
    assert r.status_code == 200, r.text
    return r.json()["satirlar"]


def _plan_gcode(
    istemci, ad: str, program: int = 0, sogutma: str | None = None, lehce: str | None = None
) -> list[str]:
    q = {} if sogutma is None else {"sogutma": sogutma}
    if lehce is not None:
        q["lehce"] = lehce
    r = istemci.get(f"{PLAN}/{ad}/gcode/{program}", params=q)
    assert r.status_code == 200, r.text
    return r.json()["satirlar"]


def _bugunku_freze(ad: str) -> list[str]:
    """AT11 öncesi indirilen freze programı: köprünün `gcode` satırları."""
    return [s["metin"] for s in kopru.is_json(depo.al(ad))["gcode"]]


def _ops(tanim) -> list:
    return [isl.op for isl in tanim.islemler]


# ================================================================ K1 gerçekçi süre


def test_k1_is_tanimi_zaman_profili_alani_varsayilan_none():
    """`IsTanimi.zaman_profili` alanı var ve varsayılanı None."""
    alanlar = {f.name: f for f in dataclasses.fields(kopru.IsTanimi)}
    assert "zaman_profili" in alanlar
    assert alanlar["zaman_profili"].default is None


def test_k1_ornek_is_sure_gercekci_cycle_time_esit_ve_sureden_buyuk():
    """K1: örnek iş için `sure_gercekci` = cycle_time(işlemler, işin profili).total (tam) ve ≥ sure.
    ≥ gerekçesi: cycle_time ivme sınırı, takım değişimi, iş mili hızlanması ve sabit süre ekler (SPEC 72);
    SPEC 05 simülasyonu bunları saymaz."""
    tanim = depo.al(ORNEK_IS)
    P = tanim.zaman_profili
    assert isinstance(P, TimeProfile)
    j = kopru.is_json(tanim)
    beklenen = cycle_time(_ops(tanim), P).total
    assert j["sure_gercekci"] == beklenen
    assert isinstance(j["sure_gercekci"], float)
    assert j["sure_gercekci"] >= j["sure"]["toplam"]


@pytest.mark.parametrize(
    "dosya", ["ornek-fanuc-dik.json", "ornek-sinumerik-dik.json", "ornek-heidenhain-dik.json"]
)
def test_k1_verilen_profille_tam_esitlik(dosya):
    """İşe hangi profil bağlanırsa `sure_gercekci` onunla hesaplanır (tam eşitlik), ≥ sure."""
    P = load_time_profile(ZAMAN / dosya)
    tanim = dataclasses.replace(depo.al(ORNEK_IS), zaman_profili=P)
    j = kopru.is_json(tanim)
    assert j["sure_gercekci"] == cycle_time(_ops(tanim), P).total
    assert j["sure_gercekci"] >= j["sure"]["toplam"]


def test_k1_profil_yoksa_null():
    """Profilde zaman verisi yoksa alan null; `sure` değişmez."""
    tanim = dataclasses.replace(depo.al(ORNEK_IS), zaman_profili=None)
    j = kopru.is_json(tanim)
    assert "sure_gercekci" in j and j["sure_gercekci"] is None
    assert j["sure"]["toplam"] == kopru.is_json(depo.al(ORNEK_IS))["sure"]["toplam"]


def test_k1_is_ucu_sure_gercekci_tasir(istemci):
    """`GET /api/is/{ad}` yanıtı alanı taşır ve köprüyle aynıdır."""
    r = istemci.get(f"/api/is/{ORNEK_IS}")
    assert r.status_code == 200
    assert r.json()["sure_gercekci"] == kopru.is_json(depo.al(ORNEK_IS))["sure_gercekci"]
    assert r.json()["sure_gercekci"] is not None


def test_k1_arayuz_iki_sureyi_ve_bos_profil_metnini_gosterir():
    """Arayüz `sure_gercekci`'yi okur ve profil yoksa "profil zaman verisi yok" yazar."""
    metin = "\n".join(p.read_text(encoding="utf-8") for p in ARAYUZ.rglob("*.ts"))
    assert "sure_gercekci" in metin
    assert "profil zaman verisi yok" in metin


# ================================================================ K2 soğutma (Freze)


@pytest.mark.parametrize("kod", ["M8", "M7"])
def test_k2_freze_sogutma_sayisi_is_mili_baslatma_sayisi(istemci, kod):
    """K2: seçilen soğutma kodu sayısı = M9 sayısı = iş mili başlatma sayısı (örnek işte 4); diğer kod yok."""
    s = _freze_gcode(istemci, ORNEK_IS, kod)
    say = _soguk_sayim(s)
    assert say["baslatma"] == 4
    assert say[kod] == say["M9"] == say["baslatma"]
    diger = "M7" if kod == "M8" else "M8"
    assert say[diger] == 0


def test_k2_freze_sogutma_sirasi(istemci):
    """AT3 K3 sırası Freze programında: kesme yalnız soğutma açıkken; M5 / M30'dan önce M9."""
    _sira_denetle(_freze_gcode(istemci, ORNEK_IS, "M8"), 8)


def test_k2_freze_yalniz_sogutma_satirlari_eklenir(istemci):
    """M8 seçimi bugünkü programa yalnız M8/M9 ekler: bu sözcükler atılınca hareket ve M3/M5 dizisi aynı
    (N satır numaraları yeniden sayılabilir, o yüzden karşılaştırmada atılır)."""

    def iskelet(satirlar):
        out = []
        for s in satirlar:
            w = [(a, v) for a, v in _sozcukler(s) if a != "N" and not (a == "M" and v in (7, 8, 9))]
            if w:
                out.append(w)
        return out

    assert iskelet(_freze_gcode(istemci, ORNEK_IS, "M8")) == iskelet(_bugunku_freze(ORNEK_IS))


@pytest.mark.parametrize("deger", ["M88", "M9", "acik"])
def test_k2_freze_gecersiz_sogutma_422(istemci, deger):
    r = istemci.get(f"{FREZE}/{ORNEK_IS}/gcode", params={"sogutma": deger})
    assert r.status_code == 422


def test_k2_freze_bilinmeyen_is_404(istemci):
    assert istemci.get(f"{FREZE}/yok-boyle-is/gcode").status_code == 404


# ================================================================ K2 soğutma (Plan)


@pytest.mark.parametrize(("kod", "lehce"), [("M8", None), ("M8", "fanuc"), ("M7", "fanuc")])
def test_k2_plan_sogutma_sayisi_is_mili_baslatma_sayisi(istemci, kod, lehce):
    """Plan programında (OCCT'siz örnek `plan_engelli`, 8 iş mili başlatma) aynı sayım kuralı.
    M7 varsayılan GRBL'de reddedilir (AT3 Kapsam 4, aşağıdaki test): sayım Fanuc lehçesiyle."""
    s = _plan_gcode(istemci, "plan_engelli", 0, kod, lehce)
    say = _soguk_sayim(s)
    assert say["baslatma"] == 8
    assert say[kod] == say["M9"] == say["baslatma"]


def test_k2_plan_grbl_m7_422(istemci):
    """AT3 Kapsam 4 / Karar K2: GRBL profili M7'ye izin vermez → CamError → 422."""
    r = istemci.get(f"{PLAN}/plan_engelli/gcode/0", params={"sogutma": "M7"})
    assert r.status_code == 422, r.text


def test_k2_plan_sogutma_sirasi(istemci):
    _sira_denetle(_plan_gcode(istemci, "plan_engelli", 0, "M8"), 8)


def test_k2_plan_gecersiz_sogutma_422(istemci):
    assert istemci.get(f"{PLAN}/plan_engelli/gcode/0", params={"sogutma": "M88"}).status_code == 422


def test_k2_arayuz_sogutma_secimi():
    """Freze ve Plan ekranları `sogutma` parametresini gönderir (arayüz kaynağında)."""
    for ad in ("freze.ts", "plan.ts"):
        metin = (ARAYUZ / "ekranlar" / ad).read_text(encoding="utf-8")
        assert "sogutma" in metin, ad


# ================================================================ K4 seçim yoksa bugünkü çıktı


@pytest.mark.parametrize("sogutma", [None, "yok"])
def test_k4_freze_secimsiz_program_bugunku(istemci, sogutma):
    """Parametresiz ya da "yok": indirilen program bugünkü köprü programıyla satır satır aynı;
    M7/M8/M9 yok."""
    s = _freze_gcode(istemci, ORNEK_IS, sogutma)
    assert s == _bugunku_freze(ORNEK_IS)
    assert not any(_m(x) & {7, 8, 9} for x in s)


def test_k4_freze_is_json_gcode_degismez():
    """`is_json` içindeki G-code soğutmasızdır (bugünkü gibi): M7/M8/M9 yok."""
    assert not any(_m(x) & {7, 8, 9} for x in _bugunku_freze(ORNEK_IS))


@pytest.mark.parametrize("sogutma", [None, "yok"])
def test_k4_plan_secimsiz_program_sogutmasiz(istemci, sogutma):
    """Plan programı parametresiz / "yok" ile M7/M8/M9 içermez ve ikisi aynıdır."""
    s = _plan_gcode(istemci, "plan_engelli", 0, sogutma)
    assert s == _plan_gcode(istemci, "plan_engelli", 0, None)
    assert not any(_m(x) & {7, 8, 9} for x in s)


# ================================================================ K3 parça altı boşluk (Plan)

D_DELIK = 8.0  # plan_blogu delikleri Ø8, T11 matkap uç açısı 118°
PHI = 118.0
BREAKTHROUGH = 1.0  # MillOptions varsayılanı
# AT2: L_uç = (D/2)/tan(φ/2) = 4/tan 59° = 2.403442…; b_tam = breakthrough + L_uç = 3.403442…
B_TAM = BREAKTHROUGH + (D_DELIK / 2) / math.tan(math.radians(PHI / 2))


def _t11_en_alt_z(satirlar: list[str]) -> float:
    """İlk programda T11 (matkap) bölümünde ulaşılan en düşük Z (modal Z izlenir)."""
    z_min = math.inf
    icinde = False
    for s in satirlar:
        w = _sozcukler(s)
        T = [v for a, v in w if a == "T"]
        if T:
            icinde = int(T[0]) == 11
        if icinde:
            for a, v in w:
                if a == "Z" and not any(b == "G" and u in (43.1,) for b, u in w):
                    z_min = min(z_min, v)
    return z_min


def test_k3_alt_bosluk_plan_secenegi_varsayilan_sifir(istemci):
    """`secenekler` içinde `alt_bosluk` = 0 (AT2 Karar K1 varsayılanı)."""
    r = istemci.get(f"{PLAN}/plan_engelli")
    assert r.status_code == 200
    assert r.json()["secenekler"]["alt_bosluk"] == 0


@pytest.mark.occt
def test_k3_bugun_tasma_kisilir(istemci):
    """Referans (bugünkü durum, alt_bosluk = 0): plan_blogu'nda stok parçanın 3 mm altına iner; b_tam
    3,403 > 3 olduğundan iki delikte `delik_tasma_kisildi` notu (değer 3) ve matkap Z = −3'te durur."""
    pytest.importorskip("build123d")
    j = istemci.get(f"{PLAN}/plan_blogu").json()
    kisildi = [n for n in j["notlar"] if n["kod"] == "delik_tasma_kisildi"]
    assert len(kisildi) == 2
    assert all(n["deger"] == pytest.approx(3.0) for n in kisildi)
    assert _t11_en_alt_z(_plan_gcode(istemci, "plan_blogu", 0)) == pytest.approx(-3.0, abs=1e-3)


@pytest.mark.occt
def test_k3_alt_bosluk_3_tam_tasma(istemci):
    """K3 / AT2 K1: alt_bosluk = 3 → kullanılabilir 3 + 3 = 6 ≥ b_tam: kısılma notu yok; matkap delik
    tabanının (Z0) b_tam = 3,403442 mm altına iner (yazıcı yuvarlaması ±1e-3)."""
    pytest.importorskip("build123d")
    r = istemci.post(f"{PLAN}/plan_blogu/ne_olurdu", json={"secenek": {"alt_bosluk": 3}})
    assert r.status_code == 200, r.text
    plan = r.json()["plan"]
    assert plan["secenekler"]["alt_bosluk"] == 3
    assert not [n for n in plan["notlar"] if n["kod"] == "delik_tasma_kisildi"]
    # AT2 kapsam 3: iki delik için `alt_bosluk_kullanildi`, değer = stok altına inilen mm = b_tam − 3
    kullanildi = [n for n in plan["notlar"] if n["kod"] == "alt_bosluk_kullanildi"]
    assert {n["adres"] for n in kullanildi} == {"holes[0]", "holes[1]"}
    assert all(n["deger"] == pytest.approx(B_TAM - 3.0, abs=1e-6) for n in kullanildi)
    assert all(n["metin"].strip() and n["metin"] != n["kod"] for n in kullanildi)
    assert _t11_en_alt_z(_plan_gcode(istemci, "plan_blogu", 0)) == pytest.approx(-B_TAM, abs=1e-3)


@pytest.mark.parametrize("govde", ['{"secenek": {"alt_bosluk": -1}}', '{"secenek": {"alt_bosluk": NaN}}'])
def test_k3_alt_bosluk_gecersiz_422(istemci, govde):
    """AT2 K4: negatif ya da sonlu olmayan → CamError → 422; seçenek değişmez (0 kalır)."""
    r = istemci.post(
        f"{PLAN}/plan_engelli/ne_olurdu", content=govde, headers={"content-type": "application/json"}
    )
    assert r.status_code == 422, r.text
    assert istemci.get(f"{PLAN}/plan_engelli").json()["secenekler"]["alt_bosluk"] == 0


def test_k3_arayuz_parca_alti_bosluk_alani():
    """Plan ekranı alanı "Parça altı boşluk (mm)" adıyla gösterir."""
    metin = (ARAYUZ / "ekranlar" / "plan.ts").read_text(encoding="utf-8")
    assert "Parça altı boşluk" in metin
    assert "alt_bosluk" in metin


# ================================================================ AT1 / AT2 not kodlarının Tezgah metni

# AT1 / AT2 kodunun ürettiği yeni not kodları (AT1 kodlayıcısı, cam/plan.py NOTE_CODES). Tezgah her notu
# `NOT_METNI[kod]` ile çevirir; metni olmayan kod KeyError → 500 verir (sessiz hata da değil, çalışmaz).
# `tests/tezgah/ekranlar/plan_ortak.py::NOT_KODLARI` bu ikisini de içerir
# (`test_plan.py::test_gerekce_ve_not_metinleri` tam eşitlik ister).
YENI_NOT_KODLARI = ("uc_acisi_yok", "alt_bosluk_kullanildi")


def test_yeni_not_kodlarinin_sunucu_metni():
    """Sunucu (`_plan_kopru.NOT_METNI`) iki yeni kodu düz Türkçeye çevirir; metinler boş değil, koddan ve
    birbirinden ve mevcut metinlerden farklı."""
    pk = importlib.import_module("tezgah.ekranlar._plan_kopru")
    for k in YENI_NOT_KODLARI:
        m = pk.NOT_METNI[k]
        assert isinstance(m, str) and m.strip() and m != k
    assert len(set(pk.NOT_METNI.values())) == len(pk.NOT_METNI)


def test_yeni_not_kodlarinin_arayuz_metni():
    """Arayüz (`plan_yardim.ts` `gerekceMetni`) bilinmeyen kodda hata atar: iki kodun metni orada olmalı."""
    metin = (ARAYUZ / "ekranlar" / "plan_yardim.ts").read_text(encoding="utf-8")
    for k in YENI_NOT_KODLARI:
        assert re.search(rf"\b{k}\s*:", metin), k
