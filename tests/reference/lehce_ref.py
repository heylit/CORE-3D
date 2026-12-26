"""Fanuc dışı freze lehçeleri için projeden bağımsız yürütücüler ve çokçizgi karşılaştırması.

- `grbl_yazilimi`: GRBL 1.1h'nin KENDİ `gcode.c` + `motion_control.c`'si (`scripts/grbl_iz_kur.sh`).
- `sinumerik_yurut`: PyPI `nc-gcode-interpreter` (CEAD, MIT); `flatten_tolerance` yayları G1'e böler.
- `grbl_yay`: GRBL'in tek bir yayda yaptığı tek duyarlıklı (float32) açı hesabı; araç kurulmadan da çalışır.
- `HeidenhainRef`: Klartext için serbest bir yorumlayıcı yok. Bu sınıf `cam.post`'tan hiçbir şey almadan
  kılavuz kurallarından yazıldı; ayrı bir uygulamadır ama bağımsız bir araç DEĞİLDİR.
"""

from __future__ import annotations

import math
import re
import shutil
import subprocess
from dataclasses import dataclass

import numpy as np

from tests.reference.gcode_ref import Canon, RefError

GRBL_IZ = shutil.which("grbl_iz")
ARC_TOL = 0.002  # mm: GRBL $12 varsayılanı ve Sinumerik düzleştirme toleransı
EPS = 0.6e-3  # mm: 3 ondalık yuvarlama + float32 payı


@dataclass
class Adim:
    """Yürütücünün tek doğru parçası (yaylar parçalara bölünmüş)."""

    rapid: bool
    p: np.ndarray
    F: float | None
    S: float | None
    on: bool


def grbl_yazilimi(text: str, tmp_path) -> tuple[list[Adim], list[str]]:
    """Programı GRBL yazılımından geçirir → (adımlar, 'ERROR line=.. code=..' satırları)."""
    f = tmp_path / "grbl.nc"
    f.write_text(text)
    r = subprocess.run([GRBL_IZ, str(f)], capture_output=True, text=True, timeout=60, cwd=tmp_path)
    adimlar, hatalar = [], []
    for ln in r.stderr.splitlines():
        w = ln.split()
        if w[0] in ("RAPID", "FEED"):
            p = np.array([float(v) for v in w[1:4]])
            adimlar.append(Adim(w[0] == "RAPID", p, float(w[4][1:]), float(w[5][1:]), w[6] == "CW"))
        elif w[0] == "ERROR":
            hatalar.append(ln)
    return adimlar, hatalar


def sinumerik_yurut(text: str) -> list[Adim]:
    """Programı nc-gcode-interpreter ile yürütür (yaylar `ARC_TOL` ile düzleştirilir)."""
    from nc_gcode_interpreter import nc_to_dataframe

    df = nc_to_dataframe(text, flatten_tolerance=ARC_TOL)[0]
    adimlar: list[Adim] = []
    p: list[float | None] = [None, None, None]
    F = S = None
    on = False
    for d in df.to_dicts():
        for m in d.get("M") or []:
            on = {"M3": True, "M5": False}.get(m, on)
        F = d["F"] if d.get("F") is not None else F
        S = d["S"] if d.get("S") is not None else S
        q = [d[a] if d.get(a) is not None else p[i] for i, a in enumerate("XYZ")]
        if q != p and None not in q:
            adimlar.append(Adim(d["gg01_motion"] == "G0", np.array(q, dtype=float), F, S, on))
        p = q
    return adimlar


def cokcizgi_farki(exp: list[Canon], act: list[Adim]) -> list[str]:
    """Beklenen kesme hareketleri çokçizgide sırayla var mı: uçlar, yarıçap, yön, boy (tur), F, S."""
    errs: list[str] = []
    cuts = [(act[i - 1].p if i else None, a) for i, a in enumerate(act) if not a.rapid]
    j = 0
    for k, e in enumerate(c for c in exp if c.kind != "rapid"):
        yer = f"kesme {k} ({e.kind})"
        if j >= len(cuts):
            return [*errs, f"{yer}: program bitti"]
        if np.abs(cuts[j][0] - e.p0).max() > EPS:
            errs.append(f"{yer}: başlangıç {cuts[j][0]} ≠ {e.p0}")
        boy = 0.0
        while j < len(cuts):
            p0, a = cuts[j]
            j += 1
            boy += float(np.linalg.norm(a.p - p0))
            if abs(a.F - e.feed) > 0.051 or abs(a.S - round(e.rpm)) > 0.5 or not a.on:
                errs.append(f"{yer}: F {a.F} S {a.S} dönüyor={a.on}; beklenen F {e.feed} S {e.rpm}")
            if e.kind != "arc":
                break
            c = np.array(e.center[:2])
            r = np.linalg.norm(e.p0[:2] - c)
            u, v = p0[:2] - c, a.p[:2] - c
            if max(abs(np.linalg.norm(v) - r), abs(np.linalg.norm((u + v) / 2) - r)) > 0.01:
                errs.append(f"{yer}: çemberden sapma > 0.01 mm")
            donus = u[0] * v[1] - u[1] * v[0]
            if abs(donus) > 1e-4 * r * r and (donus > 0) != e.ccw:
                errs.append(f"{yer}: yay yönü ters")
            if np.abs(a.p - e.p1).max() < EPS and boy > 0.98 * e.length - 0.01:
                break
        if np.abs(a.p - e.p1).max() > EPS:
            return [*errs, f"{yer}: bitiş {a.p} ≠ {e.p1}"]
        if abs(boy - e.length) > max(0.01, 0.01 * e.length):
            errs.append(f"{yer}: boy {boy:.4f} ≠ {e.length:.4f} mm")
    if j < len(cuts):
        errs.append(f"fazladan {len(cuts) - j} kesme parçası")
    return errs


# ------------------------------------------------------------------ GRBL'in yay hesabı (float32)


def grbl_yay(x0, y0, x1, y1, i, j, cw: bool) -> float:
    """GRBL 1.1h `mc_arc`: süpürme açısı [rad]. Hepsi float32; `ARC_ANGULAR_TRAVEL_EPSILON = 5e-7`."""
    f = np.float32
    x0, y0, x1, y1, i, j = map(f, (x0, y0, x1, y1, i, j))
    r0, r1 = -i, -j
    t0, t1 = f(x1 - f(x0 + i)), f(y1 - f(y0 + j))
    a = f(math.atan2(f(f(r0 * t1) - f(r1 * t0)), f(f(r0 * t0) + f(r1 * t1))))
    if cw:
        return float(a - 2 * math.pi) if a >= -5e-7 else float(a)
    return float(a + 2 * math.pi) if a <= 5e-7 else float(a)


_KELIME = re.compile(r"([A-Z])([+-]?\d*\.?\d+|[+-]?\d+\.)")


def grbl_yaylari(text: str) -> list[tuple[int, bool, float, float, float]]:
    """GRBL metnindeki yaylar: (satır, düzlemde eksen kelimesi var mı, GRBL'in süpürmesi, yarıçap, kiriş)."""
    pos = {"X": 0.0, "Y": 0.0}
    g = None
    out = []
    for n, raw in enumerate(text.splitlines(), start=1):
        w = _KELIME.findall(re.sub(r"\([^)]*\)", "", raw))
        for h, v in w:
            if h == "G" and float(v) in (0, 1, 2, 3):
                g = int(float(v))
        d = {h: float(v) for h, v in w if h in "XYZIJ"}
        if not d:
            continue
        x1, y1 = d.get("X", pos["X"]), d.get("Y", pos["Y"])
        if g in (2, 3):
            i, j = d.get("I", 0.0), d.get("J", 0.0)
            a = grbl_yay(pos["X"], pos["Y"], x1, y1, i, j, g == 2)
            out.append(
                (n, "X" in d or "Y" in d, a, math.hypot(i, j), math.hypot(x1 - pos["X"], y1 - pos["Y"]))
            )
        pos = {"X": x1, "Y": y1}
    return out


# ------------------------------------------------------------------ Heidenhain Klartext


class HeidenhainRef:
    """Klartext alt kümesi: L, CC, C, CP, FMAX, TOOL CALL, CYCL DEF 247, M3 M5 M30 M91.

    `~` yalnız satır SONUNDA devam işaretidir: parametre bir sonraki, numarasız satırda gelir
    (HEIDENHAIN TNC 640 çevrim kılavuzu 1303406, CYCL DEF 200 örneği; Autodesk ve GO2cam 247 çıktıları).
    """

    def run(self, text: str) -> list[Canon]:
        self.moves: list[Canon] = []
        self.p: list[float | None] = [None, None, None]
        self.F = self.S = self.T = self.cc = self.preset = None
        self.on = self.bitti = False
        for n, blok in self._bloklar(text):
            try:
                self._blok(n, blok)
            except RefError as e:
                raise RefError(f"blok {n}: {e}") from None
        if not self.bitti:
            raise RefError("M30 yok")
        return self.moves

    @staticmethod
    def _bloklar(text: str):
        satirlar = text.splitlines()
        k = n = 0
        while k < len(satirlar):
            m = re.fullmatch(r"(\d+) (.*)", satirlar[k])
            if m is None or int(m[1]) != n:
                raise RefError(f"blok numarası {n} beklenirken: {satirlar[k]!r}")
            s = m[2].rstrip()
            while s.endswith("~"):
                k += 1
                if k == len(satirlar) or re.match(r"\d", satirlar[k]):
                    raise RefError(f"blok {n}: '~' sonrası devam satırı yok")
                s = s[:-1] + "\n" + satirlar[k].strip()
            if "~" in s:
                raise RefError(f"blok {n}: '~' satır sonunda olmalı, parametre yeni satırda")
            yield n, s
            n, k = n + 1, k + 1

    def _blok(self, n: int, s: str) -> None:
        if s.startswith(("BEGIN PGM", "END PGM", ";")):
            return
        if s.startswith("CYCL DEF 247"):
            m = re.search(r"\n\s*Q339=\+?(\d+)", s)
            if m is None:
                raise RefError("Q339 yok")
            self.preset = int(m[1])
            return
        if m := re.fullmatch(r"TOOL CALL (?:(\d+) )?Z S(\d+)", s):
            if m[1] is not None:
                if self.on:
                    raise RefError("iş mili dönerken takım değişimi")
                self.T = int(m[1])
            self.S = float(m[2])
            return
        tur, *w = s.split()
        if tur == "CC":
            self.cc = (float(w[0][1:]), float(w[1][1:]))
            return
        if tur not in ("L", "C", "CP"):
            raise RefError(f"bilinmeyen blok {s!r}")
        self._hareket(n, tur, w)

    def _hareket(self, n: int, tur: str, w: list[str]) -> None:
        if "R0" not in w or self.preset is None or self.T is None:
            raise RefError("R0, ön ayar (247) veya takım olmadan hareket")
        fmax = "FMAX" in w
        self.on = self.on or "M3" in w
        d: dict[str, float] = {}
        dr = None
        for t in w:
            if m := re.fullmatch(r"(IPA|IZ|X|Y|Z)([+-][\d.]+)", t):
                d[m[1]] = float(m[2])
            elif m := re.fullmatch(r"F(\d[\d.]*)", t):
                self.F = float(m[1])
            elif t in ("DR+", "DR-"):
                dr = t == "DR+"
            elif t not in ("R0", "FMAX", "M3", "M5", "M30", "M91"):
                raise RefError(f"bilinmeyen kelime {t!r}")
        if "M91" in w:
            self.p = [None, None, None]
        else:
            self._yol(n, tur, d, dr, fmax)
        if "M5" in w or "M30" in w:
            self.on = False
        self.bitti = self.bitti or "M30" in w

    def _yol(self, n: int, tur: str, d: dict[str, float], dr: bool | None, fmax: bool) -> None:
        q = [d.get(a, self.p[i]) for i, a in enumerate("XYZ")]
        if tur != "L" and (self.cc is None or dr is None or fmax or None in self.p):
            raise RefError("CC, DR, ilerleme veya başlangıç olmadan yay")
        if tur == "CP":
            if (d["IPA"] > 0) != dr:
                raise RefError("IPA ile DR işareti aynı olmalı")
            a = math.radians(d["IPA"])
            u, v = self.p[0] - self.cc[0], self.p[1] - self.cc[1]
            q = [
                self.cc[0] + u * math.cos(a) - v * math.sin(a),
                self.cc[1] + u * math.sin(a) + v * math.cos(a),
                self.p[2] + d.get("IZ", 0.0),
            ]
            if abs(d["IPA"]) == 360.0:
                q[:2] = self.p[:2]
        elif tur == "C" and abs(math.dist(self.p[:2], self.cc) - math.dist(q[:2], self.cc)) > 0.005:
            raise RefError("yay bitişi çemberde değil")
        if None in q:
            raise RefError("konumu bilinmeyen eksen")
        if None not in self.p:
            tip = "arc" if tur != "L" else "rapid" if fmax else "feed"
            if tip != "rapid" and self.F is None:
                raise RefError("ilerlemesiz kesme")
            p0, p1 = np.array(self.p, dtype=float), np.array(q, dtype=float)
            if tip == "arc" or np.linalg.norm(p1 - p0) > 1e-9:
                self.moves.append(
                    Canon(
                        tip,
                        p0,
                        p1,
                        n,
                        feed=None if fmax else self.F,
                        center=self.cc if tip == "arc" else None,
                        ccw=dr if tip == "arc" else None,
                        spindle_on=self.on,
                        rpm=self.S,
                        tool=self.T,
                    )
                )
        self.p = q
