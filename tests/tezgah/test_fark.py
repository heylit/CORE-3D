"""SPEC 62 K5 — canlı fark: iki freze planı arasında işlem, süre, maliyet ve planlanamayan farkı.

Yalnız SPEC 62 (Teori §3, K5) ve `tezgah/fark.py` iskeletinin açıklamalarından yazıldı; gövde okunmadı.

Beklenen değerlerin kaynağı:
- Sınıflama: planların alanlarının (tool_id, n, F, a_p, stepover, hareketler) doğrudan karşılaştırılması.
- Σ dt_i = Σ t_yeni − Σ t_eski (SPEC 62 §3; kalkti negatif, eklendi pozitif).
- İşlem süresi = Σ `cam.sim.move_time` (SPEC 05) + takım değişimi; delikte kanonik çevrim açılımı.
"""

from __future__ import annotations

import json
import math
from dataclasses import replace

import pytest

pytest.importorskip("build123d", reason='build123d kurulu değil (pip install -e ".[cad]")')

from cam.model import Move, MoveType, Plane  # noqa: E402
from cam.sim import Machine, move_time  # noqa: E402
from core.model import ModelError  # noqa: E402
from tests.tezgah import deneyim_ornekleri as do  # noqa: E402
from tezgah.fark import (  # noqa: E402
    DURUMLAR,
    KARSILASTIRILAN,
    IslemFarki,
    anahtarlar,
    fark_json,
    islem_sureleri,
    plan_farki,
    yol_ozeti,
)

pytestmark = pytest.mark.occt

CEP = "pockets[0]|cep"
YUZ = "faces[0]|yuz_alma"
DELIKLER = "holes[0,1,2,3]|delik"
YENI_DELIK = "holes[4]|delik"


@pytest.fixture(scope="module")
def planlar() -> dict:
    """Flanş planları: cep 5 ve 8 mm; 8 mm + Ø6 delik (takımı var); 8 mm + Ø3 delik (takımı yok)."""
    f8 = do.flans(cep_derinligi=8)
    p = {
        "5": do.tam_plan(do.flans(cep_derinligi=5))[1],
        "8": do.tam_plan(f8)[1],
        "d6": do.tam_plan(do.delik_ekle(f8, 6.0))[1],
        "d3": do.tam_plan(do.delik_ekle(f8, 3.0))[1],
    }
    # Testin dayandığı planlar (SPEC 29); değişirse fark testleri anlamsızlaşır.
    assert [(o.feature, o.kind) for o in p["8"].ops] == [
        ("faces[0]", "yuz_alma"),
        ("pockets[0]", "cep"),
        ("holes[0,1,2,3]", "delik"),
    ]
    assert len(p["d6"].ops) == 4 and len(p["d3"].ops) == 3
    return p


def _fark(eski, yeni, **kw) -> dict:
    return plan_farki(eski, yeni, islem_sureleri(eski), islem_sureleri(yeni), **kw)


def _durumlar(f: dict) -> dict[str, str]:
    d = {i.anahtar: i.durum for i in f["islemler"]}
    assert len(d) == len(f["islemler"]), "anahtarlar tekil olmalı"
    return d


def _toplam_tutarli(f: dict, t0, t1) -> None:
    assert f["dt"] == pytest.approx(sum(t1) - sum(t0), abs=1e-9)
    assert f["dt"] == pytest.approx(sum(i.dt for i in f["islemler"]), abs=1e-9)


# --- anahtarlar ----------------------------------------------------------------------------------------


def test_anahtarlar(planlar):
    assert anahtarlar(planlar["8"]) == [YUZ, CEP, DELIKLER]
    assert anahtarlar(replace(planlar["8"], ops=())) == []


def test_anahtarlar_tekrar_numaralanir(planlar):
    """Aynı özellik + tür üç kez: ikinci "#2", üçüncü "#3"; başka anahtar araya girse de sayım sürer."""
    yuz, cep, delik = planlar["8"].ops
    p = replace(planlar["8"], ops=(cep, yuz, cep, delik, cep))
    assert anahtarlar(p) == [CEP, YUZ, CEP + "#2", DELIKLER, CEP + "#3"]


# --- yol özeti -----------------------------------------------------------------------------------------


def test_yol_ozeti_sha256_ve_kararli(planlar):
    ikinci = do.tam_plan(do.flans(cep_derinligi=8))[1]
    ozetler = [yol_ozeti(o) for o in planlar["8"].ops]
    for h in ozetler:
        assert len(h) == 64 and set(h) <= set("0123456789abcdef")
    assert ozetler == [yol_ozeti(o) for o in ikinci.ops]
    assert len(set(ozetler)) == len(ozetler)


def test_yol_ozeti_islem_adindan_bagimsiz(planlar):
    """Ad sıra numarası taşır ("02-cep-T1"); sıra kayınca geometri değişmiş sayılmamalı."""
    for o in planlar["8"].ops:
        baska = replace(o, name="99-baska", op=replace(o.op, name="99-baska"))
        assert yol_ozeti(baska) == yol_ozeti(o)


def test_yol_ozeti_kucuk_yol_degisimi(planlar):
    """Tek hareketin ucu, yalnız başlangıç ya da tek delik merkezi 1 µm kaysa özet değişir."""
    _, cep, delik = planlar["8"].ops
    son = cep.op.moves[-1]
    assert son.type in (MoveType.RAPID, MoveType.LINEAR)
    ucu = (son.end[0], son.end[1], son.end[2] + 1e-3)
    kayik = replace(cep, op=replace(cep.op, moves=[*cep.op.moves[:-1], replace(son, end=ucu)]))
    assert yol_ozeti(kayik) != yol_ozeti(cep)
    s = cep.op.start
    assert yol_ozeti(replace(cep, op=replace(cep.op, start=(s[0], s[1], s[2] + 1e-3)))) != yol_ozeti(cep)
    x, y = delik.op.holes[0]
    kayik = replace(delik, op=replace(delik.op, holes=[(x + 1e-3, y), *delik.op.holes[1:]]))
    assert yol_ozeti(kayik) != yol_ozeti(delik)


def test_yol_ozeti_cevrim_parametreleri(planlar):
    delik = planlar["8"].ops[2]
    h = yol_ozeti(delik)
    assert yol_ozeti(replace(delik, op=replace(delik.op, z=delik.op.z - 0.5))) != h
    assert yol_ozeti(replace(delik, op=replace(delik.op, r=delik.op.r + 0.5))) != h
    assert yol_ozeti(replace(delik, op=replace(delik.op, kind="G83", q=2.0))) != h


# --- süreler -------------------------------------------------------------------------------------------


def _hareket_suresi(op, makine: Machine) -> float:
    tp, t = do.yol(op), 0.0
    p = tp.start
    for m in tp.moves:
        t += move_time(p, m.end, m, Plane.XY, makine)
        p = m.end
    return t


def _hizli(p0, p1, makine: Machine) -> float:
    return move_time(p0, p1, Move(MoveType.RAPID, tuple(p1)), Plane.XY, makine)


@pytest.mark.parametrize("makine", [None, Machine(rapid=(9000.0, 9000.0, 4000.0), accel=800.0)])
def test_sureler_hareketlerden(planlar, makine):
    """İlk işlem tam Σ move_time. Sonrakiler ayrıca bir önceki işlemin sonundan başlangıca giden hızlı
    bağlantı hareketini taşıyabilir (SPEC 05 `simulate` öyle sayar; iskelet açık bırakıyor)."""
    M = makine or Machine()
    ops = planlar["8"].ops
    t = islem_sureleri(planlar["8"], makine)
    assert len(t) == len(ops)
    son = None
    for ti, o in zip(t, ops, strict=True):
        kendi = _hareket_suresi(o, M)
        bag = 0.0 if son is None else _hizli(son, do.yol(o).start, M)
        assert ti == pytest.approx(kendi, rel=1e-9) or ti == pytest.approx(kendi + bag, rel=1e-9)
        assert math.isfinite(ti) and ti > 0
        son = do.yol(o).moves[-1].end


def test_sureler_takim_degisimi(planlar):
    """Değişim süresi c: takım değişen işleme tam c eklenir, aynı takımla sürene eklenmez. İlk takımın
    sayılıp sayılmadığı SPEC'te açık değil: 0 ya da c kabul."""
    ops, c = planlar["d6"].ops, 10.0
    assert [o.tool_id for o in ops] == [1, 1, 20, 21]
    t0 = islem_sureleri(planlar["d6"], Machine(tool_change=0.0))
    t1 = islem_sureleri(planlar["d6"], Machine(tool_change=c))
    ek = [b - a for a, b in zip(t0, t1, strict=True)]
    assert ek[0] == pytest.approx(0.0, abs=1e-9) or ek[0] == pytest.approx(c, abs=1e-9)
    assert ek[1:] == pytest.approx([0.0, c, c], abs=1e-9)


# --- K5: fark ------------------------------------------------------------------------------------------


def test_k5_cep_derinligi(planlar):
    """Cep 5 → 8: yalnız cep `degisti`. Değişen alanlar planların kendisinden hesaplanır."""
    eski, yeni = planlar["5"], planlar["8"]
    f = _fark(eski, yeni)
    assert set(f) == {"islemler", "dt", "dmaliyet", "planlanamayan", "sira_degisti"}
    assert _durumlar(f) == {YUZ: "ayni", CEP: "degisti", DELIKLER: "ayni"}
    assert f["dmaliyet"] is None
    assert f["sira_degisti"] is False
    assert f["planlanamayan"]["yeni"] == [] and f["planlanamayan"]["giden"] == []
    cep = next(i for i in f["islemler"] if i.anahtar == CEP)
    a, b = eski.summary()[1], yeni.summary()[1]
    beklenen = [k for k in ("tool_id", "n", "F", "a_p", "stepover") if a[k] != b[k]] + ["yol"]
    assert cep.ayrinti["alanlar"] == beklenen
    assert cep.ayrinti["sira_eski"] == cep.ayrinti["sira_yeni"] == 1
    assert cep.dt > 0  # 5 mm tek pasoda (a_p = 6), 8 mm iki pasoda iner
    _toplam_tutarli(f, islem_sureleri(eski), islem_sureleri(yeni))
    assert f["dt"] == pytest.approx(cep.dt, abs=1e-9)


def test_k5_ters_yon_isaret(planlar):
    ileri, geri = _fark(planlar["5"], planlar["8"]), _fark(planlar["8"], planlar["5"])
    assert geri["dt"] == pytest.approx(-ileri["dt"], abs=1e-9)
    assert _durumlar(geri) == _durumlar(ileri)


def test_k5_yeni_delik(planlar):
    """Ø6 delik: bir `eklendi`; işlem listesinin sırası (indeksler ve takım değişimi sayısı) değişir."""
    eski, yeni = planlar["8"], planlar["d6"]
    f = _fark(eski, yeni)
    assert _durumlar(f) == {YUZ: "ayni", CEP: "ayni", DELIKLER: "ayni", YENI_DELIK: "eklendi"}
    assert [i.anahtar for i in f["islemler"]] == anahtarlar(yeni)
    e = next(i for i in f["islemler"] if i.durum == "eklendi")
    k = anahtarlar(yeni).index(YENI_DELIK)
    assert e.dt == pytest.approx(islem_sureleri(yeni)[k], abs=1e-9) and e.dt > 0
    assert e.ayrinti["ad_eski"] is None and e.ayrinti["sira_eski"] is None
    assert e.ayrinti["ad_yeni"] == yeni.ops[k].name and e.ayrinti["sira_yeni"] == k
    assert yeni.tool_changes() == eski.tool_changes() + 1
    _toplam_tutarli(f, islem_sureleri(eski), islem_sureleri(yeni))


def test_k5_kalkan_delik(planlar):
    """Ters yön: `kalkti`, dt = −t_eski ve listenin sonunda."""
    eski, yeni = planlar["d6"], planlar["8"]
    f = _fark(eski, yeni)
    son = f["islemler"][-1]
    assert (son.anahtar, son.durum) == (YENI_DELIK, "kalkti")
    assert son.dt == pytest.approx(-islem_sureleri(eski)[3], abs=1e-9) and son.dt < 0
    assert son.ayrinti["ad_yeni"] is None and son.ayrinti["sira_yeni"] is None
    assert son.ayrinti["ad_eski"] == eski.ops[3].name and son.ayrinti["sira_eski"] == 3
    _toplam_tutarli(f, islem_sureleri(eski), islem_sureleri(yeni))


def test_araya_giren_islem_sonrakini_degistirmez(planlar):
    """Yeni işlem başa gelirse ad numaraları ve indeksler kayar; geri kalanlar yine `ayni`, göreli sıra
    değişmez. SPEC 62 §3: eşleşme adrese göredir, ada göre değil."""
    yuz, cep, delik, yeni_delik = planlar["d6"].ops
    ops = tuple(
        replace(o, name=f"{i:02d}-x", op=replace(o.op, name=f"{i:02d}-x"))
        for i, o in enumerate((yeni_delik, yuz, cep, delik), start=1)
    )
    eski, yeni = planlar["8"], replace(planlar["d6"], ops=ops)
    t0, t1 = [1.0, 2.0, 3.0], [7.0, 1.0, 2.0, 3.0]
    f = plan_farki(eski, yeni, t0, t1)
    assert _durumlar(f) == {YENI_DELIK: "eklendi", YUZ: "ayni", CEP: "ayni", DELIKLER: "ayni"}
    assert f["sira_degisti"] is False
    assert f["dt"] == pytest.approx(7.0, abs=1e-12)
    cep_f = next(i for i in f["islemler"] if i.anahtar == CEP)
    assert (cep_f.ayrinti["sira_eski"], cep_f.ayrinti["sira_yeni"]) == (1, 2)


def test_sira_degisti(planlar):
    """Aynı işlemler başka sırada: hepsi `ayni`, `sira_degisti` True, liste yeni planın sırasında."""
    p = planlar["8"]
    ters = replace(p, ops=tuple(reversed(p.ops)))
    f = plan_farki(p, ters, [1.0, 2.0, 3.0], [3.0, 2.0, 1.0])
    assert set(_durumlar(f).values()) == {"ayni"}
    assert f["sira_degisti"] is True
    assert [i.anahtar for i in f["islemler"]] == [DELIKLER, CEP, YUZ]
    assert f["dt"] == pytest.approx(0.0, abs=1e-12)


def test_ayni_plan(planlar):
    """Aynı girdi iki kez planlanınca fark sıfır (nesne kimliğine değil içeriğe bakılır)."""
    f = _fark(planlar["8"], do.tam_plan(do.flans(cep_derinligi=8))[1])
    assert set(_durumlar(f).values()) == {"ayni"}
    assert f["dt"] == 0.0
    assert all(i.dt == 0.0 and i.ayrinti["alanlar"] == [] for i in f["islemler"])


@pytest.mark.parametrize("alan", ["tool_id", "n", "F", "a_p", "stepover"])
def test_tek_alan_degisimi(planlar, alan):
    """Kesme verisinin tek alanı değişince `degisti` ve alanlar yalnız o ad."""
    p = planlar["8"]
    cep = p.ops[1]
    if alan in ("n", "F"):
        yeni_op = replace(cep, spindle=replace(cep.spindle, **{alan: getattr(cep.spindle, alan) * 1.1}))
    elif alan == "tool_id":
        yeni_op = replace(cep, tool_id=99)
    else:
        yeni_op = replace(cep, **{alan: getattr(cep, alan) * 0.9})
    f = plan_farki(p, replace(p, ops=(p.ops[0], yeni_op, p.ops[2])), [1.0, 2.0, 3.0], [1.0, 2.5, 3.0])
    assert _durumlar(f) == {YUZ: "ayni", CEP: "degisti", DELIKLER: "ayni"}
    i = next(i for i in f["islemler"] if i.anahtar == CEP)
    assert i.ayrinti["alanlar"] == [alan]
    assert i.dt == pytest.approx(0.5, abs=1e-12)


def test_ayni_islemin_sure_farki_kaybolmaz(planlar):
    """`ayni` işlemin de dt'si olabilir (ör. takım değişimi yer değiştirir); toplam tutarlı kalır."""
    p = planlar["8"]
    f = plan_farki(p, p, [1.0, 2.0, 3.0], [1.0, 2.0, 13.0])
    assert set(_durumlar(f).values()) == {"ayni"}
    assert [i.dt for i in f["islemler"]] == pytest.approx([0.0, 0.0, 10.0], abs=1e-12)
    assert f["dt"] == pytest.approx(10.0, abs=1e-12)


def test_tekrarli_anahtar_eslesmesi(planlar):
    """Aynı anahtar eskide bir, yenide iki kez: ilki eşleşir, "#2" eklenir."""
    p = planlar["8"]
    yuz, cep, delik = p.ops
    f = plan_farki(p, replace(p, ops=(yuz, cep, cep, delik)), [1.0, 2.0, 3.0], [1.0, 2.0, 4.0, 3.0])
    assert _durumlar(f) == {YUZ: "ayni", CEP: "ayni", CEP + "#2": "eklendi", DELIKLER: "ayni"}
    assert f["dt"] == pytest.approx(4.0, abs=1e-12)


def test_bos_plandan(planlar):
    p = planlar["8"]
    bos = replace(p, ops=())
    f = plan_farki(bos, p, [], [1.0, 2.0, 3.0])
    assert set(_durumlar(f).values()) == {"eklendi"} and f["dt"] == pytest.approx(6.0, abs=1e-12)
    f = plan_farki(p, bos, [1.0, 2.0, 3.0], [])
    assert set(_durumlar(f).values()) == {"kalkti"} and f["dt"] == pytest.approx(-6.0, abs=1e-12)


def test_k5_planlanamayan(planlar):
    """Ø3 delik: takım yok → planlanamayan.yeni; ters yönde giden. Eskiden de planlanamayan
    (opens[0], takim_sigmiyor) iki listede de geçmez."""
    f = _fark(planlar["8"], planlar["d3"])
    assert [(u.feature, u.code) for u in f["planlanamayan"]["yeni"]] == [("holes[4]", "takim_yok")]
    assert f["planlanamayan"]["giden"] == []
    assert set(_durumlar(f).values()) == {"ayni"}
    g = _fark(planlar["d3"], planlar["8"])
    assert [(u.feature, u.code) for u in g["planlanamayan"]["giden"]] == [("holes[4]", "takim_yok")]
    assert g["planlanamayan"]["yeni"] == []


def test_planlanamayan_kod_degisirse(planlar):
    """Anahtar (feature, code): kod değişince eski kod gider, yeni kod gelir."""
    p = planlar["d3"]
    u = next(u for u in p.unplanned if u.feature == "holes[4]")
    diger = tuple(replace(x, code="kesme_verisi_yok") if x is u else x for x in p.unplanned)
    f = _fark(p, replace(p, unplanned=diger))
    assert [(x.feature, x.code) for x in f["planlanamayan"]["yeni"]] == [("holes[4]", "kesme_verisi_yok")]
    assert [(x.feature, x.code) for x in f["planlanamayan"]["giden"]] == [("holes[4]", "takim_yok")]


def test_maliyet(planlar):
    f = _fark(planlar["5"], planlar["8"], maliyet=(120.0, 131.5))
    assert f["dmaliyet"] == pytest.approx(11.5, abs=1e-12)


@pytest.mark.parametrize(
    "t0, t1",
    [
        ([1.0, 2.0], [1.0, 2.0, 3.0]),
        ([1.0, 2.0, 3.0], [1.0, 2.0, 3.0, 4.0]),
        ([1.0, math.nan, 3.0], [1.0, 2.0, 3.0]),
        ([1.0, 2.0, 3.0], [1.0, 2.0, math.inf]),
    ],
    ids=["eski-kisa", "yeni-uzun", "nan", "inf"],
)
def test_gecersiz_sureler(planlar, t0, t1):
    with pytest.raises(ModelError):
        plan_farki(planlar["5"], planlar["8"], t0, t1)


# --- JSON ----------------------------------------------------------------------------------------------


def test_fark_json(planlar):
    for a, b in (("8", "d3"), ("d6", "5")):
        f = _fark(planlar[a], planlar[b])
        J = fark_json(f)
        assert json.loads(json.dumps(J, allow_nan=False)) == J
        assert set(J) == set(f)
        assert len(J["islemler"]) == len(f["islemler"])
        for j, i in zip(J["islemler"], f["islemler"], strict=True):
            assert isinstance(i, IslemFarki)
            assert set(j) == {"anahtar", "durum", "dt", "ayrinti"}
            assert (j["anahtar"], j["durum"], j["dt"]) == (i.anahtar, i.durum, i.dt)
            assert j["durum"] in DURUMLAR
            assert set(j["ayrinti"]) == {"ad_eski", "ad_yeni", "sira_eski", "sira_yeni", "alanlar"}
            assert set(j["ayrinti"]["alanlar"]) <= set(KARSILASTIRILAN)
        for k in ("yeni", "giden"):
            assert J["planlanamayan"][k] == [
                {"feature": u.feature, "code": u.code, "detail": u.detail} for u in f["planlanamayan"][k]
            ]
        assert J["dt"] == f["dt"] and J["sira_degisti"] == f["sira_degisti"]
