"""
SPEC 47d — Plan ekranına kullanıcının STEP parçası, K1–K8 (`/api/ekran/plan` uçları).

Yalnız uçlar kullanılır; uygulamanın iç fonksiyonlarına dayanılmaz. Beklenen değerler `yukle_ortak`'ta
çekirdekle (SPEC 27–29) ya da elle hesaplanır. Bütün parçalar uydurmadır.
"""

from __future__ import annotations

import base64
import importlib
import json
import math
import sys
import tempfile

import numpy as np
import pytest

pytest.importorskip("fastapi", reason="[web] kurulu değil (pip install -e .[web])")
pytest.importorskip("httpx")

from tests.tezgah.ekranlar import plan_ortak as o  # noqa: E402
from tests.tezgah.ekranlar import yukle_ortak as y  # noqa: E402

P = o.PLAN
occt = pytest.mark.occt


@pytest.fixture
def istemci():
    """Keşifle kurulan kabuk; her test başlangıç durumundan başlar, yüklediği modülleri geride bırakmaz."""
    o.spec29()
    onceki = set(sys.modules)
    try:
        from fastapi.testclient import TestClient

        from tezgah.sunucu import uygulama

        c = TestClient(uygulama(dist=None))
        assert c.post("/api/sifirla").status_code == 200
        yield c
        c.post("/api/sifirla")
    finally:
        for k in list(sys.modules):
            if k.startswith("tezgah.ekranlar.") and k not in onceki:
                del sys.modules[k]
                # Paketin özniteliği de kalkar: yoksa `from tezgah.ekranlar import x` silinen modülü verir
                vars(sys.modules["tezgah.ekranlar"]).pop(k.rpartition(".")[2], None)
        importlib.invalidate_caches()


@pytest.fixture(scope="module")
def adim(tmp_path_factory):
    """ad → STEP baytları (parça başına bir kez yazılır)."""
    klasor = tmp_path_factory.mktemp("step")
    kurucular = {
        "blok": y.blok,
        "mil": y.mil,
        "egik_mil": lambda: y.mil().moved(y.egik()),
        "egik_blok": lambda: y.blok().moved(y.egik()),
        "kalin_mil": y.kalin_mil,
        "prizma": y.ucgen_prizma,
    }
    bellek: dict[str, bytes] = {}

    def al(ad: str) -> bytes:
        if ad not in bellek:
            bellek[ad] = y.step_bayt(kurucular[ad](), klasor)
        return bellek[ad]

    return al


def _stok(P_: dict) -> dict:
    return P_["baglamalar"][0]["stok"]


def _kutu(stok: dict) -> list[float]:
    """Freze stoku [x0, x1, y0, y1, z0, z1]."""
    if "x0" in stok:
        return [stok[k] for k in ("x0", "x1", "y0", "y1", "z0", "z1")]
    return [stok[k] for k in ("xmin", "xmax", "ymin", "ymax", "zmin", "zmax")]


def _paylar(kurulum: dict) -> dict:
    return {k: kurulum[k] for k in ("yan", "ust", "alt")}


# ---------------------------------------------------------------- K1: yükleme ve ilk kurulum


@occt
def test_k1_blok_yuklenir(istemci, adim):
    s = y.yukle(istemci, adim("blok"), "braket.step")
    assert set(s) == y.SATIR_ALANLARI
    assert (s["ad"], s["tur"], s["aciklama"]) == ("parcam_1", "freze", "braket.step")
    assert (s["hazir"], s["neden"], s["parca"]) == (True, None, True)
    k = s["kurulum"]
    assert set(k) == y.KURULUM_ALANLARI
    assert (k["tur"], k["yon"]) == ("freze", "+z")
    assert _paylar(k) == y.FREZE_PAY
    assert k["olcu"] == pytest.approx([80, 50, 15], abs=1e-6)
    assert k["torna_uygun"] is False
    assert isinstance(k["torna_neden"], str) and k["torna_neden"].strip()

    P_ = y.plan_al(istemci, "parcam_1")
    assert (P_["ad"], P_["tur"], P_["malzeme"]) == ("parcam_1", "freze", "al")
    assert _kutu(_stok(P_)) == pytest.approx([-2, 82, -2, 52, -3, 17], abs=1e-6)
    turler = [oz["tur"] for oz in P_["ozellikler"]]
    assert turler.count("pockets") == 1 and turler.count("holes") == 1, turler


@occt
def test_k1_plan_dogrudan_spec29(istemci, adim):
    """Plan, aynı parça ve stokla doğrudan kurulan SPEC 29 planının aynısı (örnek kütüphanesiyle)."""
    from cam.model import Stock
    from cam.plan import plan_mill

    ad = y.yukle(istemci, adim("blok"))["ad"]
    lib = o.girdi("plan_blogu").lib
    plan = plan_mill(y.blok(), Stock(-2, -2, -3, 82, 52, 17), lib, "al")
    P_ = y.plan_al(istemci, ad)
    assert [(r["kind"], r["feature"], r["tool_id"]) for r in P_["islemler"]] == [
        (r["kind"], r["feature"], r["tool_id"]) for r in plan.summary()
    ]
    assert sorted(t["id"] for t in P_["takimlar"]) == sorted(t.id for t in lib.tools)


@occt
def test_k1_kaydirilmis_parca_orijine_tasinir(istemci, tmp_path):
    ad = y.yukle(istemci, y.step_bayt(y.blok().moved(y.oteleme(500, -300, 42)), tmp_path))["ad"]
    lo, hi, _, _ = y.ag_olculeri(istemci, ad)
    assert lo == pytest.approx([0, 0, 0], abs=1e-4)
    assert hi == pytest.approx([80, 50, 15], abs=1e-4)
    assert _kutu(_stok(y.plan_al(istemci, ad))) == pytest.approx([-2, 82, -2, 52, -3, 17], abs=1e-6)


@occt
def test_adlar_ve_liste_sirasi(istemci, adim):
    """Aynı dosya yeni ad alır; liste hazır örneklerden sonra yükleme sırasında; satır = yükleme yanıtı."""
    hazir = y.satirlar(istemci)
    s1 = y.yukle(istemci, adim("blok"), "a.step")
    s2 = y.yukle(istemci, adim("blok"), "a.step")
    s3 = y.yukle(istemci, adim("mil"), "b.stp")
    assert [s["ad"] for s in (s1, s2, s3)] == ["parcam_1", "parcam_2", "parcam_3"]
    assert y.satirlar(istemci) == [*hazir, s1, s2, s3]
    y.kur(istemci, "parcam_1", ust=7)
    assert _kutu(_stok(y.plan_al(istemci, "parcam_1")))[5] == pytest.approx(22, abs=1e-6)
    assert _kutu(_stok(y.plan_al(istemci, "parcam_2")))[5] == pytest.approx(17, abs=1e-6)


@occt
def test_en_cok_bes_parca(istemci, adim):
    for _ in range(5):
        y.yukle(istemci, adim("blok"))
    assert istemci.get(f"{P}/parcam_1").status_code == 200
    s = y.yukle(istemci, adim("blok"))
    assert s["ad"] == "parcam_6"
    yuklenen = [x["ad"] for x in y.satirlar(istemci) if "kurulum" in x]
    assert yuklenen == [f"parcam_{i}" for i in range(2, 7)]
    assert istemci.get(f"{P}/parcam_1").status_code == 404
    assert istemci.get(f"{P}/parcam_1/ag").status_code == 404
    assert istemci.get(f"{P}/parcam_2").status_code == 200


@occt
def test_tarayici_testinin_dosyasi_k1_parcasi():
    """`veri/k1_blok.step` (e2e_47d.spec.ts yükler) gerçekten K1 parçası."""
    from geometry.part import Part

    p, q = Part.from_step(y.K1_DOSYASI), y.blok()
    assert p.volume == pytest.approx(q.volume, rel=1e-9)
    assert np.allclose(p.bbox, q.bbox, atol=1e-6)
    assert np.allclose(p.center_of_mass, q.center_of_mass, atol=1e-6)


# ---------------------------------------------------------------- K2: altı yön


@occt
@pytest.mark.parametrize("yon", y.YONLER)
def test_k2_alti_yon(istemci, adim, yon):
    """`yon` +Z'ye gelir; hareket rijit (hacim aynı, yansıma yok), kutu alt köşesi orijinde."""
    blok = y.blok()
    ad = y.yukle(istemci, adim("blok"))["ad"]
    k = y.kur(istemci, ad, yon=yon)["kurulum"]
    assert (k["yon"], k["tur"]) == (yon, "freze")
    assert _paylar(k) == y.FREZE_PAY

    lo, hi, V, c = y.ag_olculeri(istemci, ad)
    assert lo == pytest.approx([0, 0, 0], abs=1e-4)
    assert hi == pytest.approx(k["olcu"], abs=1e-4)
    assert V == pytest.approx(blok.volume, rel=2e-3)

    # Z etrafındaki açı serbest: dört dik dönmeden biri kutuyu da hacim merkezini de tutturmalı.
    # Cep ve delik merkez dışı olduğundan yansıtılmış parça hiçbirine uymaz.
    alt, ust = blok.bbox
    adaylar = []
    for R in y.yukari_donmeler(yon):
        k1, k2 = R @ alt, R @ ust
        adaylar.append((np.abs(k2 - k1), R @ blok.center_of_mass - np.minimum(k1, k2)))
    uyan = [
        1 for olcu, m in adaylar if np.allclose(k["olcu"], olcu, atol=1e-6) and np.allclose(c, m, atol=0.02)
    ]
    assert len(uyan) == 1, (k["olcu"], c, adaylar)

    r = istemci.get(f"{P}/{ad}")
    if r.status_code == 200:
        dx, dy, dz = k["olcu"]
        assert _kutu(_stok(r.json())) == pytest.approx([-2, dx + 2, -2, dy + 2, -3, dz + 2], abs=1e-6)
    else:
        assert r.status_code == 422 and r.json()["detail"]
        assert ad in [s["ad"] for s in y.satirlar(istemci)]


@occt
def test_ilk_yon_recognize_sirasi(istemci, adim):
    """İlk yön, SPEC 27 `recognize`'ın hata vermediği ilk yön: eğik yüzlü prizmada ±z geçilir."""
    from cam.features import recognize
    from cam.model import CamError

    def tanir(yon: str) -> bool:
        try:
            recognize(y.yonlendir(y.ucgen_prizma(), yon))
        except CamError:
            return False
        return True

    beklenen = next(yon for yon in y.YONLER if tanir(yon))
    assert beklenen == "+x"
    k = y.yukle(istemci, adim("prizma"))["kurulum"]
    assert (k["tur"], k["yon"]) == ("freze", beklenen)
    assert k["olcu"][2] == pytest.approx(30, abs=1e-6)


@occt
def test_plan_kurulamayan_parca_listede_kalir(istemci, adim):
    """Hiçbir yönde tanınmayan (eğik duran) blok: yön +z, plan 422, parça listede ve kurulum değişir."""
    s = y.yukle(istemci, adim("egik_blok"))
    ad = s["ad"]
    assert (s["kurulum"]["tur"], s["kurulum"]["yon"]) == ("freze", "+z")
    r = istemci.get(f"{P}/{ad}")
    assert r.status_code == 422
    assert isinstance(r.json()["detail"], str) and r.json()["detail"].strip()
    assert y.satirlar(istemci)[-1] == s
    assert y.kur(istemci, ad, yan=6)["kurulum"]["yan"] == 6
    assert istemci.get(f"{P}/{ad}/ag").status_code == 200


# ---------------------------------------------------------------- K3: torna


def _dis_profil(P_: dict) -> list[tuple[float, float]]:
    """Dış profilin eksen üstünde olmayan köşeleri (eksen noktası hep ön uçtadır, aynalanmaz)."""
    dis = [oz for oz in P_["ozellikler"] if oz["adres"] == "dis"]
    assert len(dis) == 1
    return [(x, z) for x, z in dis[0]["geometri"]["profil"] if x > 1e-3]


def _ayni_noktalar(a, b) -> bool:
    A, B = np.array(a, dtype=float), np.array(b, dtype=float)
    if len(A) != len(B):
        return False
    return all(np.linalg.norm(B - p, axis=1).min() < 1e-3 for p in A)


@occt
def test_k3_egik_mil(istemci, adim):
    """Döndürülüp ötelenmiş mil: torna, eksen Z'de, arka yüz z = 0; yön çevrilince profil aynalanır."""
    s = y.yukle(istemci, adim("egik_mil"), "mil.stp")
    ad, k = s["ad"], s["kurulum"]
    assert (s["tur"], k["tur"], k["torna_uygun"], k["torna_neden"]) == ("torna", "torna", True, None)
    assert k["yon"] in ("+z", "-z")
    assert _paylar(k) == y.TORNA_PAY
    assert k["olcu"] == pytest.approx([30, 30, y.MIL_BOYU], abs=1e-3)

    duz = [(float(x), float(z)) for x, z in y.MIL_PROFILI]
    ayna = [(x, y.MIL_BOYU - z) for x, z in duz]
    gorulen = {}
    for yon in ("+z", "-z"):
        assert y.kur(istemci, ad, yon=yon)["kurulum"]["yon"] == yon
        P_ = y.plan_al(istemci, ad)
        assert P_["tur"] == "torna"
        st = _stok(P_)
        assert st["D"] == pytest.approx(32, abs=1e-3)
        assert (st["zmin"], st["zmax"]) == pytest.approx((-10, 62), abs=1e-3)
        prof = _dis_profil(P_)
        assert _ayni_noktalar(prof, duz) or _ayni_noktalar(prof, ayna), prof
        gorulen[yon] = _ayni_noktalar(prof, duz)

        # Ağ: eksen Z'de, arka yüz 0'da, omuz profilin söylediği uçta
        lo, hi, V, c = y.ag_olculeri(istemci, ad)
        assert (lo[2], hi[2]) == pytest.approx((0, y.MIL_BOYU), abs=1e-3)
        assert (c[0], c[1]) == pytest.approx((0, 0), abs=0.02)
        assert V == pytest.approx(y.mil().volume, rel=2e-2)
        assert (c[2] < y.MIL_BOYU / 2) == gorulen[yon]
    assert gorulen["+z"] != gorulen["-z"]


@occt
def test_k3_torna_paylari(istemci, adim):
    """Çubuk: D = parça çapı + 2·yan, z ∈ [−alt, boy + ust]."""
    ad = y.yukle(istemci, adim("mil"))["ad"]
    y.kur(istemci, ad, yan=2.5, ust=4, alt=25)
    st = _stok(y.plan_al(istemci, ad))
    assert (st["D"], st["zmin"], st["zmax"]) == pytest.approx((35, -25, 64), abs=1e-3)


# ---------------------------------------------------------------- Kurulum kuralları


@occt
def test_kurulum_kismi_guncelleme(istemci, adim):
    """Gövdede olmayan alan değişmez; yanıt güncel satırdır."""
    ad = y.yukle(istemci, adim("blok"))["ad"]
    y.kur(istemci, ad, yan=5)
    s = y.kur(istemci, ad, alt=0)
    assert _paylar(s["kurulum"]) == {"yan": 5, "ust": 2, "alt": 0}
    assert s == y.satirlar(istemci)[-1]
    y.kur(istemci, ad, yon="-z")
    assert _paylar(y.satirlar(istemci)[-1]["kurulum"]) == {"yan": 5, "ust": 2, "alt": 0}
    y.kur(istemci, ad, yon="+z")
    assert _kutu(_stok(y.plan_al(istemci, ad))) == pytest.approx([-5, 85, -5, 55, 0, 17], abs=1e-6)


@occt
def test_kurulum_tur_degisince_ilk_degerler(istemci, adim):
    """`tur` değişince paylar ve yön yeni türün ilk değerleri; gövdede verilen alan korunur."""
    s = y.yukle(istemci, adim("mil"))
    ad, ilk = s["ad"], s["kurulum"]
    y.kur(istemci, ad, yan=9, yon="-z" if ilk["yon"] == "+z" else "+z")
    s = y.kur(istemci, ad, tur="freze", ust=6)
    assert s["tur"] == s["kurulum"]["tur"] == "freze"
    assert _paylar(s["kurulum"]) == {"yan": 2, "ust": 6, "alt": 3}
    assert s["kurulum"]["yon"] in y.YONLER
    assert s["kurulum"]["torna_uygun"] is True
    lo, _, _, _ = y.ag_olculeri(istemci, ad)
    assert lo == pytest.approx([0, 0, 0], abs=0.06)  # silindirde ağın kiriş sapması (0.05)
    s = y.kur(istemci, ad, tur="torna")
    assert s["kurulum"] == ilk


@occt
def test_kurulum_kapali_takim_ve_secenek(istemci, adim):
    """Kapalı takım ve seçenek tür aynıyken korunur, tür değişince başlangıca döner."""
    ad = y.yukle(istemci, adim("kalin_mil"))["ad"]
    y.kur(istemci, ad, tur="freze")

    def durum() -> tuple[bool, bool]:
        P_ = y.plan_al(istemci, ad)
        return {t["id"]: t["acik"] for t in P_["takimlar"]}[2], P_["secenekler"]["rest"]

    r = istemci.post(f"{P}/{ad}/ne_olurdu", json={"takim_kapat": [2], "secenek": {"rest": False}})
    assert r.status_code == 200, r.text
    assert durum() == (False, False)
    y.kur(istemci, ad, ust=3)
    assert durum() == (False, False)
    y.kur(istemci, ad, tur="torna")
    y.kur(istemci, ad, tur="freze")
    assert durum() == (True, True)


# ---------------------------------------------------------------- K4: doğrulama ve dosya adı


def _ad_denetle(dosya: str, parca: set[str], bag: int, dogrulandi: bool) -> None:
    """`<parça>-<bağlama no>[-dogrulanmadi].nc`; parça adı `parcam_N` ya da dosya adının gövdesi olabilir."""
    son = f"-{bag}.nc" if dogrulandi else f"-{bag}-dogrulanmadi.nc"
    assert dosya in {p + son for p in parca}, dosya


@pytest.mark.slow
@occt
def test_k4_dogrulama_ve_ad(istemci, adim):
    ad = y.yukle(istemci, adim("blok"), "braket.step")["ad"]
    adlar = {ad, "braket"}
    n = len(y.plan_al(istemci, ad)["gcode"])
    assert n == 2  # alt pay 3 > 0: alt yüz ikinci bağlamada
    for i in range(n):
        J = y.indir(istemci, ad, i)
        assert J["dogrulandi"] is False
        _ad_denetle(J["dosya"], adlar, i + 1, False)

    r = istemci.post(f"{P}/{ad}/dogrula")
    assert r.status_code == 200, r.text
    d = r.json()["dogrulama"]
    assert d["ok"] is True
    assert d["collisions"] == []
    assert 0 <= d["gouge_volume"] <= 1e-9
    for i in range(n):
        J = y.indir(istemci, ad, i)
        assert J["dogrulandi"] is True
        _ad_denetle(J["dosya"], adlar, i + 1, True)
        assert y.DOGRULANMADI not in J["satirlar"]
        assert y.ORNEK_VERI in J["satirlar"]

    y.kur(istemci, ad, ust=3)
    assert y.plan_al(istemci, ad)["dogrulama"] is None
    J = y.indir(istemci, ad)
    assert J["dogrulandi"] is False
    _ad_denetle(J["dosya"], adlar, 1, False)
    assert y.DOGRULANMADI in J["satirlar"]


@pytest.mark.slow
@occt
def test_k4_torna_dogrulanir(istemci, adim):
    ad = y.yukle(istemci, adim("egik_mil"), "mil.step")["ad"]
    _ad_denetle(y.indir(istemci, ad)["dosya"], {ad, "mil"}, 1, False)
    r = istemci.post(f"{P}/{ad}/dogrula")
    assert r.status_code == 200, r.text
    d = r.json()["dogrulama"]
    J = y.indir(istemci, ad)
    assert J["dogrulandi"] is d["ok"]
    _ad_denetle(J["dosya"], {ad, "mil"}, 1, d["ok"])


@occt
@pytest.mark.parametrize("ok", [True, False])
def test_k4_sonuca_gore_ad(istemci, adim, monkeypatch, ok):
    """Doğrulama çalışıp `ok` vermediyse dosya yine `dogrulanmadi`; takım kapatınca doğrulama düşer."""
    import cam.plan_verify as pv

    sahte = pv.PlanCheck(
        ok=ok,
        collisions=(),
        removed_volume=1000.0,
        rest_volume=0.0,
        gouge_volume=0.0 if ok else 5.0,
        expected_rest=0.0,
        total_time=10.0,
    )
    pk = importlib.import_module("tezgah.ekranlar._plan_kopru")
    monkeypatch.setattr(pv, "verify_mill", lambda *a, **k: sahte)
    monkeypatch.setattr(pk, "verify_mill", lambda *a, **k: sahte, raising=False)

    ad = y.yukle(istemci, adim("blok"), "braket.step")["ad"]
    r = istemci.post(f"{P}/{ad}/dogrula")
    assert r.status_code == 200, r.text
    assert r.json()["dogrulama"]["ok"] is ok
    J = y.indir(istemci, ad)
    assert J["dogrulandi"] is ok
    _ad_denetle(J["dosya"], {ad, "braket"}, 1, ok)
    assert (y.DOGRULANMADI in J["satirlar"]) is not ok

    assert istemci.post(f"{P}/{ad}/ne_olurdu", json={"takim_kapat": [1]}).status_code == 200
    J = y.indir(istemci, ad)
    assert J["dogrulandi"] is False
    _ad_denetle(J["dosya"], {ad, "braket"}, 1, False)


# ---------------------------------------------------------------- K5: G-code


@occt
@pytest.mark.parametrize("lehce", ["grbl", "fanuc"])
def test_k5_freze_gcode_birebir(istemci, adim, lehce):
    """Açıklama satırları çıkınca `MillPlan.gcode` (doğrudan SPEC 29 planı) ile satır satır aynı."""
    from cam.gcode import FANUC, GRBL
    from cam.model import Stock
    from cam.plan import plan_mill

    ad = y.yukle(istemci, adim("blok"))["ad"]
    lib = o.girdi("plan_blogu").lib
    plan = plan_mill(y.blok(), Stock(-2, -2, -3, 82, 52, 17), lib, "al")
    programlar = plan.gcode(lib, {"grbl": GRBL, "fanuc": FANUC}[lehce], program_no=1)
    assert len(programlar) == 2
    for i, metin in enumerate(programlar):
        s = y.indir(istemci, ad, i, lehce)["satirlar"]
        assert y.aciklamasiz(s, {y.ORNEK_VERI, y.DOGRULANMADI}) == metin.splitlines()


@occt
def test_k5_varsayilan_lehce(istemci, adim):
    """Varsayılan: frezede `grbl` (ekrandaki `gcode` ile aynı), tornada `fanuc`."""
    ad = y.yukle(istemci, adim("blok"))["ad"]
    J = y.indir(istemci, ad)
    assert J == y.indir(istemci, ad, lehce="grbl")
    assert y.aciklamasiz(J["satirlar"], {y.ORNEK_VERI, y.DOGRULANMADI}) == y.plan_al(istemci, ad)["gcode"][0]
    ad = y.yukle(istemci, adim("mil"))["ad"]
    J = y.indir(istemci, ad)
    assert J == y.indir(istemci, ad, lehce="fanuc")
    assert y.aciklamasiz(J["satirlar"], {y.ORNEK_VERI, y.DOGRULANMADI}) == y.plan_al(istemci, ad)["gcode"][0]


@occt
def test_k5_tornada_grbl_422(istemci, adim):
    ad = y.yukle(istemci, adim("mil"))["ad"]
    r = istemci.get(f"{P}/{ad}/gcode/0", params={"lehce": "grbl"})
    assert r.status_code == 422
    assert r.json()["detail"]


@occt
def test_k5_torna_takim_degistirme_noktasi(istemci, adim):
    """Ø80 × 100 mil, çubuk Ø82, zmax = 102 → takım değiştirme (61, 122); iki yönün programı da doğrudan
    SPEC 28 + 29 ile kurulanla aynı."""
    from cam.model import CylinderStock
    from cam.plan_turn import TurnOptions, plan_turn
    from cam.turn_profile import turn_profile

    ad = y.yukle(istemci, adim("kalin_mil"))["ad"]
    gorulen = []
    for yon in ("+z", "-z"):
        y.kur(istemci, ad, yon=yon)
        n = len(y.plan_al(istemci, ad)["planlanamayan"])
        ek = {f"(PLANLANAMAYAN OZELLIK SAYISI: {n})"} if n else set()
        gorulen.append(y.aciklamasiz(y.indir(istemci, ad)["satirlar"], {y.ORNEK_VERI, y.DOGRULANMADI} | ek))
    sec = y.plan_al(istemci, ad)["secenekler"]
    lib = o.girdi("plan_mili").lib
    stok = CylinderStock(D=82.0, zmin=-10.0, zmax=102.0)
    ters = np.diag([1.0, -1.0, -1.0, 1.0])
    ters[2, 3] = 100.0
    beklenen = []
    for p in (y.kalin_mil(), y.kalin_mil().moved(ters)):
        tp = turn_profile(p)
        plan = plan_turn(tp.outer, stok, lib, "al", TurnOptions(**sec), inner=tp.inner)
        beklenen.append(plan.gcode(spindle="M3", tool_change=(61.0, 122.0)).splitlines())
    assert beklenen[0] != beklenen[1]
    assert gorulen in (beklenen, beklenen[::-1])


def test_k5_hazir_ornek_gcode(istemci):
    """Hazır örnekte de çalışır (OCCT'siz); planlanamayan özellik sayısı açıklamada."""
    y.uc_var(istemci)
    g = o.girdi("plan_engelli")
    plan = o.planla(g)
    n = len(plan.unplanned)
    assert n > 0
    J = y.indir(istemci, "plan_engelli")
    assert (J["dosya"], J["dogrulandi"]) == ("plan_engelli-1-dogrulanmadi.nc", False)
    beklenen = {y.ORNEK_VERI, y.DOGRULANMADI, f"(PLANLANAMAYAN OZELLIK SAYISI: {n})"}
    assert y.aciklamasiz(J["satirlar"], beklenen) == plan.gcode(g.lib)[0].splitlines()


@pytest.mark.parametrize("yol", ["gcode/1", "gcode/99", "gcode/-1", "gcode/0?lehce=yok"])
def test_k5_gecersiz_program_ya_da_lehce(istemci, yol):
    """`plan_engelli` tek programlı: olmayan program ve bilinmeyen lehçe istemci hatasıdır (4xx)."""
    y.uc_var(istemci)
    assert 400 <= istemci.get(f"{P}/plan_engelli/{yol}").status_code < 500


# ---------------------------------------------------------------- var olan uçlar yüklenen parçada


@occt
def test_ne_olurdu_ve_ac(istemci, adim):
    ad = y.yukle(istemci, adim("blok"))["ad"]
    r = istemci.post(f"{P}/{ad}/ne_olurdu", json={"takim_kapat": [1]})
    assert r.status_code == 200, r.text
    assert {"plan", "fark"} <= set(r.json())
    assert all(i["tool_id"] != 1 for i in r.json()["plan"]["islemler"])
    assert y.plan_al(istemci, ad) == r.json()["plan"]
    r = istemci.post(f"{P}/{ad}/ac", json={"bag": 0})
    assert r.status_code == 200, r.text
    assert r.json()["adres"].startswith("#/freze?is=")
    assert r.json()["adres"].split("is=")[1] in istemci.get("/api/isler").json()["isler"]


@occt
def test_torna_parcasi_tornada_acilir(istemci, adim):
    ad = y.yukle(istemci, adim("egik_mil"))["ad"]
    r = istemci.post(f"{P}/{ad}/ac", json={"bag": 0})
    assert r.status_code == 200, r.text
    assert r.json()["adres"].startswith("#/torna?is=")
    assert r.json()["adres"].split("is=")[1] in istemci.get("/api/isler").json()["isler"]


# ---------------------------------------------------------------- K6: hatalar


def _durum(istemci, ad: str) -> tuple:
    return y.satirlar(istemci), y.plan_al(istemci, ad)


def _hatali(r, kod: int) -> None:
    assert r.status_code == kod, r.text[:500]
    assert r.json()["detail"], "hata metni boş"


@occt
@pytest.mark.parametrize("dosya", ["parca.stl", "parca.iges", "parca.txt", "parca", "parca.step.exe"])
def test_k6_uzanti(istemci, adim, dosya):
    ad = y.yukle(istemci, adim("blok"))["ad"]
    once = _durum(istemci, ad)
    _hatali(y.yukle_yanit(istemci, adim("blok"), dosya), 422)
    assert _durum(istemci, ad) == once


@occt
def test_k6_bozuk_icerik(istemci, adim, tmp_path):
    """Bozuk base64, boş, STEP olmayan, yarım, katısız ve iki katılı dosya: 422, durum aynı."""
    import build123d as bd

    ad = y.yukle(istemci, adim("blok"))["ad"]
    once = _durum(istemci, ad)
    for icerik in ("%%% base64 değil %%%", "abc"):
        r = istemci.post(f"{P}/yukle", json={"dosya": "parca.step", "icerik": icerik})
        _hatali(r, 422)
    tam = adim("blok")
    iki = bd.Compound([bd.Box(10, 10, 10), bd.Pos(50, 0, 0) * bd.Box(10, 10, 10)])
    bozuklar = {
        "boş": b"",
        "metin": b"bu bir STEP dosyasi degil\n" * 20,
        "ikili": bytes(range(256)) * 8,
        "başlık": tam[:300],
        "katısız": y.sekil_step(bd.Face.make_rect(10, 20), tmp_path),
        "iki katı": y.sekil_step(iki, tmp_path),
    }
    for neden, b in bozuklar.items():
        r = y.yukle_yanit(istemci, b)
        assert r.status_code == 422, (neden, r.status_code, r.text[:300])
        assert isinstance(r.json()["detail"], str) and r.json()["detail"].strip(), neden
    assert _durum(istemci, ad) == once
    # Hatalı yüklemeler parça hakkı tüketmez
    assert len([s for s in y.satirlar(istemci) if "kurulum" in s]) == 1


def test_k6_buyuk_dosya_413(istemci):
    """50 MB'ın (ikilik tanımıyla da) üstü → 413."""
    y.uc_var(istemci)
    icerik = base64.b64encode(bytes(50 * 1024 * 1024 + 1)).decode("ascii")
    r = istemci.post(f"{P}/yukle", json={"dosya": "parca.step", "icerik": icerik})
    assert r.status_code == 413
    assert r.json()["detail"]
    assert not [s for s in y.satirlar(istemci) if "kurulum" in s]


@pytest.mark.parametrize(
    "yontem, yol, govde",
    [
        ("get", "", None),
        ("get", "/ag", None),
        ("get", "/gcode/0", None),
        ("post", "/kurulum", {"ust": 3}),
        ("post", "/ne_olurdu", {}),
        ("post", "/dogrula", None),
        ("post", "/ac", {"bag": 0}),
    ],
)
def test_k6_bilinmeyen_ad_404(istemci, yontem, yol, govde):
    y.uc_var(istemci)
    r = getattr(istemci, yontem)(f"{P}/parcam_99{yol}", **({} if govde is None else {"json": govde}))
    assert r.status_code == 404


@occt
def test_k6_occt_yok_503(istemci, adim, monkeypatch):
    """build123d kurulu değilken yükleme 503 (kurulum denetimi `find_spec` ya da import ile olabilir)."""
    import geometry.part

    icerik = adim("blok")
    monkeypatch.setitem(sys.modules, "build123d", None)
    monkeypatch.setattr(geometry.part, "bd", None)
    _hatali(y.yukle_yanit(istemci, icerik), 503)


@occt
@pytest.mark.parametrize(
    "govde",
    [
        '{"tur": "torna"}',  # dönel değil
        '{"tur": "lazer"}',
        '{"yon": "+w"}',
        '{"yon": "z"}',
        '{"yon": ""}',
        '{"yan": -0.5}',
        '{"ust": -1}',
        '{"alt": -1e-3}',
        '{"yan": NaN}',
        '{"ust": Infinity}',
        '{"alt": 1e999}',
        '{"yon": "-z", "ust": 5, "alt": -1}',  # yarısı geçerli: hiçbiri uygulanmaz
    ],
)
def test_k6_gecersiz_kurulum(istemci, adim, govde):
    ad = y.yukle(istemci, adim("blok"))["ad"]
    once = _durum(istemci, ad)
    r = istemci.post(f"{P}/{ad}/kurulum", content=govde, headers={"content-type": "application/json"})
    _hatali(r, 422)
    if "torna" in govde:
        assert isinstance(r.json()["detail"], str)
    assert _durum(istemci, ad) == once


@occt
@pytest.mark.parametrize("yon", ["+x", "-y"])
def test_k6_tornada_freze_yonu(istemci, adim, yon):
    """Tornada yalnız +z / −z."""
    ad = y.yukle(istemci, adim("mil"))["ad"]
    once = _durum(istemci, ad)
    _hatali(istemci.post(f"{P}/{ad}/kurulum", json={"yon": yon}), 422)
    assert _durum(istemci, ad) == once


# ---------------------------------------------------------------- K7: gizlilik


@occt
def test_k7_gecici_dosya_silinir(istemci, adim, tmp_path, monkeypatch):
    """Geçici klasör yönlendirilir: yükleme sonrası (başarı ve hata) içinde hiçbir şey kalmaz."""
    icerik = adim("blok")
    gecici = tmp_path / "gecici"
    gecici.mkdir()
    calisma = tmp_path / "calisma"
    calisma.mkdir()
    for k in ("TMPDIR", "TEMP", "TMP"):
        monkeypatch.setenv(k, str(gecici))
    monkeypatch.setattr(tempfile, "tempdir", str(gecici))
    monkeypatch.chdir(calisma)

    from geometry.part import Part

    okunan = []
    gercek = Part.from_step.__func__

    def izle(cls, path, *a, **k):
        okunan.append(str(path))
        return gercek(cls, path, *a, **k)

    monkeypatch.setattr(Part, "from_step", classmethod(izle))

    ad = y.yukle(istemci, icerik, "gizli_parca.step")["ad"]
    assert list(gecici.rglob("*")) == []
    assert all(s.startswith(str(gecici)) for s in okunan)
    for b in (b"bozuk", icerik[:2000]):
        assert y.yukle_yanit(istemci, b).status_code == 422
        assert list(gecici.rglob("*")) == []
    # Parça bellekte: dosya silindikten sonra da plan, ağ ve kurulum çalışır
    y.kur(istemci, ad, ust=4)
    y.plan_al(istemci, ad)
    y.ag_olculeri(istemci, ad)
    y.indir(istemci, ad)
    assert list(gecici.rglob("*")) == []
    assert list(calisma.rglob("*")) == []


@occt
def test_k7_sifirla(istemci, adim):
    hazir = y.satirlar(istemci)
    ad = y.yukle(istemci, adim("blok"))["ad"]
    assert istemci.get(f"{P}/{ad}/ag").status_code == 200
    assert istemci.post("/api/sifirla").status_code == 200
    for yol in ("", "/ag", "/gcode/0"):
        assert istemci.get(f"{P}/{ad}{yol}").status_code == 404, yol
    assert istemci.post(f"{P}/{ad}/kurulum", json={"ust": 3}).status_code == 404
    assert y.satirlar(istemci) == hazir


# ---------------------------------------------------------------- K8: hazır örnekler değişmedi


def _hazir_satirlar() -> list[dict]:
    """SPEC 47a + `parca` alanı: 47d öncesi yanıtın aynısı (metinler örnek modülünden)."""
    po = importlib.import_module("tezgah.ekranlar._plan_ornekler")
    return [
        {
            "ad": ad,
            "tur": tur,
            "aciklama": po.ACIKLAMA[ad],
            "hazir": po.hazir(ad) is None,
            "neden": po.hazir(ad),
            "parca": parca,
        }
        for ad, tur, parca in (
            ("plan_blogu", "freze", True),
            ("plan_engelli", "freze", False),
            ("plan_mili", "torna", True),
        )
    ]


def test_k8_ornek_satirlari(istemci):
    assert y.satirlar(istemci) == _hazir_satirlar()


@occt
def test_k8_yukleme_ornekleri_etkilemez(istemci, adim):
    """Yükleme ve kurulum değişikliği hazır örneklerin satırlarını ve planlarını değiştirmez; planlar
    doğrudan SPEC 29 özetiyle, torna programı eski takım değiştirme noktasıyla (50, 80) aynı."""
    once = {ad: y.plan_al(istemci, ad) for ad in ("plan_blogu", "plan_engelli", "plan_mili")}
    for parca in ("blok", "mil"):
        ad = y.yukle(istemci, adim(parca))["ad"]
        y.kur(istemci, ad, yan=4, ust=5)
        y.plan_al(istemci, ad)
    assert y.satirlar(istemci)[:3] == _hazir_satirlar()
    for ad, P_ in once.items():
        assert y.plan_al(istemci, ad) == P_
        g = o.girdi(ad)
        plan = o.planla(g)
        assert o.ozet_satirlari(P_) == o.jt(plan.summary())
        if g.tur == "torna":
            assert P_["gcode"] == [plan.gcode(spindle="M3", tool_change=(50, 80)).splitlines()]
        else:
            assert P_["gcode"] == [p.splitlines() for p in plan.gcode(g.lib)]


@occt
def test_yanitlar_sonlu_json(istemci, adim):
    """Satır ve plan yanıtlarında NaN / sonsuz yok (altın kural 5)."""

    def sonlu(x) -> bool:
        if isinstance(x, dict):
            return all(map(sonlu, x.values()))
        if isinstance(x, list):
            return all(map(sonlu, x))
        return not isinstance(x, float) or math.isfinite(x)

    for parca in ("blok", "egik_mil"):
        s = y.yukle(istemci, adim(parca))
        assert sonlu(s) and sonlu(json.loads(istemci.get(f"{P}/{s['ad']}").text))
