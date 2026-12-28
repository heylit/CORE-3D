"""
SPEC 62 — "Komut" ekranı (A3 kaydı): komut paleti ve simülasyon sarma uçları /api/ekran/komut/ altında.

Birinci aşama uçları (gövde ve yanıtlar sema: 1):
    POST /cozumle      {metin, secim?} → {sema, adim, aciklama}
                       KomutError → 422 {"detail", "oneriler", "okumalar"}
    GET  /sarma/{is}/{k} → application/octet-stream, SPEC 24 `kopru.sim_ikili` biçimi: k adımdan sonraki
                       yüzey, başlangıç yüzeyinden (z_ust) farklı her hücrede tek olay (olay k'si = k).
                       `kopru.sim_yuzey(veri, k)` / ön yüzde `yuzeyAt` bu yüzeyi verir. Bilinmeyen iş → 404,
                       k ∉ 0..n → 422.
İkinci aşama:
    POST /uygula   {model_adi, adim, secim?} → {sema, model, fark}
                   `adim` cozumle'nin yerleşimsiz adımı; `komut.yerlestir(adim, secim, model)` ile model
                   ekranının ("model" bölümü) modeline eklenir, A3 `ice_aktar` ile yazılır. Geri al: SPEC 37
                   kabuğunun ara katmanı isteği yakalar (etiket = X-Tezgah-Etiket başlığı).
                   fark = `fark.fark_json(plan_farki(eski, yeni, süreler))`. model_adi güncel modelin adı
                   değilse 404; KomutError → 422 (cozumle gibi); model kurulamazsa 422, model değişmez.
                   Plan yapılamazsa delik yine eklenir: fark null, nedeni ek `plan_hata` alanında.
    GET  /tutamaklar?k= → {sema, model_adi, tutamaklar: [tutamak.tutamak_json]}: güncel modelin k. adımının
                   ölçü tutamakları (k yoksa son adım; `tutamak.tutamaklar`). k ∉ 0..n → 422.
    POST /surukle  {model_adi, adim, olcu, deger, sira, plan? = true}
                   → {sema, sira, model, degisen, fark | null, plan_hata: str | null}
                   Önizleme, modeli değiştirmez. (model, degisen) = `tutamak.surukle(güncel model, …)`:
                   parametreye bağlı ölçüde parametre değişir. Model kurulamazsa, ölçü bilinmiyorsa ya da
                   kilitliyse 422. Katı kurulur ama plan yapılamazsa (CamError) 200: fark null, plan_hata
                   nedeni. plan = false → yalnız model ve degisen (fark ve plan_hata null). Bırakınca ön
                   yüz yanıttaki modeli /api/ekran/model/ PUT ile yazar (geri al oradan).
    POST /surukle/ag {model_adi, adim, olcu, deger, k?} → application/octet-stream: aynı önizleme modelinin
                   ilk k adımının (k yoksa hepsi) katısı, `model_kopru.ag_ikili` biçimi.
    Bütün model uçlarında model_adi güncel modelin adı değilse 404.
    Plan ve süre: `artimli.Onbellek` (ekran başına bir), stok = parça kutusu + STOK_PAYI (alt 0),
    kütüphane KUTUPHANE, malzeme MALZEME, süre `fark.islem_sureleri` (72'ye kadar), maliyet yok (58).
Ctrl+K kabuğundur (KABUK_KISAYOLLARI); kancayla palet her ekranda açılır.
"""

from __future__ import annotations

import copy
import struct
import threading
import weakref
from functools import cache
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np
from fastapi import APIRouter, HTTPException
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel

from cam.library import load_library
from cam.model import CamError, Stock
from core.model import ModelError
from tezgah import SEMA, depo, kopru
from tezgah.ekranlar import Ekran
from tezgah.ekranlar.model import EKRAN as MODEL
from tezgah.komut import KomutError, yerlestir
from tezgah.komut import cozumle as _cozumle
from tezgah.sarma import Sarici

if TYPE_CHECKING:
    from geometry.part import Part
    from tezgah.artimli import Onbellek

router = APIRouter()
IKILI = "application/octet-stream"
KUTUPHANE = Path(__file__).resolve().parents[2] / "examples" / "takim_kutuphanesi.json"
MALZEME = "AlMg3"
STOK_PAYI = 1.0  # mm, XY ve üst stok payı (alt 0)

_kilit = threading.Lock()
_kilit_plan = threading.Lock()  # önbellek ve OCCT kurulumu aynı anda tek istekten
_SARICI: dict[int, Sarici] = {}  # id(tanim) → Sarici; tanım silinince temizlenir


# build123d'yi yükleyen modüller ilk kullanımda yüklenir: sunucunun açılışı onları beklemez.
@cache
def _onbellek() -> Onbellek:
    from tezgah.artimli import Onbellek

    return Onbellek()


def _tutamak():
    from tezgah import tutamak

    return tutamak


def _fark():
    from tezgah import fark

    return fark


def _geometri_hatasi() -> type[ValueError]:
    from geometry.part import GeometryError

    return GeometryError


class CozumleIstek(BaseModel):
    metin: str
    secim: dict | None = None


def _komut_hatasi(e: KomutError) -> JSONResponse:
    govde = {"detail": str(e), "oneriler": list(e.oneriler), "okumalar": list(e.okumalar)}
    return JSONResponse(govde, status_code=422)


@router.post("/cozumle")
def cozumle(i: CozumleIstek):
    try:
        c = _cozumle(i.metin, i.secim)
    except KomutError as e:
        return _komut_hatasi(e)
    return {"sema": SEMA, "adim": c.adim, "aciklama": c.aciklama}


def _sarici(tanim: kopru.IsTanimi) -> Sarici:
    with _kilit:
        s = _SARICI.get(id(tanim))
        if s is None:
            s = _SARICI[id(tanim)] = Sarici.sonuctan(kopru._simule(tanim))
            weakref.finalize(tanim, _SARICI.pop, id(tanim), None)
        return s


def sarma_ikili(s: Sarici, k: int) -> bytes:
    """k anındaki yüzey, `kopru.sim_ikili` biçiminde (z_ust'ten farklı hücre başına bir olay)."""
    g = s._sim.zmap
    z = s.durum(k).ravel().astype(np.float32)
    degisen = np.flatnonzero(z != np.float32(g.zmax))
    ofset = np.zeros(g.nx * g.ny + 1, dtype=np.uint32)
    ofset[degisen + 1] = 1
    ofset = np.cumsum(ofset, dtype=np.uint32)
    m = len(degisen)
    return b"".join(
        [
            struct.pack("<IIII", SEMA, g.nx, g.ny, m),
            kopru._blok(np.array([g.x0, g.y0, g.dx, g.dy, g.zmax, g.zmin], dtype=np.float64)),
            kopru._blok(ofset),
            kopru._blok(np.full(m, k, dtype=np.int32)),
            kopru._blok(z[degisen]),
            kopru._blok(np.zeros(m, dtype=np.int16)),
        ]
    )


@router.get("/sarma/{is_adi}/{k}")
def sarma(is_adi: str, k: int) -> Response:
    if not depo.var_mi(is_adi):
        raise HTTPException(404, f"Bilinmeyen iş: {is_adi!r}")
    tanim = depo.al(is_adi)
    if not isinstance(tanim, kopru.IsTanimi):
        raise HTTPException(422, f"'{is_adi}' bir freze işi değil; sarma ilk sürümde yalnız freze z-haritası")
    s = _sarici(tanim)
    try:
        veri = sarma_ikili(s, k)
    except ModelError as e:
        raise HTTPException(422, str(e)) from None
    return Response(veri, media_type=IKILI)


class UygulaIstek(BaseModel):
    model_adi: str
    adim: dict
    secim: dict | None = None


class OlcuIstek(BaseModel):
    model_adi: str
    adim: str
    olcu: str
    deger: float


class SurukleIstek(OlcuIstek):
    sira: int
    plan: bool = True


class SurukleAgIstek(OlcuIstek):
    k: int | None = None


@cache
def _kutuphane():
    return load_library(KUTUPHANE)


def _model_al(model_adi: str) -> dict:
    m = MODEL.disa_aktar()
    if m.get("ad") != model_adi:
        raise HTTPException(404, f"Güncel model {m.get('ad')!r}, istenen {model_adi!r}")
    return m


def _kurulur(model: dict) -> Part | None:
    """Kurulamayan model → GeometryError; yalnız eskizden oluşan model geçerlidir (katı None)."""
    parca, r = _onbellek().insa(model)
    if r.hata is not None:
        raise _geometri_hatasi()(f"Model kurulamadı: adım {r.hata.kimlik!r}: {r.hata.hata}")
    return parca


def _kati(model: dict) -> Part:
    parca = _kurulur(model)
    if parca is None:
        raise _geometri_hatasi()("Model katı üretmedi")
    return parca


def _plan(model: dict):
    (x0, y0, z0), (x1, y1, z1) = _kati(model).bbox
    a = STOK_PAYI
    stok = Stock(x0 - a, y0 - a, z0, x1 + a, y1 + a, z1 + a)
    _, plan, _ = _onbellek().insa_ve_planla(model, stok, _kutuphane(), MALZEME)
    return plan, _fark().islem_sureleri(plan)


def _fark_hesapla(eski: dict, yeni: dict) -> dict:
    """{"fark", "plan_hata"}: iki modelden biri planlanamıyorsa fark None, nedeni plan_hata'da."""
    planlar = []
    for ad, m in (("Önceki", eski), ("Yeni", yeni)):
        try:
            planlar.append(_plan(m))
        except (CamError, _geometri_hatasi(), ModelError) as e:
            return {"fark": None, "plan_hata": f"{ad} modelin planı yapılamadı: {e}"}
    (p_e, t_e), (p_y, t_y) = planlar
    return {"fark": _fark().fark_json(_fark().plan_farki(p_e, p_y, t_e, t_y)), "plan_hata": None}


@router.post("/uygula")
def uygula(i: UygulaIstek):
    eski = _model_al(i.model_adi)
    yeni = copy.deepcopy(eski)
    try:
        yeni.setdefault("adimlar", []).extend(yerlestir(i.adim, i.secim, eski))
    except KomutError as e:
        return _komut_hatasi(e)
    with _kilit_plan:
        _kati(yeni)
        f = _fark_hesapla(eski, yeni)
    MODEL.ice_aktar(yeni, {})
    yanit = {"sema": SEMA, "model": MODEL.disa_aktar(), "fark": f["fark"]}
    return yanit if f["plan_hata"] is None else {**yanit, "plan_hata": f["plan_hata"]}


@router.get("/tutamaklar")
def tutamaklar(k: int | None = None) -> dict:
    m = MODEL.disa_aktar()
    with _kilit_plan:
        T = _tutamak().tutamaklar(m, k, _onbellek())
    return {"sema": SEMA, "model_adi": m.get("ad"), "tutamaklar": [_tutamak().tutamak_json(t) for t in T]}


@router.post("/surukle")
def surukle(i: SurukleIstek) -> dict:
    eski = _model_al(i.model_adi)
    yeni, degisen = _tutamak().surukle(eski, i.adim, i.olcu, i.deger)
    with _kilit_plan:
        _kurulur(yeni)
        f = _fark_hesapla(eski, yeni) if i.plan else {"fark": None, "plan_hata": None}
    return {"sema": SEMA, "sira": i.sira, "model": yeni, "degisen": degisen, **f}


@router.post("/surukle/ag")
def surukle_ag(i: SurukleAgIstek) -> Response:
    from tezgah import model_kopru

    yeni, _ = _tutamak().surukle(_model_al(i.model_adi), i.adim, i.olcu, i.deger)
    n = len(yeni["adimlar"])
    if i.k is not None and not 0 <= i.k <= n:
        raise HTTPException(422, f"Geçmişte {i.k}. adım yok (0..{n})")
    with _kilit_plan:
        parca = _kati({**yeni, "adimlar": yeni["adimlar"][: i.k]})
        return Response(model_kopru.ag_ikili(parca), media_type=IKILI)


def _sifirla() -> None:
    with _kilit:
        _SARICI.clear()
    with _kilit_plan:
        _onbellek.cache_clear()


EKRAN = Ekran(ad="komut", baslik="Komut", sira=90, router=router, sifirla=_sifirla)
