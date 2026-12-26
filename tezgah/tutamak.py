"""
SPEC 62 §4 — sahnede sürüklenebilen ölçü tutamakları (saf, FastAPI'siz test edilir).

Tutamak bir ölçünün sahnedeki yeridir: dünya konumu = taban + yon · (carpan · deger). `yon` birim vektör;
fare eksen boyunca Δs mm kayınca ölçü Δs / carpan değişir (ön yüz: surukle.ts).

Seçili adım = ilk k adımın sonuncusu; yalnız onun ölçüleri verilir (`olcu` = `artimli.olcu_degistir` yolu):
    ekstruzyon : "mesafe" (bitis "boydan_boya" ise yok). taban = seçilen ilk bölgenin dış döngüsünün köşe
                 ortalaması (eskiz düzleminde). yon: yeni / ekle → +normal, "geri" → −normal; kes → −normal,
                 "geri" → +normal. carpan 1, "simetrik" → 1/2.
    delik      : "d" (taban = ilk noktanın yeri, yon = düzlemin xdir'i, carpan 1/2) ve kör delikte "derinlik"
                 (aynı taban, yon = −normal, carpan 1). Boydan boya delikte yalnız "d".
    eskiz      : "olculer/<kısıt sırası>"; length (taban = p0, yon = p0 → p1, carpan 1), diameter (taban =
                 merkez, yon = xdir, carpan 1/2), radius (aynı, carpan 1). Diğer ölçü türlerinin tutamağı yok.

Parametreye bağlı ölçü (SPEC 62 Karar 5): ifade tam olarak bir parametre adıysa ("=kalinlik") sürükleme
parametrenin kendisini değiştirir; parametre başka bir parametrenin adıysa zincirin sonundaki değişir.
Zincirin sonu düz sayı değilse ya da ifade daha karmaşıksa ("=2*kalinlik") tutamak kilitlidir.
"""

from __future__ import annotations

import copy
import dataclasses
import math
import re
from dataclasses import dataclass

import numpy as np

from geometry.part import GeometryError
from sketch.model import Line, Plane, Sketch
from sketch.regions import regions
from tezgah.artimli import Onbellek, olcu_degistir
from tezgah.ifade import IfadeError, degerlendir, parametreleri_coz

AD = re.compile(r"\s*=?\s*([^\W\d]\w*)\s*\Z")
SAYI = re.compile(r"\s*=?\s*[+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?\s*\Z")


@dataclass(frozen=True)
class Tutamak:
    """adim, olcu: ölçünün adresi; etiket: "Derinlik", "Çap" …; deger: şimdiki değer [mm];
    parametre: sürüklenince değişecek parametre (yoksa None); kilit: sürüklenemiyorsa nedeni (yoksa None)."""

    adim: str
    olcu: str
    etiket: str
    deger: float
    parametre: str | None
    kilit: str | None
    taban: tuple[float, float, float]
    yon: tuple[float, float, float]
    carpan: float


def _kaynak(ifade, parametreler: dict) -> tuple[str | None, str | None]:
    """Ölçü ifadesi sürüklenince ne değişir: (parametre adı | None, kilit nedeni | None)."""
    ad, gorulen = None, set()
    while not (isinstance(ifade, int | float) or SAYI.match(str(ifade))):
        m = AD.match(str(ifade))
        if m is None or m[1] not in parametreler or m[1] in gorulen:
            return None, f"Ölçü bir ifadeye bağlı ({str(ifade).strip()}); parametreleri değiştirin"
        ad = m[1]
        gorulen.add(ad)
        ifade = parametreler[ad]
    return ad, None


def _demet(v) -> tuple[float, float, float]:
    return tuple(float(x) for x in v)


def _taban_ekstruzyon(sk: Sketch, adim: dict) -> np.ndarray:
    secim = adim.get("bolgeler", "hepsi")
    bolge = regions(sk)[0 if secim == "hepsi" else secim[0]]
    return sk.plane.to_world(np.mean([s.p0 if hasattr(s, "p0") else s.start for s in bolge.outer], axis=0))


def _olculer(adim: dict, eskizler: dict[str, Sketch]) -> list[tuple]:
    """Adımın (olcu, etiket, ifade, taban, yon, carpan) satırları."""
    if adim["tur"] == "ekstruzyon":
        kes = adim.get("islem", "yeni") == "kes"
        if kes and adim.get("bitis", "mesafe") == "boydan_boya":
            return []
        sk = eskizler[adim["eskiz"]]
        yon = adim.get("yon", "ileri")
        isaret = -1.0 if kes != (yon == "geri") else 1.0
        carpan = 0.5 if yon == "simetrik" else 1.0
        etiket = "Derinlik" if kes else "Mesafe"
        taban = _taban_ekstruzyon(sk, adim)
        return [("mesafe", etiket, adim["mesafe"], taban, isaret * sk.plane.normal, carpan)]
    if adim["tur"] == "delik":
        sk = eskizler[adim["eskiz"]]
        if not adim["noktalar"]:
            return []
        p = sk.points[adim["noktalar"][0]]
        taban = sk.plane.to_world((p.x, p.y))
        L = [("d", "Çap", adim["d"], taban, sk.plane.xdir, 0.5)]
        if adim.get("derinlik") is not None:
            L.append(("derinlik", "Derinlik", adim["derinlik"], taban, -sk.plane.normal, 1.0))
        return L
    return _eskiz_olculeri(adim, eskizler[adim["kimlik"]])


def _eskiz_olculeri(adim: dict, sk: Sketch) -> list[tuple]:
    pl: Plane = sk.plane
    L = []
    for i, c in enumerate(sk.constraints):
        if c.type not in ("length", "diameter", "radius"):
            continue
        ifade = adim.get("olculer", {}).get(str(i), c.value)
        oge = sk.entities[c.refs[0]]
        if c.type == "length" and isinstance(oge, Line):
            a, b = (pl.to_world((sk.points[k].x, sk.points[k].y)) for k in (oge.p0, oge.p1))
            L.append((f"olculer/{i}", "Boy", ifade, a, (b - a) / np.linalg.norm(b - a), 1.0))
        elif c.type != "length":
            m = sk.points[oge.center]
            cap = c.type == "diameter"
            taban = pl.to_world((m.x, m.y))
            satir = ("Çap", 0.5) if cap else ("Yarıçap", 1.0)
            L.append((f"olculer/{i}", satir[0], ifade, taban, pl.xdir, satir[1]))
    return L


def tutamaklar(model: dict, k: int | None = None, onbellek: Onbellek | None = None) -> list[Tutamak]:
    """k. adımın (1'den; None → son adım) tutamakları, yukarıdaki sırayla. k = 0 ya da adım yoksa [].

    k ∉ 0..n → GeometryError; ilk k adımdan biri kurulamıyorsa GeometryError. Model değişmez.
    """
    adimlar = model.get("adimlar", [])
    k = len(adimlar) if k is None else k
    if isinstance(k, bool) or not isinstance(k, int) or not 0 <= k <= len(adimlar):
        raise GeometryError(f"Geçmişte {k!r}. adım yok (0..{len(adimlar)})")
    if k == 0:
        return []
    onbellek = Onbellek() if onbellek is None else onbellek
    ilk = {**model, "adimlar": adimlar[:k]}
    _, rapor = onbellek.insa(ilk)
    if rapor.hata is not None:
        raise GeometryError(f"Model kurulamadı: adım {rapor.hata.kimlik!r}: {rapor.hata.hata}")
    P, adim = model.get("parametreler", {}), adimlar[k - 1]
    ortam = parametreleri_coz(P)
    sonuc = []
    for olcu, etiket, ifade, taban, yon, carpan in _olculer(adim, onbellek.eskizler(ilk)):
        ad, kilit = _kaynak(ifade, P)
        deger = degerlendir(ifade, ortam)
        sonuc.append(
            Tutamak(adim["kimlik"], olcu, etiket, deger, ad, kilit, _demet(taban), _demet(yon), carpan)
        )
    return sonuc


def _ifade(model: dict, adim: str, olcu: str):
    """Var olduğu bilinen ölçünün ifadesi (eskizde olculer'de yoksa kısıtın kendi değeri)."""
    a = next(a for a in model["adimlar"] if a.get("kimlik") == adim)
    if not olcu.startswith("olculer/"):
        return a[olcu]
    i = int(olcu.removeprefix("olculer/"))
    return a.get("olculer", {}).get(str(i), a["eskiz"]["constraints"][i]["value"])


def surukle(model: dict, adim: str, olcu: str, deger: float) -> tuple[dict, dict]:
    """Sürüklenen değeri yazar: (yeni model, degisen). Girdi modeli değişmez.

    Düz sayı ölçüde ("8", 8, "=8") `artimli.olcu_degistir` ile adım değişir; bağlı ölçüde parametre
    değişir, adımdaki ifade aynı kalır. Yeni değer her iki durumda float olarak yazılır.
    degisen = {"tur": "olcu" | "parametre", "ad": "<adim>/<olcu>" | parametre adı,
               "eski": float, "yeni": float}.
    Kilitli ölçü, bilinmeyen adım / ölçü, sonlu olmayan ya da ≤ 0 değer → GeometryError.
    """
    if isinstance(deger, bool) or not isinstance(deger, int | float) or not 0 < deger < math.inf:
        raise GeometryError(f"Sürüklenen ölçü pozitif ve sonlu olmalı ({deger!r})")
    yeni = olcu_degistir(model, adim, olcu, float(deger))  # adres denetimi de burada
    P = model.get("parametreler", {})
    ifade = _ifade(model, adim, olcu)
    ad, kilit = _kaynak(ifade, P)
    if kilit is not None:
        raise GeometryError(f"Adım {adim!r}, {olcu!r}: {kilit}")
    try:
        eski = degerlendir(ifade, parametreleri_coz(P))
    except IfadeError as e:
        raise GeometryError(f"Adım {adim!r}, {olcu!r}: {e}") from None
    if ad is not None:
        yeni = {**copy.deepcopy(model), "parametreler": {**P, ad: float(deger)}}
        return yeni, {"tur": "parametre", "ad": ad, "eski": eski, "yeni": float(deger)}
    return yeni, {"tur": "olcu", "ad": f"{adim}/{olcu}", "eski": eski, "yeni": float(deger)}


def tutamak_json(t: Tutamak) -> dict:
    """Alan adlarıyla sözlük; taban ve yon liste."""
    return {k: list(v) if isinstance(v, tuple) else v for k, v in dataclasses.asdict(t).items()}
