"""SPEC 62 K9 (ikinci aşama) — /api/ekran/komut uçları: /tutamaklar, /surukle, /surukle/ag, /uygula.

Yalnız SPEC 62 ve `tezgah/ekranlar/komut.py` iskeletinin sözleşmesinden yazıldı; gövdeler okunmadı. Beklenen
yanıtlar saf fonksiyonlardan (tutamak, fark) ve önbelleksiz `insa` + `plan_mill`'den hesaplanır; onların
doğruluğu kendi testlerindedir (test_tutamak, test_fark, test_artimli).
"""

from __future__ import annotations

import json
import math
from urllib.parse import quote

import pytest

pytest.importorskip("fastapi", reason="[web] kurulu değil (pip install -e .[web])")
pytest.importorskip("httpx", reason="[web] kurulu değil (pip install -e .[web])")
pytest.importorskip("build123d", reason='build123d kurulu değil (pip install -e ".[cad]")')

from tests.tezgah import deneyim_ornekleri as do  # noqa: E402
from tezgah import SEMA  # noqa: E402
from tezgah.fark import fark_json, islem_sureleri, plan_farki  # noqa: E402
from tezgah.komut import cozumle, yerlestir  # noqa: E402
from tezgah.model_kopru import ag_ikili  # noqa: E402
from tezgah.modelleme import insa  # noqa: E402
from tezgah.tutamak import surukle, tutamak_json, tutamaklar  # noqa: E402

pytestmark = pytest.mark.occt

KOMUT = "/api/ekran/komut"
MODEL = "/api/ekran/model"
SECIM = {"duzlem": {"tur": "XY", "ofset": "=kalinlik"}, "nokta": [50.0, 10.0]}
CEP5 = {"model_adi": "flans", "adim": "cep", "olcu": "mesafe", "deger": 5.0}


@pytest.fixture
def istemci():
    from fastapi.testclient import TestClient

    from tezgah.sunucu import uygulama

    c = TestClient(uygulama(dist=None))
    assert c.post("/api/sifirla").status_code == 200
    yield c
    c.post("/api/sifirla")


def json_tur(x):
    return json.loads(json.dumps(x, allow_nan=False))


def model(c) -> dict:
    y = c.get(f"{MODEL}/")
    assert y.status_code == 200, y.text
    return y.json()


def yaz(c, m: dict) -> None:
    y = c.put(f"{MODEL}/", json=m)
    assert y.status_code == 200, y.text


def geri_al_etiketi(c):
    return c.get("/api/proje").json()["geri_al"]


def beklenen_fark(eski: dict, yeni: dict) -> dict:
    """Ekranın sabitleriyle (örnek kütüphane, AlMg3, 1 mm pay) önbelleksiz fark."""
    lib = do.ornek_kutuphane()
    a, b = do.tam_plan(eski, lib)[1], do.tam_plan(yeni, lib)[1]
    return json_tur(fark_json(plan_farki(a, b, islem_sureleri(a), islem_sureleri(b))))


def hatali(y, kod: int) -> None:
    assert y.status_code == kod, y.text
    assert y.json()["detail"]


# --- GET /tutamaklar -----------------------------------------------------------------------------------


@pytest.mark.parametrize("k", [None, 0, 1, 2, 4])
def test_tutamaklar_ucu(istemci, k):
    m = model(istemci)
    y = istemci.get(f"{KOMUT}/tutamaklar", params={} if k is None else {"k": k})
    assert y.status_code == 200, y.text
    beklenen = json_tur([tutamak_json(t) for t in tutamaklar(m, k)])
    assert y.json() == {"sema": SEMA, "model_adi": "flans", "tutamaklar": beklenen}
    assert model(istemci) == m


def test_tutamaklar_guncel_modeli_izler(istemci):
    yaz(istemci, {**do.flans(cep_derinligi=5), "ad": "baska"})
    J = istemci.get(f"{KOMUT}/tutamaklar", params={"k": 4}).json()
    assert J["model_adi"] == "baska" and J["tutamaklar"][0]["deger"] == 5.0


@pytest.mark.parametrize("k", [-1, 7])
def test_tutamaklar_k_araligi(istemci, k):
    hatali(istemci.get(f"{KOMUT}/tutamaklar", params={"k": k}), 422)


# --- POST /surukle -------------------------------------------------------------------------------------


def test_surukle_onizleme(istemci):
    """Karar 5: bağlı ölçüde parametre değişir. Model ve geri al yığını aynı kalır."""
    m = model(istemci)
    etiket = geri_al_etiketi(istemci)
    y = istemci.post(f"{KOMUT}/surukle", json={**CEP5, "sira": 7})
    assert y.status_code == 200, y.text
    J = y.json()
    assert set(J) == {"sema", "sira", "model", "degisen", "fark", "plan_hata"}
    assert (J["sema"], J["sira"], J["plan_hata"]) == (SEMA, 7, None)
    yeni, degisen = surukle(m, "cep", "mesafe", 5.0)
    assert J["model"] == json_tur(yeni)
    assert J["degisen"] == degisen == {"tur": "parametre", "ad": "cep_derinligi", "eski": 8.0, "yeni": 5.0}
    assert J["fark"] == beklenen_fark(m, yeni)
    assert J["fark"]["dt"] < 0  # daha sığ cep daha kısa sürer
    assert model(istemci) == m
    assert geri_al_etiketi(istemci) == etiket


def test_surukle_farki_hep_guncel_modele_gore(istemci):
    """Ardışık önizlemeler birikmez: her fark sunucudaki (değişmemiş) modele göredir."""
    m = model(istemci)
    for sira, deger in enumerate((5.0, 3.0, 8.0), start=1):
        J = istemci.post(f"{KOMUT}/surukle", json={**CEP5, "deger": deger, "sira": sira}).json()
        assert J["sira"] == sira
        assert J["degisen"]["eski"] == 8.0 and J["degisen"]["yeni"] == deger
        assert J["fark"] == beklenen_fark(m, surukle(m, "cep", "mesafe", deger)[0])
    assert J["fark"]["dt"] == 0.0
    assert {i["durum"] for i in J["fark"]["islemler"]} == {"ayni"}


def test_surukle_duz_olcu_ve_planlanamayan(istemci):
    """Örnek kütüphanede T2 = Ø5 matkabın AlMg3 verisi yok: kod takim_yok → kesme_verisi_yok."""
    istek = {"model_adi": "flans", "adim": "delikler", "olcu": "d", "deger": 5, "sira": 1}
    J = istemci.post(f"{KOMUT}/surukle", json=istek).json()
    assert J["degisen"] == {"tur": "olcu", "ad": "delikler/d", "eski": 6.6, "yeni": 5.0}
    assert J["model"]["adimlar"][5]["d"] == 5.0
    P = J["fark"]["planlanamayan"]
    delikler = {f"holes[{i}]" for i in range(4)}
    assert {(u["feature"], u["code"]) for u in P["yeni"]} == {(d, "kesme_verisi_yok") for d in delikler}
    assert {(u["feature"], u["code"]) for u in P["giden"]} == {(d, "takim_yok") for d in delikler}


def test_surukle_plansiz(istemci):
    J = istemci.post(f"{KOMUT}/surukle", json={**CEP5, "sira": 2, "plan": False}).json()
    assert J["fark"] is None and J["plan_hata"] is None
    assert J["sira"] == 2
    assert J["model"]["parametreler"]["cep_derinligi"] == 5.0


def test_surukle_plan_hatasi(istemci, monkeypatch):
    """Katı kurulur, plan CamError verir → 200, fark null, plan_hata nedeni. Hata, boş malzeme adıyla
    üretilir (SPEC 29: CamError); gerçek bir geometri hatası plan düzeldikçe testi geçersiz kılardı."""
    from tezgah.ekranlar import komut

    monkeypatch.setattr(komut, "MALZEME", "")
    y = istemci.post(f"{KOMUT}/surukle", json={**CEP5, "sira": 1})
    assert y.status_code == 200, y.text
    J = y.json()
    assert J["fark"] is None
    assert "malzeme" in J["plan_hata"]
    assert J["model"]["parametreler"]["cep_derinligi"] == 5.0


@pytest.mark.parametrize(
    "ek",
    [
        {"adim": "yok"},
        {"olcu": "yok"},
        {"deger": 0.0},
        {"deger": -3.0},
    ],
    ids=["adim", "olcu", "sifir", "eksi"],
)
@pytest.mark.parametrize("uc", ["surukle", "surukle/ag"])
def test_surukle_gecersiz_422(istemci, uc, ek):
    m = model(istemci)
    hatali(istemci.post(f"{KOMUT}/{uc}", json={**CEP5, "sira": 1, **ek}), 422)
    assert model(istemci) == m


@pytest.mark.parametrize("uc", ["surukle", "surukle/ag"])
def test_surukle_kilitli_422(istemci, uc):
    m = do.flans()
    m["adimlar"][3]["mesafe"] = "=cep_derinligi/2"
    yaz(istemci, m)
    hatali(istemci.post(f"{KOMUT}/{uc}", json={**CEP5, "sira": 1}), 422)


@pytest.mark.parametrize("plan", [True, False])
def test_surukle_kurulamayan_422(istemci, plan):
    """Ø6.6 havşalı delik (havşa 12) Ø13'e sürüklenirse havşa çapı delikten küçük kalır: katı kurulamaz."""
    m = do.delik_ekle(do.flans(), 6.6, cesit="havsa", csk_d=12.0, csk_angle=90.0)
    yaz(istemci, m)
    istek = {"model_adi": "flans", "adim": "komut_1", "olcu": "d", "deger": 13.0}
    hatali(istemci.post(f"{KOMUT}/surukle", json={**istek, "sira": 1, "plan": plan}), 422)
    hatali(istemci.post(f"{KOMUT}/surukle/ag", json=istek), 422)
    assert model(istemci) == json_tur(m)


def test_model_adi_404(istemci):
    m = model(istemci)
    ad = {"model_adi": "eski-model"}
    hatali(istemci.post(f"{KOMUT}/surukle", json={**CEP5, "sira": 1, **ad}), 404)
    hatali(istemci.post(f"{KOMUT}/surukle/ag", json={**CEP5, **ad}), 404)
    adim = cozumle("Ø10 delik, 5 derin").adim
    hatali(istemci.post(f"{KOMUT}/uygula", json={"adim": adim, "secim": SECIM, **ad}), 404)
    assert model(istemci) == m


# --- POST /surukle/ag ----------------------------------------------------------------------------------


@pytest.mark.parametrize("k", [None, 2, 4, 6])
def test_surukle_ag(istemci, k):
    """Önizleme modelinin ilk k adımının ağı, bayt bayt (canlı katı = bırakınca gelecek katı)."""
    m = model(istemci)
    etiket = geri_al_etiketi(istemci)
    y = istemci.post(f"{KOMUT}/surukle/ag", json=CEP5 if k is None else {**CEP5, "k": k})
    assert y.status_code == 200, y.text
    assert y.headers["content-type"] == "application/octet-stream"
    yeni, _ = surukle(m, "cep", "mesafe", 5.0)
    assert y.content == ag_ikili(insa(yeni, k)[0])
    assert model(istemci) == m and geri_al_etiketi(istemci) == etiket


def test_surukle_ag_birakinca_ayni(istemci):
    """/surukle'nin modeli PUT edilince GET /ag önizleme ağıyla aynıdır; geri al tek adımdır."""
    m = model(istemci)
    ag = istemci.post(f"{KOMUT}/surukle/ag", json=CEP5).content
    J = istemci.post(f"{KOMUT}/surukle", json={**CEP5, "sira": 1}).json()
    yaz(istemci, J["model"])
    assert istemci.get(f"{MODEL}/ag").content == ag
    assert istemci.post("/api/proje/geri-al").status_code == 200
    assert model(istemci) == m


def test_surukle_ag_kati_yoksa_422(istemci):
    """İlk adım yalnız eskiz: gösterilecek katı yok (sessiz boş ağ yok)."""
    hatali(istemci.post(f"{KOMUT}/surukle/ag", json={**CEP5, "k": 1}), 422)


# --- POST /uygula --------------------------------------------------------------------------------------


def test_uygula(istemci):
    """cozumle → uygula: Ø10 × 5 kör delik; hacim π·d²/4·t azalır, fark planlanamayan yeni deliği söyler
    (örnek kütüphanede Ø10 matkap yok), geri al tek adımda eski modele döner."""
    m = model(istemci)
    adim = istemci.post(f"{KOMUT}/cozumle", json={"metin": "Ø10 delik, 5 derin"}).json()["adim"]
    govde = {"model_adi": "flans", "adim": adim, "secim": SECIM}
    etiket = "Ø10 delik, 5 derin"
    y = istemci.post(f"{KOMUT}/uygula", json=govde, headers={"X-Tezgah-Etiket": quote(etiket)})
    assert y.status_code == 200, y.text
    J = y.json()
    assert set(J) == {"sema", "model", "fark"} and J["sema"] == SEMA
    yeni = {**m, "adimlar": m["adimlar"] + yerlestir(adim, SECIM, m)}
    assert J["model"] == json_tur(yeni) == model(istemci)
    assert insa(m)[0].volume - insa(J["model"])[0].volume == pytest.approx(math.pi * 25 * 5, rel=1e-6)
    assert J["fark"] == beklenen_fark(m, yeni)
    assert [(u["feature"], u["code"]) for u in J["fark"]["planlanamayan"]["yeni"]] == [
        ("holes[4]", "takim_yok")
    ]
    assert geri_al_etiketi(istemci) == etiket
    assert istemci.post("/api/proje/geri-al").status_code == 200
    assert model(istemci) == m


def test_uygula_secimsiz_422(istemci):
    """KomutError gövdesi /cozumle ile aynı: üst düzeyde detail, oneriler, okumalar."""
    m, etiket = model(istemci), geri_al_etiketi(istemci)
    adim = cozumle("Ø10 delik, 5 derin").adim
    y = istemci.post(f"{KOMUT}/uygula", json={"model_adi": "flans", "adim": adim})
    assert y.status_code == 422, y.text
    J = y.json()
    assert "Önce bir yüz seçin" in J["detail"]
    assert isinstance(J["oneriler"], list) and isinstance(J["okumalar"], list)
    assert model(istemci) == m and geri_al_etiketi(istemci) == etiket


def test_uygula_kurulamayan_422(istemci):
    """Havşa çapı (8) delikten (10) küçük: katı kurulamaz, model ve geri al yığını değişmez."""
    m, etiket = model(istemci), geri_al_etiketi(istemci)
    adim = {"tur": "delik", "cesit": "havsa", "d": 10.0, "derinlik": None, "csk_d": 8.0, "csk_angle": 90.0}
    y = istemci.post(f"{KOMUT}/uygula", json={"model_adi": "flans", "adim": adim, "secim": SECIM})
    hatali(y, 422)
    assert model(istemci) == m and geri_al_etiketi(istemci) == etiket
