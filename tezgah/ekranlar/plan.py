"""
SPEC 47a — Plan ekranı: A3 `Ekran` kaydı ve `/api/ekran/plan` uçları (ince katman; hesap _plan_kopru'da).

Uçlar (öneksiz; kabuk /api/ekran/plan altına bağlar):
    GET  /ornekler            → {"sema": 1, "ornekler": [{ad, tur, aciklama, hazir, neden, parca}]}
    GET  /{ad}                → Plan
    GET  /{ad}/ag             → ikili parça ağı; parça yoksa 404
    POST /{ad}/ne_olurdu      gövde {takim_kapat?, takim_ac?, secenek?} → {"plan": Plan, "fark": Fark}
    POST /{ad}/dogrula        → Plan (dogrulama dolu)
    POST /{ad}/ac             gövde {bag} → {"adres": "#/freze?is=..."}
Bilinmeyen örnek → 404; çekirdek hataları kabuğun ortak işleyicisiyle 422.
"""

from __future__ import annotations

import importlib.util
import threading
from typing import Any

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel

from tezgah.ekranlar import Ekran, is_kaydet
from tezgah.ekranlar._plan_kopru import SEMA, PlanOturumu, ag_ikili
from tezgah.ekranlar._plan_ornekler import ACIKLAMA, GEREKTIRIR, KURUCULAR, ORNEKLER, TUR, hazir, ornek

router = APIRouter()

_kilit = threading.RLock()
_oturumlar: dict[str, PlanOturumu] = {}
_aglar: dict[str, bytes] = {}


class NeOlurdu(BaseModel):
    takim_kapat: list[int] = []
    takim_ac: list[int] = []
    secenek: dict[str, Any] = {}  # JSON türü korunur: çekirdeğin hata metni girdinin kendisini yazar


class Ac(BaseModel):
    bag: int


def _oturum(ad: str) -> PlanOturumu:
    """Örneğin oturumu; bilinmeyen örnek → 404, bu kurulumda çalışmayan örnek → 503 (neden metni)."""
    if ad not in KURUCULAR:
        raise HTTPException(404, f"Bilinmeyen plan örneği: {ad!r}")
    neden = hazir(ad)
    if neden is not None:
        raise HTTPException(503, neden)
    if ad not in _oturumlar:
        _oturumlar[ad] = PlanOturumu(ornek(ad))
    return _oturumlar[ad]


@router.get("/ornekler")
def ornekler() -> dict:
    satirlar = []
    for ad in ORNEKLER:
        neden = hazir(ad)
        satir = {"ad": ad, "tur": TUR[ad], "aciklama": ACIKLAMA[ad], "hazir": neden is None, "neden": neden}
        # OCCT istemeyen örnek özellik kaydındandır: parça ağı (/ag) yoktur
        satirlar.append({**satir, "parca": "occt" in GEREKTIRIR[ad]})
    return {"sema": SEMA, "ornekler": satirlar}


@router.get("/{ad}")
def plan(ad: str) -> dict:
    with _kilit:
        return _oturum(ad).json()


@router.get("/{ad}/ag")
def ag(ad: str) -> Response:
    with _kilit:
        g = _oturum(ad).girdi
        if g.part is None:
            raise HTTPException(404, f"'{ad}' örneğinde parça yok (özellik kaydından plan)")
        if ad not in _aglar:
            _aglar[ad] = ag_ikili(*g.part.mesh(0.05))
        return Response(_aglar[ad], media_type="application/octet-stream")


@router.post("/{ad}/ne_olurdu")
def ne_olurdu(ad: str, g: NeOlurdu) -> dict:
    with _kilit:
        return _oturum(ad).ne_olurdu(takim_kapat=g.takim_kapat, takim_ac=g.takim_ac, secenek=g.secenek)


@router.post("/{ad}/dogrula")
def dogrula(ad: str) -> dict:
    with _kilit:
        return _oturum(ad).dogrula()


@router.post("/{ad}/ac")
def ac(ad: str, g: Ac) -> dict:
    with _kilit:
        oturum = _oturum(ad)
        is_ad, tanim = oturum.isler(g.bag)
        is_kaydet(is_ad, tanim)
        ekran = "torna" if oturum.girdi.tur == "torna" else "freze"
        return {"adres": f"#/{ekran}?is={is_ad}"}


def _hazir() -> str | None:
    """SPEC 29 kodu yoksa neden metni."""
    for m in ("cam.plan", "cam.plan_verify"):
        if importlib.util.find_spec(m) is None:
            return f"SPEC 29 ({m}) bu kurulumda yok: otomatik işlem planı kullanılamaz"
    return None


def _sifirla() -> None:
    """Bütün örnek oturumlarını başlangıca döndürür (kapalı takım yok, seçenekler örnek varsayılanı)."""
    with _kilit:
        _oturumlar.clear()


EKRAN = Ekran(
    ad="plan",
    baslik="Plan",
    sira=40,
    tus="4",
    router=router,
    hazir=_hazir,
    sifirla=_sifirla,
)
