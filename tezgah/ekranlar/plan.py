"""
SPEC 47a / 47d — Plan ekranı: A3 `Ekran` kaydı ve `/api/ekran/plan` uçları (hesap _plan_kopru'da).

Uçlar (öneksiz; kabuk /api/ekran/plan altına bağlar):
    GET  /ornekler            → {"sema": 1, "ornekler": [{ad, tur, aciklama, hazir, neden, parca}]}
                                yüklenen parçalar da listededir (satırda `kurulum`)
    POST /yukle               gövde {dosya, icerik (base64 STEP)} → satır; parça yalnız bellekte (SPEC 47d)
    POST /{ad}/kurulum        gövde {tur?, yon?, yan?, ust?, alt?} → satır; yalnız yüklenen parça
    GET  /{ad}/gcode/{program}?lehce=&sogutma=yok|M8|M7 → {dosya, satirlar, dogrulandi} (soğutma: AT11)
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
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel

from tezgah.ekranlar import Ekran, is_kaydet
from tezgah.ekranlar._plan_kopru import SEMA, PlanOturumu, ag_ikili
from tezgah.ekranlar._plan_ornekler import (
    ACIKLAMA,
    GEREKTIRIR,
    KURUCULAR,
    OCCT_NEDENI,
    ORNEKLER,
    TUR,
    hazir,
    ornek,
)
from tezgah.ekranlar._plan_yukle import EN_BUYUK_BAYT, YuklenenParca, dosya_adi, step_oku

router = APIRouter()

_kilit = threading.RLock()
_oturumlar: dict[str, PlanOturumu] = {}
_aglar: dict[str, bytes] = {}
_yuklenen: dict[str, YuklenenParca] = {}  # yalnız bellekte; en eskisi başta
_sayac = 0
EN_COK_PARCA = 5


class NeOlurdu(BaseModel):
    takim_kapat: list[int] = []
    takim_ac: list[int] = []
    secenek: dict[str, Any] = {}  # JSON türü korunur: çekirdeğin hata metni girdinin kendisini yazar


class Ac(BaseModel):
    bag: int


class Yukle(BaseModel):
    dosya: str
    icerik: str


class KurulumDegisimi(BaseModel):
    tur: str | None = None
    yon: str | None = None
    yan: float | None = None
    ust: float | None = None
    alt: float | None = None


def _oturum(ad: str) -> PlanOturumu:
    """Örneğin ya da yüklenen parçanın oturumu; bilinmeyen → 404, çalışmayan örnek → 503."""
    if ad in _yuklenen:
        return _oturumlar[ad]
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
    with _kilit:
        satirlar += [y.satir() for y in _yuklenen.values()]
    return {"sema": SEMA, "ornekler": satirlar}


def _birak(ad: str) -> None:
    for d in (_yuklenen, _oturumlar, _aglar):
        d.pop(ad, None)


@router.post("/yukle")
def yukle(g: Yukle) -> dict:
    """STEP'i okur ve listeye ekler. Plan burada kurulmaz: hatası kurulum değiştirilerek giderilebilir."""
    global _sayac
    if importlib.util.find_spec("build123d") is None:
        raise HTTPException(503, OCCT_NEDENI)
    if len(g.icerik) * 3 // 4 - g.icerik[-2:].count("=") > EN_BUYUK_BAYT:  # base64'ün taşıdığı bayt
        raise HTTPException(413, f"Dosya çok büyük: en çok {EN_BUYUK_BAYT // 1024**2} MB")
    dosya = dosya_adi(g.dosya)
    with _kilit:
        y = YuklenenParca(f"parcam_{_sayac + 1}", dosya, step_oku(dosya, g.icerik))
        _sayac += 1
        while len(_yuklenen) >= EN_COK_PARCA:
            _birak(next(iter(_yuklenen)))
        _yuklenen[y.ad] = y
        _oturumlar[y.ad] = PlanOturumu(y.girdi)
        return y.satir()


@router.post("/{ad}/kurulum")
def kurulum(ad: str, g: KurulumDegisimi) -> dict:
    with _kilit:
        y = _yuklenen.get(ad)
        if y is None:
            raise HTTPException(404, f"Yüklenen parça yok: {ad!r}")
        eski = _oturumlar[ad]
        y.degistir(g.model_dump(exclude_none=True))
        yeni = PlanOturumu(y.girdi)
        if yeni.girdi.tur == eski.girdi.tur:  # takım ve seçenekler türe özgü
            yeni.kapali, yeni.secenekler = eski.kapali, eski.secenekler
        _oturumlar[ad] = yeni
        _aglar.pop(ad, None)
        return y.satir()


@router.get("/{ad}/gcode/{program}")
def gcode(
    ad: str, program: int, lehce: str | None = None, sogutma: Literal["yok", "M8", "M7"] | None = None
) -> dict:
    with _kilit:
        return _oturum(ad).gcode(program, lehce, None if sogutma == "yok" else sogutma)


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
    """Örnekleri başlangıca döndürür (kapalı takım yok, varsayılan seçenekler); yüklenenleri siler."""
    global _sayac
    with _kilit:
        for ad in list(_yuklenen):
            _birak(ad)
        _sayac = 0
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
