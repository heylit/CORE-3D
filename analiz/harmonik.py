"""
Parça harmonik tepki köprüsü (SPEC 68c K6): Part → mesh_part → mesnet ve yük → core.harmonik.harmonic_modal.

Yük ve mesnet dili `parca_dayanimi` (SPEC 67b) ve `parca_burkulmasi` (SPEC 68a) ile aynıdır:
- `sabit`: yüzlerdeki bütün düğümlerin üç DOF'u tutulur.
- `basinc`: (FaceRef, p) [MPa], içe doğru; `kuvvet`: (FaceRef, (Fx, Fy, Fz)) [N], yüz alanına
  düzgün dağıtılır. Yükler aynı fazda harmonik genliklerdir.

Mesnet ve yük `pm.model` üzerinde kalır: aynı ağla statik çözüm ve modal analiz yapılabilir.
Teori: specs/68c-harmonik-tepki.md
"""

from __future__ import annotations

from collections.abc import Sequence

import mesh
from analiz.dayanim import _yuz_alani
from core import yukler
from core.harmonik import FRF, harmonic_modal
from core.model import ModelError
from mesh.yuz_esleme import PartMesh


def parca_harmonik(
    part,
    h: float,
    malzeme,
    *,
    order: int = 2,
    sabit: Sequence,
    basinc: Sequence[tuple] = (),
    kuvvet: Sequence[tuple] = (),
    f: Sequence[float],
    zeta: float | Sequence[float],
    n_modes: int,
    residual: bool = True,
) -> tuple[PartMesh, FRF]:
    """Parçayı ağlar, yükler ve modal süperpozisyonla FRF'yi bulur; (ağ, FRF) döndürür.

    `malzeme`: B2 `Malzeme` kaydı (ördek tipleme: `fem_malzemesi()`, ρ > 0 gerekir).
    Mesnet ya da yük yok, bulunamayan yüz, geçersiz f / zeta / n_modes → ModelError.
    """
    from geometry.part import GeometryError

    sabit, basinc, kuvvet = list(sabit), list(basinc), list(kuvvet)
    if not sabit:
        raise ModelError("parca_harmonik: en az bir sabit yüz gerekli")
    if not basinc and not kuvvet:
        raise ModelError("parca_harmonik: harmonik yük (basinc ya da kuvvet) gerekli")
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
    return pm, harmonic_modal(m, f, zeta=zeta, n_modes=n_modes, residual=residual)
