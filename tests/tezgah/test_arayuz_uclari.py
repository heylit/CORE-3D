"""
Tezgah arayüzü (Freze, Model, Analiz, kabuk) için sonradan eklenen uçların ve davranışların testleri.

Beklenen davranış, uçların sözleşmesinden ve ilgili SPEC'lerden (24, 26, 37, 47) alındı:
- `GET /api/ekran/freze/isler`: freze ekranında açılabilen işler; `ornek` = işin `"isler"` bölümündeki sırası,
  parametresi değiştirilemeyen (dinamik) işte null.
- `GET /api/ekran/model/rapor`: `PUT /api/ekran/model/` yanıtının aynısı, modeli ve geçmişi değiştirmeden.
- `PUT /api/ekran/model/` + `X-Tezgah-Kati: 1`: kurulamayan model 422 döner ve yazılmaz.
- `GET /api/ekran/model/yuz/{index}?k=`: yüz, geçmişin ilk k adımıyla kurulan parçadan okunur.
- Bir yüzle çakışan +Z düzlemindeki kör delik derinliği o yüzden ölçülür (parçanın en üstünden değil).
- `delikli_plaka` örneğinde yakınsama üç satır döner (SPEC 47: h, h/1.5, h/2.25).
- `X-Tezgah-Etiket` URI kodlu gelir (HTTP başlığı Latin-1'dir), geçmişe çözülmüş metin yazılır.

Hacimler kapalı formdur (düz dipli delik: π·d²/4·t).
"""

from __future__ import annotations

import json
import math
from urllib.parse import quote

import pytest

pytest.importorskip("fastapi", reason="[web] kurulu değil (pip install -e .[web])")
pytest.importorskip("httpx", reason="[web] kurulu değil (pip install -e .[web])")

from tests.tezgah import model_ornekler as mo  # noqa: E402
from tezgah import SEMA  # noqa: E402
from tezgah.isler import ORNEK_ISLER  # noqa: E402

MODEL = "/api/ekran/model"
FREZE = "/api/ekran/freze"
KATI = {"X-Tezgah-Kati": "1"}
FLANS = "flans-plakasi"
occt = pytest.mark.occt


def _istemci_kur(*ekranlar):
    """Verilen ekranlarla (boşsa keşfedilen bütün ekranlarla) kurulan uygulama."""
    from fastapi.testclient import TestClient

    from tezgah.sunucu import uygulama

    return TestClient(uygulama(dist=None, ekranlar=list(ekranlar) or None))


@pytest.fixture
def istemci():
    """Bütün ekranlar; her test varsayılan durumdan başlar, sonunda depo ve ekranlar sıfırlanır."""
    c = _istemci_kur()
    assert c.post("/api/sifirla").status_code == 200
    yield c
    c.post("/api/sifirla")


def _json_tur(x):
    return json.loads(json.dumps(x, allow_nan=False))


def _gecmis(c) -> dict:
    y = c.get("/api/proje/gecmis")
    assert y.status_code == 200, y.text
    return y.json()


def _yaz(c, m: dict, **ek) -> dict:
    y = c.put(f"{MODEL}/", json=m, **ek)
    assert y.status_code == 200, y.text
    return y.json()


# ---------------------------------------------------------------- GET /api/ekran/freze/isler


def _isler(c) -> list[dict]:
    y = c.get(f"{FREZE}/isler")
    assert y.status_code == 200, y.text
    J = y.json()
    assert set(J) == {"sema", "isler"}
    assert J["sema"] == SEMA
    assert all(set(i) == {"ad", "ornek"} for i in J["isler"])
    return J["isler"]


def test_freze_isler_ornekler(istemci):
    """Başlangıçta yalnız örnek işler; `ornek` proje dosyasının "isler" bölümündeki sıradır."""
    from tezgah.ekranlar import freze

    isler = _isler(istemci)
    assert [i["ad"] for i in isler] == list(ORNEK_ISLER)
    bolum = freze.EKRAN.disa_aktar()["ornekler"]
    for i in isler:
        assert type(i["ornek"]) is int
        assert bolum[i["ornek"]]["ad"] == i["ad"]


def test_freze_isler_parametre_degisince_ornek_kalir(istemci):
    """Parametresi değişen örnek iş hâlâ örnektir: sırası değişmez."""
    once = _isler(istemci)
    D = istemci.get(f"/api/is/{FLANS}").json()["islemler"][2]["parametreler"]["D"]
    y = istemci.post(f"/api/is/{FLANS}/parametre", json={"islem": 2, "anahtar": "D", "deger": D * 0.75})
    assert y.status_code == 200, y.text
    assert _isler(istemci) == once


def test_freze_isler_dinamik_is(istemci):
    """Başka ekrandan gelen iş listeye null sırayla girer; `POST /parametre` onu değiştiremez."""
    from tezgah import depo

    once = _isler(istemci)
    depo.kaydet("dinamik-is", depo.al(FLANS))
    assert _isler(istemci) == [*once, {"ad": "dinamik-is", "ornek": None}]
    y = istemci.post("/api/is/dinamik-is/parametre", json={"islem": 2, "anahtar": "D", "deger": 8.0})
    assert 400 <= y.status_code < 500


def test_freze_isler_ornegin_yerine_gecen_dinamik_is(istemci):
    """Örnekle aynı adlı dinamik iş örneğin yerine geçer: tek satır, sırası null."""
    from tezgah import depo
    from tezgah.isler import ornek_is

    depo.kaydet(FLANS, ornek_is(FLANS))
    satirlar = [i for i in _isler(istemci) if i["ad"] == FLANS]
    assert satirlar == [{"ad": FLANS, "ornek": None}]


@occt
def test_freze_isler_modelden_gonderilen(istemci):
    pytest.importorskip("build123d")
    pytest.importorskip("cam.sim", reason="SPEC 05 (cam.sim) henüz yok")
    _yaz(istemci, mo.flans())
    assert istemci.post(f"{MODEL}/tezgaha-gonder").status_code == 200
    assert {"ad": "model-flans-test", "ornek": None} in _isler(istemci)


# ---------------------------------------------------------------- GET /api/ekran/model/rapor


def _rapor(c) -> dict:
    y = c.get(f"{MODEL}/rapor")
    assert y.status_code == 200, y.text
    return y.json()


@occt
def test_model_rapor_put_yaniti_ile_ayni(istemci):
    pytest.importorskip("build123d")
    J = _yaz(istemci, mo.flans())
    R = _rapor(istemci)
    assert set(R) == {"sema", "rapor", "hacim"}
    assert R == J
    assert R["rapor"]["hata"] is None
    assert R["hacim"] == pytest.approx(mo.flans_hacmi(), rel=1e-6)


@occt
def test_model_rapor_baslangic_modeli(istemci):
    """Ekran ilk açılışta PUT yapmadan raporu alabilir: varsayılan model, sonra PUT ile aynı."""
    pytest.importorskip("build123d")
    R = _rapor(istemci)
    assert R["hacim"] > 0
    assert R == _yaz(istemci, istemci.get(f"{MODEL}/").json())


@occt
def test_model_rapor_modeli_ve_gecmisi_degistirmez(istemci):
    pytest.importorskip("build123d")
    _yaz(istemci, mo.plaka())
    model, gecmis = istemci.get(f"{MODEL}/").json(), _gecmis(istemci)
    assert _rapor(istemci) == _rapor(istemci)
    assert istemci.get(f"{MODEL}/").json() == model == _json_tur(mo.plaka())
    assert _gecmis(istemci) == gecmis


# ---------------------------------------------------------------- PUT + X-Tezgah-Kati: 1


def _kesim_disarida() -> dict:
    """Kesim eskizi parçanın dışında: "cep" adımı malzeme kaldırmaz → kurulum hatası."""
    m = mo.flans()
    m["adimlar"][2]["eskiz"] = mo.dikdortgen_eskiz(500, 500, 40, 30, plane=mo.duzlem_xy(mo.FL_C)).to_dict()
    return m


def _celiskili() -> dict:
    """Tabanı 40 mm olan dikdörtgende üst kenar 45 mm istenir → SPEC 17 çelişkisi."""
    from sketch.model import Constraint, ConstraintType

    m = mo.plaka()
    sk = mo.dikdortgen_eskiz(0.0, 0.0, 40.0, 30.0)
    sk.constraints.append(Constraint(ConstraintType.LENGTH, ("ust",), 45.0))
    m["adimlar"][0]["eskiz"] = sk.to_dict()
    return m


@occt
@pytest.mark.parametrize("bozuk", [_kesim_disarida, _celiskili])
def test_kati_put_kurulamayan_modeli_reddeder(istemci, bozuk):
    """422; model, raporu ve proje geçmişi olduğu gibi kalır."""
    pytest.importorskip("build123d")
    _yaz(istemci, mo.plaka())
    model, rapor, gecmis = istemci.get(f"{MODEL}/").json(), _rapor(istemci), _gecmis(istemci)

    y = istemci.put(f"{MODEL}/", json=bozuk(), headers=KATI)
    assert y.status_code == 422
    d = y.json()["detail"]
    assert isinstance(d["hata"], str) and d["hata"]

    assert istemci.get(f"{MODEL}/").json() == model
    assert _rapor(istemci) == rapor
    assert _gecmis(istemci) == gecmis


@occt
def test_kati_put_celiski_kisitlari(istemci):
    """Çelişkide 422 gövdesi `/eskiz/coz` ile aynı kısıt sıralarını taşır (çelişki kartı bunları listeler)."""
    pytest.importorskip("build123d")
    m = _celiskili()
    coz = istemci.post(f"{MODEL}/eskiz/coz", json={"eskiz": m["adimlar"][0]["eskiz"]})
    assert coz.status_code == 422
    y = istemci.put(f"{MODEL}/", json=m, headers=KATI)
    assert y.status_code == 422
    kisitlar = y.json()["detail"]["kisitlar"]
    assert kisitlar
    assert sorted(kisitlar) == sorted(coz.json()["detail"]["kisitlar"])


@occt
def test_kati_put_gecerli_modeli_yazar(istemci):
    """Kurulabilen modelde başlık sonucu değiştirmez."""
    pytest.importorskip("build123d")
    J = _yaz(istemci, mo.flans())
    _yaz(istemci, mo.plaka())
    assert _yaz(istemci, mo.flans(), headers=KATI) == J
    assert istemci.get(f"{MODEL}/").json() == _json_tur(mo.flans())


@occt
@pytest.mark.parametrize("basliklar", [{}, {"X-Tezgah-Kati": "0"}])
def test_basliksiz_put_hatali_modeli_yazar(istemci, basliklar):
    """Kabul yalnız "1" ile katılaşır: başlıksız PUT önceki gibi yazar ve hatayı raporda taşır."""
    pytest.importorskip("build123d")
    J = _yaz(istemci, _kesim_disarida(), headers=basliklar)
    assert J["rapor"]["hata"]["kimlik"] == "cep"
    assert istemci.get(f"{MODEL}/").json() == _json_tur(_kesim_disarida())
    assert _rapor(istemci) == J


# ---------------------------------------------------------------- GET /yuz/{index}?k=


def _ust_yuz(m: dict, k: int) -> int:
    """İlk k adımla kurulan parçanın en üstteki +Z yüzünün index'i."""
    from tezgah.modelleme import insa

    p, r = insa(m, k)
    assert r.hata is None, r.hata
    return max((f for f in p.planar_faces() if f.normal[2] > 0.5), key=lambda f: f.origin[2]).index


@occt
def test_yuz_k_ilk_k_adimin_parcasindan(istemci):
    """`?k=2` yanıtı, modeli yalnız ilk iki adımla yazıp k'siz sormakla aynıdır."""
    pytest.importorskip("build123d")
    m = mo.flans()
    kisa = mo.kopya(m)
    kisa["adimlar"] = kisa["adimlar"][:2]
    i = _ust_yuz(m, 2)

    _yaz(istemci, kisa)
    beklenen = istemci.get(f"{MODEL}/yuz/{i}")
    assert beklenen.status_code == 200, beklenen.text

    _yaz(istemci, m)
    y = istemci.get(f"{MODEL}/yuz/{i}", params={"k": 2})
    assert y.status_code == 200, y.text
    assert y.json() == beklenen.json()
    assert y.json()["plane"]["origin"][2] == pytest.approx(mo.FL_C, abs=1e-9)


@occt
def test_yuz_k_siz_butun_model(istemci):
    """k verilmezse son parça: `?k=<adım sayısı>` ile aynı; cep açılınca üst yüzün dış hattı değişir."""
    pytest.importorskip("build123d")
    m = mo.flans()
    n = len(m["adimlar"])
    _yaz(istemci, m)
    son = _ust_yuz(m, n)
    y = istemci.get(f"{MODEL}/yuz/{son}")
    assert y.status_code == 200, y.text
    assert istemci.get(f"{MODEL}/yuz/{son}", params={"k": n}).json() == y.json()
    ilk = istemci.get(f"{MODEL}/yuz/{_ust_yuz(m, 2)}", params={"k": 2}).json()
    # Düz plakada üst yüzün tek döngüsü (dikdörtgen) var; bitmiş parçada cep ve dört delik eklenir.
    assert ilk["outline"] != y.json()["outline"]


@occt
@pytest.mark.parametrize("index, k", [(0, 1), (9999, 2)])
def test_yuz_k_hatalari(istemci, index, k):
    """Katısı olmayan adım (yalnız eskiz) ve o adımda bulunmayan yüz → 422."""
    pytest.importorskip("build123d")
    _yaz(istemci, mo.flans())
    assert istemci.get(f"{MODEL}/yuz/{index}", params={"k": k}).status_code == 422


# ---------------------------------------------------------------- Kör delik derinliği yüzden ölçülür

CEP_TABANI = mo.FL_C - mo.FL_CEP_DERINLIK  # z = 7
CEP_NOKTASI = {"c": (60.0, 40.0)}  # cebin ortası


def _cep_tabaninda_delik(duzlem_turu: str, d: float, derinlik) -> dict:
    """Plaka 120 × 80 × 15, 8 mm cep; cebin tabanına (z = 7) Ød delik; düzlem XY ofsetli ya da yüze bağlı."""
    from tezgah.modelleme import insa

    m = mo.flans()
    m["adimlar"] = m["adimlar"][:4]
    pl = mo.duzlem_xy(CEP_TABANI)
    duzlem = {"tur": "XY", "ofset": CEP_TABANI}
    if duzlem_turu == "yuz":
        p, _ = insa(m)
        (f,) = [
            f for f in p.planar_faces() if f.normal[2] > 0.5 and abs(float(f.origin[2]) - CEP_TABANI) < 1e-9
        ]
        duzlem = {"tur": "yuz", "adim": "cep", "yuz": f.index, "plane": pl.to_dict()}
    m["adimlar"] += [
        mo.eskiz_adimi("e3", mo.nokta_eskiz(CEP_NOKTASI, plane=pl), duzlem),
        mo.delik_adimi("taban", "e3", list(CEP_NOKTASI), "duz", d, derinlik),
    ]
    return m


@occt
@pytest.mark.parametrize("duzlem_turu", ["XY", "yuz"])
@pytest.mark.parametrize("t", [3.0, 5.0])
def test_kor_delik_cep_tabanindan_olculur(duzlem_turu, t):
    """
    Cep tabanından t derinliğinde Ø6 delik tam π·9·t malzeme kaldırır. Derinlik parçanın üstünden (z = 15)
    ölçülseydi delik 8 mm'lik cebin boşluğunda kalır ve hiç malzeme kalkmazdı.
    """
    pytest.importorskip("build123d")
    from tezgah.modelleme import insa

    m = _cep_tabaninda_delik(duzlem_turu, 6.0, t)
    once, _ = insa(m, 4)
    p, r = insa(m)
    assert r.hata is None, r.hata
    assert once.volume - p.volume == pytest.approx(math.pi * 9.0 * t, rel=1e-6)
    # Dibi z = 7 − t: aşağı bakan plaka tabanı delinmez, yukarı bakan yeni bir dip yüzü oluşur.
    dipler = [float(f.origin[2]) for f in p.planar_faces() if f.normal[2] > 0.5]
    assert min(dipler) == pytest.approx(CEP_TABANI - t, abs=1e-9)


@occt
def test_cep_tabaninda_boydan_boya_delik():
    """Derinlik verilmezse delik cep tabanından plakanın altına iner: π·9·7."""
    pytest.importorskip("build123d")
    from tezgah.modelleme import insa

    m = _cep_tabaninda_delik("XY", 6.0, None)
    once, _ = insa(m, 4)
    p, r = insa(m)
    assert r.hata is None, r.hata
    assert once.volume - p.volume == pytest.approx(math.pi * 9.0 * CEP_TABANI, rel=1e-6)


@occt
def test_kor_delik_ust_yuzde_ustten_olculur():
    """Düzlem parçanın üst yüzüyse o yüzden ölçmek ile üstten ölçmek aynıdır: 5 mm → π·9·5."""
    pytest.importorskip("build123d")
    from tezgah.modelleme import insa

    m = mo.flans()
    m["adimlar"] = m["adimlar"][:4]
    ust = {"tur": "XY", "ofset": mo.FL_C}
    m["adimlar"] += [
        mo.eskiz_adimi("e3", mo.nokta_eskiz({"u": (20.0, 20.0)}, plane=mo.duzlem_xy(mo.FL_C)), ust),
        mo.delik_adimi("ust", "e3", ["u"], "duz", 6.0, 5.0),
    ]
    once, _ = insa(m, 4)
    p, r = insa(m)
    assert r.hata is None, r.hata
    assert once.volume - p.volume == pytest.approx(math.pi * 9.0 * 5.0, rel=1e-6)


# ---------------------------------------------------------------- Yakınsama: delikli plaka


@pytest.mark.slow
@occt
def test_delikli_plaka_yakinsama_uc_satir(istemci):
    """SPEC 47: h, h/1.5, h/2.25 ağlarının üçü de çözülür; ağ sıklaştıkça düğüm sayısı artar."""
    from tests.tezgah.ekranlar import analiz_ortak as o

    h = o.ornek("delikli_plaka").h
    y = istemci.post(f"{o.ANALIZ}/delikli_plaka/yakinsama")
    assert y.status_code == 200, y.text
    J = y.json()
    satirlar = J["yakinsama"]
    assert [s["h"] for s in satirlar] == pytest.approx([h, h / 1.5, h / 2.25], rel=1e-12)
    for s in satirlar:
        assert s["u_max"] > 0 and s["vm_max"] > 0, s
    dugum = [s["dugum"] for s in satirlar]
    assert dugum[0] < dugum[1] < dugum[2]
    assert "yakinsama" in o.kimlikler(J["kontroller"])


# ---------------------------------------------------------------- X-Tezgah-Etiket


@occt
@pytest.mark.parametrize(
    "etiket", ["Genişlik 40 → 50", "Döşeme/şablon: Ø8 & %50 + pah", "duz ascii"], ids=["ok", "ozel", "ascii"]
)
def test_etiket_url_cozulur(istemci, etiket):
    """Ön yüz `encodeURIComponent(etiket)` yollar; geçmişte ve geri al ipucunda okunur metin görünür."""
    pytest.importorskip("build123d")
    _yaz(istemci, mo.plaka(), headers={"X-Tezgah-Etiket": quote(etiket, safe="")})
    kayit = _gecmis(istemci)["kayitlar"][-1]
    assert (kayit["etiket"], kayit["ekran"]) == (etiket, "model")
    assert istemci.get("/api/proje").json()["geri_al"] == etiket
    assert istemci.post("/api/proje/geri-al").status_code == 200
    assert istemci.get("/api/proje").json()["yinele"] == etiket
