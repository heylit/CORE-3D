"""
A3 — freze ekranı (SPEC 24'ün ilk ekranı). Uçları SPEC 24'ün `/api/isler`, `/api/is/{ad}/...` uçlarıdır;
onlar kabuğun iş deposu uçları olarak kalır (`tezgah/depo.py`). Ekranın uçları (/api/ekran/freze):
    GET /isler → {"sema", "isler": [{"ad", "ornek"}]}; "ornek" = işin "isler" bölümündeki sırası, dinamik
                 işte null (parametreleri değiştirilemez: iş başka bir ekranın çıktısıdır).
    GET /{ad}/gcode?sogutma=yok|M8|M7 → {"sema", "satirlar": [str]}: indirilecek program (AT11).
                 Parametresiz ya da "yok" → işin `gcode` metinleri; "M8" / "M7" → AT3 soğutma satırlarıyla.
                 Bilinmeyen iş → 404.
Tezgâha gönderme uçları (SPEC 63 K8) `_gonder.py`'dedir.

Bölüm "isler": örnek işlerin işlem başına parametreleri. Dinamik işler (is_kaydet) çekirdek çıktısıdır,
proje dosyasına girmez.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Literal

from fastapi import APIRouter, HTTPException

from tezgah import SEMA, depo, kopru
from tezgah.ekranlar import Ekran, _gonder

router = APIRouter()
router.include_router(_gonder.router)


@router.get("/isler")
def isler() -> dict:
    """Freze ekranında açılabilen işler; başka ekranların işleri (ör. torna) listeye girmez."""
    sira = {ad: i for i, ad in enumerate(depo.ornek_parametreleri())}
    L = []
    for ad in depo.adlar():
        if not depo.var_mi(ad):
            continue
        tanim = depo.al(ad)
        if isinstance(tanim, kopru.IsTanimi):
            # Aynı adlı dinamik iş örneğin yerine geçer: o zaman parametresi değiştirilemez.
            ornek = sira.get(ad) if ad in sira and tanim is depo.al_ornek(ad) else None
            L.append({"ad": ad, "ornek": ornek})
    return {"sema": SEMA, "isler": L}


@router.get("/{ad}/gcode")
def gcode(ad: str, sogutma: Literal["yok", "M8", "M7"] | None = None) -> dict:
    """İndirilecek freze programı; soğutma seçimi G-code'a `coolant` olarak gider (AT11 K2, K4)."""
    if not depo.var_mi(ad):
        raise HTTPException(404, f"Bilinmeyen iş: {ad!r}")
    tanim = depo.al(ad)
    if not isinstance(tanim, kopru.IsTanimi):
        raise HTTPException(404, f"'{ad}' bir freze işi değil")
    return {"sema": SEMA, "satirlar": kopru.program_satirlari(tanim, sogutma)}


def disa_aktar() -> dict:
    """{"sema": 1, "ornekler": [{"ad": iş adı, "parametreler": [işlem başına {anahtar: değer}]}]}."""
    P = depo.ornek_parametreleri()
    return {"sema": SEMA, "ornekler": [{"ad": ad, "parametreler": p} for ad, p in P.items()]}


def ice_aktar(belge: dict, onbellek: Mapping[str, bytes]) -> None:
    """Belgedeki parametrelerle örnek işleri kurar. Bozuk belge → ValueError / KeyError / TypeError;
    çekirdeğin reddettiği değer → CamError. Hata olursa depo değişmez (önce hepsi kurulur)."""
    sema = belge["sema"]
    if not isinstance(sema, int) or isinstance(sema, bool) or sema != SEMA:
        raise ValueError(f"'isler' bölümünün şeması {SEMA} olmalı, {sema!r} verildi")
    P: dict[str, list[dict[str, float]]] = {}
    for o in belge["ornekler"]:
        ad = o["ad"]
        if not isinstance(ad, str):
            raise TypeError(f"İş adı metin olmalı, {type(ad).__name__} verildi")
        P[ad] = [{str(k): float(v) for k, v in p.items()} for p in o["parametreler"]]
    depo.ornekleri_ayarla(P)


def ozet() -> dict[str, float | str]:
    """Etki kartı: iş ve işlem sayısı."""
    P = depo.ornek_parametreleri()
    return {"is_sayisi": len(depo.adlar()), "islem_sayisi": sum(len(p) for p in P.values())}


EKRAN = Ekran(
    ad="freze",
    baslik="Freze",
    sira=10,
    tus="1",
    router=router,
    sifirla=depo.ornekleri_sifirla,
    bolum="isler",
    disa_aktar=disa_aktar,
    ice_aktar=ice_aktar,
    ozet=ozet,
)
