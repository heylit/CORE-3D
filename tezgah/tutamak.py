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

from dataclasses import dataclass

from tezgah.artimli import Onbellek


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


def tutamaklar(model: dict, k: int | None = None, onbellek: Onbellek | None = None) -> list[Tutamak]:
    """k. adımın (1'den; None → son adım) tutamakları, yukarıdaki sırayla. k = 0 ya da adım yoksa [].

    k ∉ 0..n → GeometryError; ilk k adımdan biri kurulamıyorsa GeometryError. Model değişmez.
    """
    raise NotImplementedError("SPEC 62: tutamaklar")


def surukle(model: dict, adim: str, olcu: str, deger: float) -> tuple[dict, dict]:
    """Sürüklenen değeri yazar: (yeni model, degisen). Girdi modeli değişmez.

    Düz sayı ölçüde ("8", 8, "=8") `artimli.olcu_degistir` ile adım değişir; bağlı ölçüde parametre
    değişir, adımdaki ifade aynı kalır. Yeni değer her iki durumda float olarak yazılır.
    degisen = {"tur": "olcu" | "parametre", "ad": "<adim>/<olcu>" | parametre adı,
               "eski": float, "yeni": float}.
    Kilitli ölçü, bilinmeyen adım / ölçü, sonlu olmayan ya da ≤ 0 değer → GeometryError.
    """
    raise NotImplementedError("SPEC 62: surukle")


def tutamak_json(t: Tutamak) -> dict:
    """Alan adlarıyla sözlük; taban ve yon liste."""
    raise NotImplementedError("SPEC 62: tutamak_json")
