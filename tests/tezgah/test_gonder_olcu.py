"""SPEC 63 / SPEC 30 — "Tezgâha gönder": takım boyu, iş sıfırı, eksen kursu ve G53 çekilme uçları.

Testler yalnız SPEC 30, SPEC 63 ve uç sözleşmesinden (proje dosyası gonder-ekrani/sozlesme-takim-boyu.md)
yazıldı; uçların gövdesi okunmadı. Sözleşme (kök: /api/ekran/freze):
- GET /gonder/hedefler: kontrolorler satırında `cekilme`.
- POST /gonder/hedef: isteğe bağlı `kurs`, `tool_change_z`.
- GET /{is}/gonder/olcu?tezgah= →
  {sema, takimlar: [{T, ad, kesici_boy, boy}], boy_gerekli, sifir_gerekli, wcs}.
- onizle?olcu=<JSON> ve gonder gövdesinde `olcu`: {boylar: {"T": L}, sifir: [x, y, z] | null}.

Teori (SPEC 30): L iş mili ölçü hattından takım ucuna. Ölçü hattının makine Z'si `z + G54_z + L`;
GRBL'de G54 ilk takımla ölçülür ve fark G43.1 ile verilir: `z + G54_z + L_T − L_ilk`.
flans-plakasi (tezgah/isler.py) program aralıkları: x [−11, 131] (alın frezesinin taşması), y [0, 80],
z üst 5 (güvenli Z, her takım), z alt T1 0, T2 −8, T3 −6, T4 −10. Sınırlar buradan elle hesaplanır.
Gönderme hedefi hep geçici klasördür.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from fastapi.testclient import TestClient  # noqa: E402

from tezgah.sunucu import uygulama  # noqa: E402

KOK = "/api/ekran/freze"
IS = "flans-plakasi"
KURS = {"x": [-400, 400], "y": [-250, 250], "z": [-500, 0]}
BOYLAR = {"1": 120, "2": 95.5, "3": 140, "4": 110}
SIFIR = [-200, -100, -450]
KESICI_BOY = 30.0  # flans-plakasi takımlarının hepsi
CEKILME = {"fanuc": True, "haas": True, "heidenhain": True, "grbl": False, "sinumerik": False}
ADLI = ("grbl", "sinumerik", "heidenhain")  # dosya adı kullanıcıdan gelen diller (SPEC 63 §2)
TABLOLU = [k for k in CEKILME if k != "grbl"]  # takım boyu tezgâhın tablosunda duran diller


@pytest.fixture
def ortam(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    klasor = tmp_path / "tezgah"
    klasor.mkdir()
    yp = tmp_path / "yerel_parcalar"
    return {
        "klasor": klasor,
        "hedefler": yp / "dnc-hedefleri.json",
        "kayit": yp / "gonderim-kaydi.jsonl",
    }


@pytest.fixture
def istemci() -> TestClient:
    return TestClient(uygulama(dist=None))


def hedef_ekle(istemci, ortam, kontrolor="fanuc", **kw):
    d = {
        "ad": "DIK-1",
        "kontrolor": kontrolor,
        "klasor": str(ortam["klasor"]),
        "rpm_max": 12_000,
        "feed_max": 10_000,
        "tool_slots": None if kontrolor == "grbl" else 20,
    }
    return istemci.post(f"{KOK}/gonder/hedef", json={**d, **kw})


def ekle(istemci, ortam, kontrolor="fanuc", **kw) -> dict:
    r = hedef_ekle(istemci, ortam, kontrolor, **kw)
    assert r.status_code == 200, r.text
    return r.json()


def olcu(boylar=BOYLAR, sifir=SIFIR) -> dict:
    return {"boylar": boylar, "sifir": sifir}


def onizle(istemci, o=None, kontrolor="fanuc"):
    """`o`: ölçü sözlüğü, ham JSON metni ya da None (parametre hiç gönderilmez)."""
    p = {"tezgah": "DIK-1", "program_no": 12}
    if kontrolor in ADLI:
        p["dosya_adi"] = "CEP_1"
    if o is not None:
        p["olcu"] = o if isinstance(o, str) else json.dumps(o)
    return istemci.get(f"{KOK}/{IS}/gonder/onizle", params=p)


def gonder(istemci, o=None, kontrolor="fanuc", **kw):
    d = {"tezgah": "DIK-1", "operator": "operator1", "program_no": 12, **kw}
    if kontrolor in ADLI:
        d["ad"] = "CEP_1"
    if o is not None:
        d["olcu"] = o
    # json.dumps: NaN / Infinity de gövdeye yazılabilsin (httpx'in json= yolu reddeder)
    return istemci.post(
        f"{KOK}/{IS}/gonder", content=json.dumps(d), headers={"content-type": "application/json"}
    )


def olcu_iste(istemci) -> dict:
    r = istemci.get(f"{KOK}/{IS}/gonder/olcu", params={"tezgah": "DIK-1"})
    assert r.status_code == 200, r.text
    return r.json()


def reddedildi(r) -> str:
    """422 ve kullanıcıya gösterilecek boş olmayan metin."""
    assert r.status_code == 422, r.text
    d = r.json()["detail"]
    assert isinstance(d, str) and d.strip()
    return d


def yazilmadi(ortam) -> bool:
    return list(ortam["klasor"].rglob("*")) == [] and not ortam["kayit"].exists()


def satirlar(metin: str) -> list[str]:
    """Blok numarası (`N10 ` ya da Heidenhain'de `10 `) atılmış program satırları."""
    return [re.sub(r"^N?\d+ +", "", s).strip() for s in metin.splitlines()]


# ------------------------------------------------------------------ tezgâh tanımı: kurs ve çekilme


def test_kontrolor_satirinda_cekilme(ortam, istemci):
    r = istemci.get(f"{KOK}/gonder/hedefler")
    assert r.status_code == 200, r.text
    assert {k["kontrolor"]: k["cekilme"] for k in r.json()["kontrolorler"]} == CEKILME


@pytest.mark.parametrize("z", [0, -500, -120.5])
def test_cekilme_kurs_icinde_kabul(ortam, istemci, z):
    assert ekle(istemci, ortam, kurs=KURS, tool_change_z=z)["hata"] is None


@pytest.mark.parametrize(
    ("kontrolor", "kw"),
    [
        ("fanuc", {"tool_change_z": 0}),  # kurssuz: konumu denetlenemeyen G53 yazılmaz (SPEC 30)
        ("fanuc", {"kurs": KURS, "tool_change_z": 0.1}),
        ("fanuc", {"kurs": KURS, "tool_change_z": -500.1}),
        ("grbl", {"kurs": KURS, "tool_change_z": 0}),
        ("sinumerik", {"kurs": KURS, "tool_change_z": 0}),
        ("fanuc", {"kurs": {**KURS, "z": [0, -500]}}),  # SPEC 30 K4: min ≥ max
        ("fanuc", {"kurs": {**KURS, "x": [400, 400]}}),
    ],
    ids=["kurssuz", "ustunde", "altinda", "grbl", "sinumerik", "z-ters", "x-bos"],
)
def test_gecersiz_kurs_ya_da_cekilme_422_tezgah_eklenmez(ortam, istemci, kontrolor, kw):
    reddedildi(hedef_ekle(istemci, ortam, kontrolor, **kw))
    assert not ortam["hedefler"].exists() or json.loads(ortam["hedefler"].read_text("utf-8")) == {
        "tezgahlar": {}
    }
    assert istemci.get(f"{KOK}/gonder/hedefler").json()["tezgahlar"] == []


# ------------------------------------------------------------------ hangi ölçü gerekli


@pytest.mark.parametrize("kurslu", [False, True], ids=["kurssuz", "kurslu"])
@pytest.mark.parametrize("kontrolor", list(CEKILME))
def test_olcu_ucu(ortam, istemci, kontrolor, kurslu):
    ekle(istemci, ortam, kontrolor, **({"kurs": KURS} if kurslu else {}))
    j = olcu_iste(istemci)
    assert "sema" in j
    assert [t["T"] for t in j["takimlar"]] == [1, 2, 3, 4]  # program sırası
    for t in j["takimlar"]:
        assert isinstance(t["ad"], str) and t["ad"]
        assert t["kesici_boy"] == KESICI_BOY
        assert t["boy"] is None
    assert j["boy_gerekli"] is (kurslu or kontrolor == "grbl")
    assert j["sifir_gerekli"] is kurslu
    assert j["wcs"] == "G54"


@pytest.mark.parametrize(
    "o",
    [
        None,
        olcu(boylar={}),
        olcu(boylar=None),
        olcu(sifir=None),
        {"boylar": BOYLAR},
        {"sifir": SIFIR},
        olcu(boylar={k: v for k, v in BOYLAR.items() if k != "3"}),
        olcu(boylar={**BOYLAR, "5": 100}),
        olcu(boylar={"1": 120, "2": 95.5, "3": 140, "5": 110}),
        olcu(boylar={**BOYLAR, "2": 30}),  # kesici boyuna eşit: takım tutucusuz olamaz
        olcu(boylar={**BOYLAR, "2": 29.9}),
        olcu(boylar={**BOYLAR, "2": 0}),
        olcu(boylar={**BOYLAR, "2": -95.5}),
        olcu(boylar={**BOYLAR, "2": "abc"}),
        olcu(boylar={**BOYLAR, "2": None}),
        olcu(boylar={**BOYLAR, "2": float("nan")}),
        olcu(boylar={**BOYLAR, "2": float("inf")}),
        olcu(boylar=[120, 95.5, 140, 110]),
        olcu(sifir=[-200, -100]),
        olcu(sifir=[-200, -100, -450, 0]),
        olcu(sifir=[-200, None, -450]),
        olcu(sifir=[-200, "abc", -450]),
        olcu(sifir=[-200, -100, float("nan")]),
        olcu(sifir="G54"),
    ],
    ids=[
        "hic-yok",
        "boylar-bos",
        "boylar-null",
        "sifir-null",
        "sifir-yok",
        "boylar-yok",
        "eksik-takim",
        "fazla-takim",
        "yanlis-takim",
        "kesici-boya-esit",
        "kesici-boydan-kisa",
        "sifir-boy",
        "eksi-boy",
        "metin-boy",
        "null-boy",
        "nan-boy",
        "inf-boy",
        "liste-boylar",
        "iki-eksen",
        "dort-eksen",
        "null-eksen",
        "metin-eksen",
        "nan-eksen",
        "metin-sifir",
    ],
)
def test_eksik_ya_da_bozuk_olcu_422(ortam, istemci, o):
    ekle(istemci, ortam, kurs=KURS)
    r = onizle(istemci, o)
    reddedildi(r)
    r = gonder(istemci, o)
    assert r.status_code == 422, r.text
    assert yazilmadi(ortam)


@pytest.mark.parametrize("ham", ["{", "[]", "120", "null"])
def test_onizlemede_bozuk_olcu_metni_422(ortam, istemci, ham):
    ekle(istemci, ortam, kurs=KURS)
    reddedildi(onizle(istemci, ham))
    assert yazilmadi(ortam)


def test_kesici_boydan_az_uzun_takim_gecer(ortam, istemci):
    ekle(istemci, ortam, kurs=KURS)
    r = onizle(istemci, olcu(boylar={**BOYLAR, "2": 30.1}))
    assert r.status_code == 200, r.text


# ------------------------------------------------------------------ kurs denetimi


@pytest.mark.parametrize("kontrolor", list(CEKILME))
def test_kurs_icinde_onizlenen_program_gonderilir(ortam, istemci, kontrolor):
    ekle(istemci, ortam, kontrolor, kurs=KURS)
    r = onizle(istemci, olcu(), kontrolor)
    assert r.status_code == 200, r.text
    o = r.json()
    assert yazilmadi(ortam)
    g = gonder(istemci, olcu(), kontrolor, ozet=o["ozet"])
    assert g.status_code == 200, g.text
    b = Path(g.json()["yol"]).read_bytes()
    assert hashlib.sha256(b).hexdigest() == o["ozet"]
    assert b.decode("ascii").splitlines() == o["metin"].splitlines()
    assert len(ortam["kayit"].read_text(encoding="utf-8").splitlines()) == 1


@pytest.mark.parametrize("kontrolor", TABLOLU)
@pytest.mark.parametrize(
    ("sifir", "eksen", "deger"),
    [
        ([-200, -100, -60], "Z", "65"),  # başlangıç: 5 − 60 + 120
        ([300, -100, -450], "X", "431"),  # 131 + 300
    ],
    ids=["z", "x"],
)
def test_kurs_disi_422_eksen_ve_deger(ortam, istemci, kontrolor, sifir, eksen, deger):
    ekle(istemci, ortam, kontrolor, kurs=KURS)
    for r in (onizle(istemci, olcu(sifir=sifir), kontrolor), gonder(istemci, olcu(sifir=sifir), kontrolor)):
        d = reddedildi(r)
        assert re.search(rf"\b{eksen}\b", d, re.IGNORECASE), d
        assert re.search(rf"(?<![\d.]){deger}(?:[.,]0+)?(?![\d.,]*\d)", d), d
    assert yazilmadi(ortam)


# Son geçen iş sıfırı ve ondan 0.1 mm ötesi. Z'yi en uzun takım (T3) üstte, en kısa (T2, z = −8) altta
# sınırlar; boylar takımlara yanlış dağıtılırsa ya da tek boy kullanılırsa bu sınırlar kayar.
TABLOLU_SINIR = [
    ([-389, -100, -450], [-389.1, -100, -450]),  # −11 + x = −400
    ([269, -100, -450], [269.1, -100, -450]),  # 131 + x = 400
    ([-200, -250, -450], [-200, -250.1, -450]),  # 0 + y = −250
    ([-200, 170, -450], [-200, 170.1, -450]),  # 80 + y = 250
    ([-200, -100, -145], [-200, -100, -144.9]),  # T3: 5 + z + 140 = 0
    ([-200, -100, -587.5], [-200, -100, -587.6]),  # T2: −8 + z + 95.5 = −500
]
GRBL_SINIR = [
    ([-200, -100, -25], [-200, -100, -24.9]),  # T3: 5 + z + (140 − 120) = 0
    ([-200, -100, -467.5], [-200, -100, -467.6]),  # T2: −8 + z + (95.5 − 120) = −500
]


@pytest.mark.parametrize(
    ("kontrolor", "gecer", "kalir"),
    [("fanuc", *s) for s in TABLOLU_SINIR]
    + [("heidenhain", *s) for s in TABLOLU_SINIR[-2:]]
    + [("grbl", *s) for s in GRBL_SINIR],
)
def test_kurs_siniri(ortam, istemci, kontrolor, gecer, kalir):
    ekle(istemci, ortam, kontrolor, kurs=KURS)
    r = onizle(istemci, olcu(sifir=gecer), kontrolor)
    assert r.status_code == 200, r.text
    reddedildi(onizle(istemci, olcu(sifir=kalir), kontrolor))


# ------------------------------------------------------------------ takım değişiminde çekilme


@pytest.mark.parametrize(
    ("kontrolor", "cekilme", "degisim"),
    [
        ("fanuc", r"G53 G0 Z0\.?0*", r"T0?([1-4]) M0?6"),
        ("haas", r"G53 G0 Z0\.?0*", r"T0?([1-4]) M0?6"),
        ("heidenhain", r"L Z\+0(?:\.0+)? R0 FMAX M91", r"TOOL CALL ([1-4])\b.*"),
    ],
)
def test_her_takim_degisiminden_once_cekilir(ortam, istemci, kontrolor, cekilme, degisim):
    ekle(istemci, ortam, kontrolor, kurs=KURS, tool_change_z=0)
    r = onizle(istemci, olcu(), kontrolor)
    assert r.status_code == 200, r.text
    olaylar = []
    for s in satirlar(r.json()["metin"]):
        if re.fullmatch(cekilme, s):
            olaylar.append("cekil")
        elif m := re.fullmatch(degisim, s):
            olaylar.append(int(m[1]))
    assert olaylar == ["cekil", 1, "cekil", 2, "cekil", 3, "cekil", 4]


@pytest.mark.parametrize("kontrolor", ["fanuc", "haas", "heidenhain"])
def test_cekilme_verilmezse_makine_koordinati_yazilmaz(ortam, istemci, kontrolor):
    ekle(istemci, ortam, kontrolor, kurs=KURS)
    r = onizle(istemci, olcu(), kontrolor)
    assert r.status_code == 200, r.text
    assert not re.search(r"\b(G53|M91)\b", r.json()["metin"])


# ------------------------------------------------------------------ GRBL: G43.1


def g43_1(metin: str) -> list[float]:
    return [float(m[1]) for s in satirlar(metin) if (m := re.search(r"\bG43\.1 Z(-?\d*\.?\d+|-?\d+\.)", s))]


@pytest.mark.parametrize("kurslu", [False, True], ids=["kurssuz", "kurslu"])
def test_grbl_boy_farki(ortam, istemci, kurslu):
    ekle(istemci, ortam, "grbl", **({"kurs": KURS} if kurslu else {}))
    o = olcu(sifir=SIFIR if kurslu else None)
    r = onizle(istemci, o, "grbl")
    assert r.status_code == 200, r.text
    assert g43_1(r.json()["metin"]) == pytest.approx([0, -24.5, 20, -10], abs=1e-9)
    assert gonder(istemci, o, "grbl", ozet=r.json()["ozet"]).status_code == 200


def test_grbl_kurssuz_boy_yoksa_422(ortam, istemci):
    ekle(istemci, ortam, "grbl")
    eksik = olcu(boylar={"1": 120, "2": 95.5, "3": 140}, sifir=None)
    for o in (None, eksik):
        reddedildi(onizle(istemci, o, "grbl"))
        reddedildi(gonder(istemci, o, "grbl"))
    assert yazilmadi(ortam)


def test_grbl_onizlemeden_sonra_boy_degisirse_yazilmaz(ortam, istemci):
    """Program boylara bağlıdır: kullanıcının onayladığı metin başka boylarla gönderilemez."""
    ekle(istemci, ortam, "grbl")
    ozet = onizle(istemci, olcu(sifir=None), "grbl").json()["ozet"]
    reddedildi(gonder(istemci, olcu(boylar={**BOYLAR, "2": 96}, sifir=None), "grbl", ozet=ozet))
    assert yazilmadi(ortam)


# ------------------------------------------------------------------ iş değişmez


@pytest.mark.parametrize("kontrolor", ["fanuc", "grbl"])
def test_gonderim_isi_degistirmez(ortam, istemci, kontrolor):
    once = istemci.get(f"/api/is/{IS}")
    assert once.status_code == 200
    ekle(istemci, ortam, kontrolor, kurs=KURS)
    assert onizle(istemci, olcu(), kontrolor).status_code == 200
    assert gonder(istemci, olcu(), kontrolor).status_code == 200
    reddedildi(gonder(istemci, olcu(sifir=[300, -100, -450]), kontrolor))
    assert istemci.get(f"/api/is/{IS}").json() == once.json()
    # girilen boylar işe yapışmaz: ölçüsüz istek yine reddedilir
    reddedildi(onizle(istemci, None, kontrolor))
