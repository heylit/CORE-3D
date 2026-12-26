"""
Global rijitlik matrisi ve yük vektörü birleştirme (tüm eleman tipleri için ortak).

Teori: specs/01-bar.md
"""

from __future__ import annotations

import numpy as np
import scipy.sparse as sp

from core import elements
from core.model import Model, ModelError


def _birlestir(parcalar: list[tuple[list[int], np.ndarray]], n: int) -> sp.csr_matrix:
    """(dofs, eleman matrisi) çiftlerinden n x n seyrek matris; aynı konuma düşen değerler toplanır.

    Üçlüler numpy dizisi olarak tutulur: Python listesinde her sayı ayrı nesnedir ve ince ağda GB'lar tutar.
    """
    if not parcalar:
        return sp.csr_matrix((n, n))
    dof = [np.asarray(d, dtype=np.int32) for d, _ in parcalar]
    rows = np.concatenate([np.repeat(d, len(d)) for d in dof])
    cols = np.concatenate([np.tile(d, len(d)) for d in dof])
    vals = np.concatenate([np.ravel(k) for _, k in parcalar])
    return sp.coo_matrix((vals, (rows, cols)), shape=(n, n)).tocsr()


def assemble_K(model: Model) -> sp.csr_matrix:
    """Tüm elemanların ke matrislerini global K'ya ekler (n_dof x n_dof, seyrek).

    COO biçiminde (satır, sütun, değer) üçlüleri toplanır; tocsr() aynı konumdaki
    değerleri otomatik olarak TOPLAR, bu da birleştirmenin kendisidir.
    """
    parcalar = []
    for e in model.elements:
        eleman = elements.get(e.type)
        k = eleman.ke(e, model)
        parcalar.append((eleman.dofs(e, model), k))
    return _birlestir(parcalar, model.n_dof)


def assemble_F(model: Model) -> np.ndarray:
    """Düğüm kuvvetlerinden global F vektörü (n_dof). Aynı DOF'a birden fazla yük toplanır."""
    F = np.zeros(model.n_dof)
    for ld in model.loads:
        F[model.dof_index(ld.node, ld.dof)] += ld.value
    return F


def assemble_M(model: Model, lumped: bool = False) -> sp.csr_matrix:
    """Tüm elemanların me matrislerini global M'ye ekler (n_dof x n_dof, seyrek) [t].

    assemble_K ile aynı COO birleştirmesi. Eleman me sağlamıyorsa ModelError.
    Teori: specs/45-modal.md
    """
    parcalar = []
    for e in model.elements:
        eleman = elements.get(e.type)
        if not hasattr(eleman, "me"):
            raise ModelError(f"Eleman tipi '{e.type}' kütle matrisi (me) sağlamıyor")
        m = eleman.me(e, model, lumped=lumped)
        parcalar.append((eleman.dofs(e, model), m))
    return _birlestir(parcalar, model.n_dof)


def assemble_Kg(model: Model, sigma0: dict[int, np.ndarray]) -> sp.csr_matrix:
    """Tüm elemanların kg matrislerini global Kg'ye ekler (n_dof x n_dof, seyrek).

    sigma0: eleman id -> eleman gerilmesi (tet4: (6,) Voigt; tet10: (4, 6), Gauss noktası başına).
    kg sağlamayan eleman tipi veya sigma0'da olmayan eleman → ModelError. Teori: specs/68a-burkulma.md
    """
    parcalar = []
    for e in model.elements:
        eleman = elements.get(e.type)
        if not hasattr(eleman, "kg"):
            raise ModelError(f"Eleman tipi '{e.type}' geometrik rijitlik (kg) sağlamıyor")
        if e.id not in sigma0:
            raise ModelError(f"Eleman {e.id} için başlangıç gerilmesi (sigma0) verilmedi")
        k = eleman.kg(e, model, sigma0[e.id])
        parcalar.append((eleman.dofs(e, model), k))
    return _birlestir(parcalar, model.n_dof)
