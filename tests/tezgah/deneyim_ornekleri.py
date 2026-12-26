"""SPEC 62 ikinci aşama testlerinin ortak girdileri: SPEC 26 `ornek_model("flans")`, takımlar, stok.

Flanş: 100 × 70 × 12 plaka, ortada 36 × 24 cep (x 32–68, y 23–47; derinlik `cep_derinligi` = 8), köşelerde
4 adet Ø6.6 boydan boya delik. Örnek takım kütüphanesinde AlMg3 matkabı olmadığı için testler Ø6.6 (T20) ve
Ø6 (T21) uydurma matkap ekler; Ø3 matkap bilerek yoktur (planlanamayan özellik üretir).
"""

from __future__ import annotations

import copy
import json
from dataclasses import replace
from pathlib import Path

from cam.model import CuttingData, Stock, ToolLibrary
from tezgah.komut import yerlestir
from tezgah.modelleme import insa, ornek_model

KOK = Path(__file__).resolve().parents[2]
MALZEME = "AlMg3"
PAY = 1.0  # mm, stok payı (iskelet: komut.STOK_PAYI)
ADIMLAR = ("plaka_eskizi", "plaka", "cep_eskizi", "cep", "delik_eskizi", "delikler")


def ornek_kutuphane() -> ToolLibrary:
    return ToolLibrary.from_dict(
        json.loads((KOK / "examples" / "takim_kutuphanesi.json").read_text(encoding="utf-8"))
    )


def kutuphane() -> ToolLibrary:
    lib = ornek_kutuphane()
    veri = {MALZEME: CuttingData(Vc=80.0, fz=0.08)}
    for kimlik, D in ((20, 6.6), (21, 6.0)):
        lib.add(replace(lib.get(2), id=kimlik, name=f"Matkap D{D:g}", D=D, cutting=veri))
    return lib


def flans(**parametreler) -> dict:
    m = ornek_model("flans")
    m["parametreler"].update({k: str(v) for k, v in parametreler.items()})
    return m


def delik_ekle(model: dict, d: float, derinlik: float | None = None, uv=(50.0, 10.0), **ek) -> dict:
    """Üst yüze delik eklenmiş kopya. (50, 10) cebe ve köşe deliklerine değmez. Çeşit: ek["cesit"]."""
    m = copy.deepcopy(model)
    adim = {"tur": "delik", "cesit": "duz", "d": float(d), "derinlik": derinlik, **ek}
    m["adimlar"] += yerlestir(adim, {"duzlem": {"tur": "XY", "ofset": "=kalinlik"}, "nokta": list(uv)}, m)
    return m


def stok(part, pay: float = PAY) -> Stock:
    """Parça kutusu + pay (XY ve üst); alt pay 0."""
    lo, hi = ([float(v) for v in p] for p in part.bbox)
    return Stock(lo[0] - pay, lo[1] - pay, lo[2], hi[0] + pay, hi[1] + pay, hi[2] + pay)


def tam_plan(model: dict, lib: ToolLibrary | None = None, **kw):
    """Önbelleksiz başvuru: (parça, plan, rapor)."""
    from cam.plan import plan_mill

    p, r = insa(model)
    assert r.hata is None, r.hata
    return p, plan_mill(p, stok(p), kutuphane() if lib is None else lib, MALZEME, **kw), r


def yol(op):
    """İşlemin hareketli yolu (delik çevrimi kanonik açılımıyla)."""
    return op.op.to_toolpath() if hasattr(op.op, "to_toolpath") else op.op
