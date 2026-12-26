"""GRBL kuralı (kullanıcı onayı, 2026-12-26): yazılan XY'si başlangıcıyla aynı olan yay iki yarım yaydır.

GRBL 1.1, düzlemde eksen kelimesi olmayan yayı reddeder (hata 26 / 32) ve bitişi başlangıcına eşit yayı
float32 yuvarlaması yüzünden atlayabilir (`tests/reference/test_lehce_simulator.py`). Diğer diller
tek yay yazar.
Orta nokta 2c − p0, Z ortası; yön, merkez ve F aynı.
"""

from __future__ import annotations

from dataclasses import replace

from cam.model import ARCS, Toolpath


def _orta(p0, p1, c) -> tuple[float, float, float]:
    return (2 * c[0] - p0[0], 2 * c[1] - p0[1], (p0[2] + p1[2]) / 2)


def yarim_yol(tp: Toolpath) -> Toolpath:
    """Tam daireleri (3 ondalıkta aynı XY) iki yarım yaya bölünmüş yol; boş yay testlerde yoktur."""
    moves = []
    p0 = tp.start
    for m in tp.moves:
        if m.type in ARCS and all(round(p0[i], 3) == round(m.end[i], 3) for i in (0, 1)):
            moves.append(replace(m, end=_orta(p0, m.end, m.center)))
        moves.append(m)
        p0 = m.end
    return replace(tp, moves=moves)


def yarim_opler(ops) -> list:
    """Op listesi: yollar `yarim_yol`, delik op'ları olduğu gibi."""
    return [yarim_yol(op) if isinstance(op, Toolpath) else op for op in ops]
