"""SPEC 63 — Tezgah "Tezgâha gönder" penceresinin uçları: tezgâh ekle / sil, önizle, kayıtlar, `ozet`.

Testler yalnız SPEC 63 metninden ve uç sözleşmesinden (proje dosyası gonder-ekrani/sozlesme.md) yazıldı;
uçların gövdesi okunmadı. K8'in kendisi `test_gonder_ucu.py`'dedir. Sözleşme (kök: /api/ekran/freze):
- GET /gonder/hedefler → {sema, tezgahlar: [{ad, hata, klasor, kontrolor, dogrulanmis, program_no, eksikler}],
  kontrolorler: [{kontrolor, rpm_max, feed_max, tool_slots}]}; okunamayan tanımda satır yalnız ad ve hata.
- POST /gonder/hedef {ad, kontrolor, klasor, rpm_max, feed_max, tool_slots} → satır; geçersiz girdi 422.
- POST /gonder/hedef/sil {ad}; GET /gonder/kayitlar (son 10, yeniden eskiye).
- GET /{is}/gonder/onizle?tezgah=&program_no=&dosya_adi= → {sema, yol, ozet, metin, hedefte, uyarilar,
  dogrulanmis, eksikler}; hiçbir şey yazmaz. POST /{is}/gonder isteğe bağlı `ozet` alır.

`yerel_parcalar/` göreli olduğundan çalışma klasörü `tmp_path`'tir; gönderme hedefi hep geçici klasördür.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from fastapi.testclient import TestClient  # noqa: E402

from cam.model import MachineProfile  # noqa: E402
from cam.post import save_machine  # noqa: E402
from tezgah.sunucu import uygulama  # noqa: E402

KOK = "/api/ekran/freze"
IS = "flans-plakasi"
ZAMAN = "2026-10-18T12:00:00Z"

# SPEC 63 §2 tablosu: kontrolör → (istenen ad, program_no=12 için dosya adı, satır sonu)
DOSYA = {
    "fanuc": (None, "O0012", b"\r\n"),
    "haas": (None, "O00012.NC", b"\r\n"),
    "grbl": ("CEP_1", "CEP_1.nc", b"\n"),
    "sinumerik": ("CEP_1", "CEP_1.MPF", b"\n"),
    "heidenhain": ("CEP_1", "CEP_1.H", b"\r\n"),
}


@pytest.fixture
def ortam(tmp_path, monkeypatch):
    """Boş çalışma klasörü (yerel_parcalar/ henüz yok) ve boş bir hedef klasör."""
    monkeypatch.chdir(tmp_path)
    klasor = tmp_path / "tezgah"
    klasor.mkdir()
    yp = tmp_path / "yerel_parcalar"
    return {
        "kok": tmp_path,
        "klasor": klasor,
        "hedefler": yp / "dnc-hedefleri.json",
        "kayit": yp / "gonderim-kaydi.jsonl",
    }


@pytest.fixture
def istemci() -> TestClient:
    return TestClient(uygulama(dist=None))


def tanim(ortam, **kw) -> dict:
    d = {
        "ad": "DIK-1",
        "kontrolor": "fanuc",
        "klasor": str(ortam["klasor"]),
        "rpm_max": 12_000,
        "feed_max": 10_000,
        "tool_slots": 20,
    }
    d.update(kw)
    return d


def ekle(istemci, ortam, **kw) -> dict:
    r = istemci.post(f"{KOK}/gonder/hedef", json=tanim(ortam, **kw))
    assert r.status_code == 200, r.text
    return r.json()


def hedefler(istemci) -> dict:
    r = istemci.get(f"{KOK}/gonder/hedefler")
    assert r.status_code == 200, r.text
    return r.json()


def satir(istemci, ad: str) -> dict:
    (s,) = [t for t in hedefler(istemci)["tezgahlar"] if t["ad"] == ad]
    return s


def onizle(istemci, tezgah="DIK-1", program_no=12, dosya_adi=None, is_=IS):
    p = {"tezgah": tezgah, "program_no": program_no}
    if dosya_adi is not None:
        p["dosya_adi"] = dosya_adi
    return istemci.get(f"{KOK}/{is_}/gonder/onizle", params=p)


def gonder(istemci, **kw):
    d = {"tezgah": "DIK-1", "operator": "operator1", "zaman": ZAMAN, "program_no": 12, "ad": None}
    d.update(kw)
    return istemci.post(f"{KOK}/{IS}/gonder", json=d)


def liste(klasor: Path) -> list[tuple[str, bytes, int]]:
    """Klasörün anlık görüntüsü: yol, içerik, değişme zamanı."""
    return sorted(
        (str(p.relative_to(klasor)), p.read_bytes() if p.is_file() else b"", p.stat().st_mtime_ns)
        for p in klasor.rglob("*")
    )


def metin_mi(r) -> bool:
    """422 yanıtı kullanıcıya gösterilecek boş olmayan bir metin taşır."""
    d = r.json()["detail"]
    return isinstance(d, str) and bool(d.strip())


# ------------------------------------------------------------------ hedefler


def test_hedefler_tanim_yokken_bos(ortam, istemci):
    j = hedefler(istemci)
    assert "sema" in j
    assert j["tezgahlar"] == []
    assert {k["kontrolor"] for k in j["kontrolorler"]} == set(DOSYA)
    for k in j["kontrolorler"]:
        assert k["rpm_max"] > 0 and k["feed_max"] > 0
        assert k["tool_slots"] is None or k["tool_slots"] > 0


def test_hedefler_bozuk_tanim_digerlerini_gizlemez(ortam, istemci):
    ekle(istemci, ortam)
    d = json.loads(ortam["hedefler"].read_text(encoding="utf-8"))
    d["tezgahlar"]["BOZUK"] = {"klasor": str(ortam["klasor"]), "profil": str(ortam["kok"] / "yok.json")}
    ortam["hedefler"].write_text(json.dumps(d), encoding="utf-8")
    bozuk = satir(istemci, "BOZUK")
    assert set(bozuk) == {"ad", "hata"} and bozuk["hata"]
    assert satir(istemci, "DIK-1")["hata"] is None


def test_hedefler_klasor_sonradan_yok_olunca_hata(ortam, istemci):
    ekle(istemci, ortam)
    ortam["klasor"].rmdir()  # USB bellek çıkarıldı
    assert satir(istemci, "DIK-1")["hata"]


def test_hedefler_dogrulanmis_profil(ortam, istemci):
    m = MachineProfile(
        name="TEST-FANUC",
        controller="fanuc",
        rpm_max=30_000.0,
        feed_max=20_000.0,
        program_no_range=(1, 500),
        tool_slots=20,
        verified=True,
    )
    save_machine(m, ortam["kok"] / "p.json")
    ortam["hedefler"].parent.mkdir()
    ortam["hedefler"].write_text(
        json.dumps(
            {"tezgahlar": {"DIK-2": {"klasor": str(ortam["klasor"]), "profil": str(ortam["kok"] / "p.json")}}}
        ),
        encoding="utf-8",
    )
    s = satir(istemci, "DIK-2")
    assert s["hata"] is None
    assert s["dogrulanmis"] is True
    assert s["program_no"] == [1, 500]
    r = onizle(istemci, "DIK-2")
    assert r.status_code == 200, r.text
    assert r.json()["dogrulanmis"] is True


# ------------------------------------------------------------------ tezgâh ekle


def test_ekle_satir_doner_ve_listede_gorunur(ortam, istemci):
    s = ekle(istemci, ortam)
    assert s["ad"] == "DIK-1" and s["hata"] is None
    assert Path(s["klasor"]) == ortam["klasor"]
    assert s["kontrolor"] == "fanuc"
    assert s["dogrulanmis"] is False
    alt, ust = s["program_no"]
    assert 0 <= alt < ust <= 9999  # Fanuc adı O + 4 hane (SPEC 63 §2)
    assert all(isinstance(e, str) and e for e in s["eksikler"])
    assert satir(istemci, "DIK-1") == s
    # SPEC 63: tezgâh başına hedef klasör yerel_parcalar/dnc-hedefleri.json'da durur
    d = json.loads(ortam["hedefler"].read_text(encoding="utf-8"))
    assert Path(d["tezgahlar"]["DIK-1"]["klasor"]) == ortam["klasor"]
    assert liste(ortam["klasor"]) == []  # tezgâh eklemek hedef klasöre dokunmaz


def test_ekle_adi_buyutur(ortam, istemci):
    assert ekle(istemci, ortam, ad="dik_3-a")["ad"] == "DIK_3-A"
    assert satir(istemci, "DIK_3-A")["hata"] is None


def test_ekle_dogrulanmis_istense_de_false(ortam, istemci):
    r = istemci.post(f"{KOK}/gonder/hedef", json=tanim(ortam, dogrulanmis=True, verified=True))
    if r.status_code == 200:  # fazla alan 422 ile reddedilebilir; kabul edilirse etkisizdir
        assert r.json()["dogrulanmis"] is False
        assert satir(istemci, "DIK-1")["dogrulanmis"] is False


def test_ekle_ikinci_tezgah_birinciyi_korur(ortam, istemci):
    ilk = ekle(istemci, ortam)
    ekle(istemci, ortam, ad="DIK-2", kontrolor="heidenhain", tool_slots=None)
    assert satir(istemci, "DIK-1") == ilk
    assert satir(istemci, "DIK-2")["kontrolor"] == "heidenhain"


@pytest.mark.parametrize(
    "kw",
    [
        {"klasor": "tezgah"},  # göreli: çalışma klasöründe var, yine de reddedilir
        {"klasor": "YOK"},
        {"klasor": ""},
        {"kontrolor": "mazatrol"},
        {"ad": ""},
        {"ad": "DIK 2"},
        {"ad": "DİK-2"},
        {"ad": "../DIK-2"},
        {"ad": "DIK/2"},
        {"ad": "DIK-1"},
        {"ad": "dik-1"},  # büyütülünce var olan ad
    ],
    ids=lambda kw: "-".join(f"{k}={v or 'bos'}" for k, v in kw.items()),
)
def test_ekle_gecersiz_422_dosya_degismez(ortam, istemci, kw):
    ekle(istemci, ortam)
    once = ortam["hedefler"].read_bytes()
    r = istemci.post(f"{KOK}/gonder/hedef", json=tanim(ortam, **{"ad": "DIK-2", **kw}))
    assert r.status_code == 422, r.text
    assert metin_mi(r)
    assert ortam["hedefler"].read_bytes() == once
    assert [t["ad"] for t in hedefler(istemci)["tezgahlar"]] == ["DIK-1"]


def test_ekle_olmayan_mutlak_klasor_422_ve_olusturulmaz(ortam, istemci):
    yok = ortam["kok"] / "olmayan"
    r = istemci.post(f"{KOK}/gonder/hedef", json=tanim(ortam, klasor=str(yok)))
    assert r.status_code == 422 and metin_mi(r)
    assert not yok.exists()
    assert hedefler(istemci)["tezgahlar"] == []


# ------------------------------------------------------------------ tezgâh sil


def test_sil_yalniz_tanimi_siler(ortam, istemci):
    ekle(istemci, ortam)
    ekle(istemci, ortam, ad="DIK-2")
    assert gonder(istemci).status_code == 200
    once = liste(ortam["klasor"])
    assert once
    r = istemci.post(f"{KOK}/gonder/hedef/sil", json={"ad": "DIK-1"})
    assert r.status_code == 200, r.text
    assert "sema" in r.json()
    assert [t["ad"] for t in hedefler(istemci)["tezgahlar"]] == ["DIK-2"]
    assert liste(ortam["klasor"]) == once
    assert len(ortam["kayit"].read_text(encoding="utf-8").splitlines()) == 1  # kayıt kısaltılmaz (§5)
    r = gonder(istemci)
    assert r.status_code == 422
    assert "dnc-hedefleri.json'da DIK-1 yok" in r.json()["detail"]


def test_sil_sonra_ayni_ad_yeni_ayarla_eklenir(ortam, istemci):
    ekle(istemci, ortam)
    assert istemci.post(f"{KOK}/gonder/hedef/sil", json={"ad": "DIK-1"}).status_code == 200
    assert ekle(istemci, ortam, kontrolor="haas")["kontrolor"] == "haas"
    r = onizle(istemci)
    assert r.status_code == 200, r.text
    assert Path(r.json()["yol"]).name == "O00012.NC"


def test_sil_olmayan_ad_422(ortam, istemci):
    ekle(istemci, ortam)
    once = ortam["hedefler"].read_bytes()
    r = istemci.post(f"{KOK}/gonder/hedef/sil", json={"ad": "YOK"})
    assert r.status_code == 422 and metin_mi(r)
    assert ortam["hedefler"].read_bytes() == once


# ------------------------------------------------------------------ önizle


@pytest.mark.parametrize("kontrolor", [k for k in DOSYA if k != "grbl"])
def test_onizleme_gonderilenin_aynisi(ortam, istemci, kontrolor):
    ad, dosya, son = DOSYA[kontrolor]
    ekle(istemci, ortam, kontrolor=kontrolor)
    kok_once = liste(ortam["kok"])
    r = onizle(istemci, dosya_adi=ad)
    assert r.status_code == 200, r.text
    o = r.json()
    assert liste(ortam["kok"]) == kok_once  # önizleme ne hedefe ne kayda yazar
    assert Path(o["yol"]) == ortam["klasor"] / dosya
    assert o["hedefte"] == "yok"
    assert o["dogrulanmis"] is False
    assert "DOGRULANMAMIS PROFIL" in o["metin"]  # Ö5: SPEC 30 uyarı yorumu
    assert all(isinstance(u, str) for u in o["uyarilar"] + o["eksikler"])

    g = gonder(istemci, ad=ad, ozet=o["ozet"])
    assert g.status_code == 200, g.text
    assert g.json()["sonuc"] == "yazildi"
    assert Path(g.json()["yol"]) == Path(o["yol"])
    b = Path(o["yol"]).read_bytes()
    assert hashlib.sha256(b).hexdigest() == o["ozet"]
    assert b.decode("ascii").splitlines() == o["metin"].splitlines()
    assert b.count(b"\n") == b.count(son)
    assert (b"\r" in b) == (son == b"\r\n")


def test_grbl_takim_boyu_tanimsizken_reddedilir(ortam, istemci):
    """GRBL'de telafi tablosu yok: boyu bilinmeyen ikinci takım yanlış Z'de keser, program verilmez."""
    ad = DOSYA["grbl"][0]
    ekle(istemci, ortam, kontrolor="grbl", tool_slots=None)
    for r in (onizle(istemci, dosya_adi=ad), gonder(istemci, ad=ad)):
        assert r.status_code == 422, r.text
        assert metin_mi(r)
    assert liste(ortam["klasor"]) == []
    assert not ortam["kayit"].exists()


@pytest.mark.parametrize(
    "kw", [{"rpm_max": 100}, {"feed_max": 1}, {"tool_slots": 1}], ids=lambda kw: next(iter(kw))
)
def test_onizleme_girilen_sinirlari_uygular(ortam, istemci, kw):
    """Formda girilen sınır programa uygulanır: S ≤ rpm_max, F ≤ feed_max, T ≤ tool_slots (SPEC 30)."""
    ekle(istemci, ortam, **kw)
    r = onizle(istemci)
    assert r.status_code == 422, r.text
    assert metin_mi(r)


def test_onizleme_hedefte_durumu(ortam, istemci):
    ekle(istemci, ortam)
    assert onizle(istemci).json()["hedefte"] == "yok"
    assert gonder(istemci).status_code == 200
    assert onizle(istemci).json()["hedefte"] == "ayni"
    assert onizle(istemci, program_no=13).json()["hedefte"] == "yok"
    (ortam["klasor"] / "O0012").write_bytes(b"%\r\nO0012\r\nM30\r\n%\r\n")
    once = liste(ortam["kok"])
    assert onizle(istemci).json()["hedefte"] == "farkli"
    assert liste(ortam["kok"]) == once


def test_onizleme_hatalari(ortam, istemci):
    ekle(istemci, ortam)
    ekle(istemci, ortam, ad="SIN-1", kontrolor="sinumerik")
    once = liste(ortam["kok"])
    for r in (
        onizle(istemci, program_no=99_999),  # Ö3
        onizle(istemci, "SIN-1", dosya_adi="1CEP"),  # §2: ilk iki karakter harf
        onizle(istemci, "SIN-1", dosya_adi="../CEP"),
        onizle(istemci, "YOK"),
    ):
        assert r.status_code == 422, r.text
        assert metin_mi(r)
    assert onizle(istemci, is_="olmayan-is").status_code == 404
    assert liste(ortam["kok"]) == once


# ------------------------------------------------------------------ gönderimde özet


def test_ozet_tutmazsa_yazilmaz(ortam, istemci):
    ekle(istemci, ortam)
    baska = onizle(istemci, program_no=13).json()["ozet"]  # kullanıcının gördüğü program bu değil
    for ozet in (baska, "0" * 64):
        r = gonder(istemci, ozet=ozet)
        assert r.status_code == 422, r.text
        assert metin_mi(r)
    assert liste(ortam["klasor"]) == []
    assert not ortam["kayit"].exists()


def test_ozet_tutmazsa_ezme_onayi_da_yetmez(ortam, istemci):
    ekle(istemci, ortam)
    (ortam["klasor"] / "O0012").write_bytes(b"%\r\nO0012\r\nM30\r\n%\r\n")
    once = liste(ortam["klasor"])
    r = gonder(istemci, ozet="0" * 64, ezme=True, gerekce="rev B")
    assert r.status_code == 422
    assert liste(ortam["klasor"]) == once  # yedek de alınmadı
    assert not ortam["kayit"].exists()


# ------------------------------------------------------------------ kayıtlar


def test_kayitlar_bos(ortam, istemci):
    r = istemci.get(f"{KOK}/gonder/kayitlar")
    assert r.status_code == 200, r.text
    assert "sema" in r.json() and r.json()["kayitlar"] == []


def test_kayitlar_son_on_yeniden_eskiye(ortam, istemci):
    ekle(istemci, ortam)
    ilk = gonder(istemci).json()["kayit"]
    # 11 satır daha: yalnız zamanı farklı gerçek kayıt (§5: satır başına bir kanonik JSON)
    kayitlar = [ilk] + [{**ilk, "zaman": f"2026-10-18T13:{i:02d}:00Z"} for i in range(11)]
    with ortam["kayit"].open("a", encoding="utf-8") as f:
        for k in kayitlar[1:]:
            f.write(json.dumps(k, sort_keys=True, separators=(",", ":"), ensure_ascii=False) + "\n")
    j = istemci.get(f"{KOK}/gonder/kayitlar").json()
    assert j["kayitlar"] == kayitlar[:1:-1]
