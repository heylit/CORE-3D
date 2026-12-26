"""
Parça burkulması köprüsü (SPEC 68a K8): Part → mesh_part → mesnet ve yük → core.burkulma.buckling.

Yük ve mesnet dili `parca_dayanimi` (SPEC 67b) ile aynıdır:
- `sabit`: yüzlerdeki bütün düğümlerin üç DOF'u tutulur.
- `basinc`: (FaceRef, p) [MPa], içe doğru; `kuvvet`: (FaceRef, (Fx, Fy, Fz)) [N], yüz alanına
  düzgün dağıtılır.
  Aynı yüzdeki yükler toplanır; toplam, burkulmanın referans yüküdür.

İnce cidarda kalınlık boyunca en az 2 eleman önerilir. Teori: specs/68a-burkulma.md
"""

from __future__ import annotations

from collections.abc import Sequence

import mesh
from analiz.dayanim import _yuz_alani
from core import yukler
from core.burkulma import BucklingResult, buckling
from core.model import ModelError
from mesh.yuz_esleme import PartMesh


def parca_burkulmasi(
    part,
    h: float,
    malzeme,
    *,
    order: int = 2,
    sabit: Sequence,
    basinc: Sequence[tuple] = (),
    kuvvet: Sequence[tuple] = (),
    n_modes: int = 4,
) -> tuple[PartMesh, BucklingResult]:
    """Parçayı ağlar, yükler ve burkulma çarpanlarını bulur; (ağ, BucklingResult) döndürür.

    `malzeme`: B2 `Malzeme` kaydı (ördek tipleme: `fem_malzemesi()`).
    Mesnet ya da yük yok, bulunamayan yüz, geçersiz n_modes → ModelError.
    """
    from geometry.part import GeometryError

    sabit, basinc, kuvvet = list(sabit), list(basinc), list(kuvvet)
    if not sabit:
        raise ModelError("parca_burkulmasi: en az bir sabit yüz gerekli")
    if not basinc and not kuvvet:
        raise ModelError("parca_burkulmasi: referans yük (basinc ya da kuvvet) gerekli")
    for ref in [*sabit, *(r for r, _ in basinc), *(r for r, _ in kuvvet)]:
        try:
            part.find(ref)
        except GeometryError as hata:
            raise ModelError(str(hata)) from None
    try:
        mat = malzeme.fem_malzemesi()
    except ModelError:
        raise
    except (ValueError, KeyError, LookupError, TypeError) as hata:
        raise ModelError(f"Malzeme FEM kaydına çevrilemedi ({hata})") from None

    pm = mesh.mesh_part(part, h, mat, order=order)
    m = pm.model
    for ref in sabit:
        mesh.fix(m, pm.nodes(part, ref))
    for ref, p in basinc:
        mesh.add_pressure(m, pm.triangles(part, ref), p)
    for ref, F in kuvvet:
        tris = pm.triangles(part, ref)
        F = yukler.vector3(F, f"'{ref}' kuvveti")
        mesh.add_traction(m, tris, F / _yuz_alani(m, tris))
    return pm, buckling(m, n_modes)
