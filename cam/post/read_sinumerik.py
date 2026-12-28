"""
Sinumerik doğal dil okuyucusu (SPEC 31): program metni → Toolpath listesi.

Kabul: G0 G1 G2 G3 G17 G40 G54..G57 G71 G90 G94, M0 M3 M5 M6 M7 M8 M9 M30, T, D, S, F, `; yorum`.
M7/M8/M9 (soğutma, SPEC AT3) yola yansımaz.
`D` takım değişiminden sonra ve ilk hareketten önce gelmeli; `D0` veya `D`'siz hareket → CamError.
`G70` (inç), `G91`, `CR=`, `AC/IC`, çevrimler, değişkenler → CamError. Mesajlarda 'satır <n>'.

AT4: `MCALL CYCLE81/82/83/84(...)` modal çağrısı ve kapanış `MCALL` okunur; çağrı açıkken her `X.. Y..`
(G0) satırı bir deliktir ve kanonik hareketlere açılır: konuma G0, R = RFP + SDIS'e G0, delme, RTP'ye G0.
CYCLE83: ilk derinlik FDEP, sonraki dalmalar Siemens azalma kuralıyla (dalma_k+1 = dalma_k − DAM, DAM'dan
küçükse DAM); VARI = 1 her dalmadan sonra R'ye çıkar ve son derinliğin `peck_clearance` üstüne iner, VARI = 0
1 mm geri çekilir. CYCLE84: iniş ve çıkış G1, F = SST · PIT. Bekleme (DTB, DTS) yola yansımaz.
Desteklenmeyen parametre (DPR, FDPR, MPIT dolu; VARI ∉ {0, 1}; SDAC ∉ {3, 4, 5}; listede olmayan dolu
parametre) → CamError, sessizce yok sayılmaz. Parametre sırası `format_sinumerik` belgesinde.

Satır, beyaz listeden geçince ISO okuyucusunun (`cam.gcode.reader._Reader`) satırı olarak yürütülür
(`G71` → `G21`); modal durum, yay denetimi ve yol bölme kuralları ISO okuyucusuyla aynıdır.
"""

from __future__ import annotations

import re

from cam.gcode.cycles import hole_moves
from cam.gcode.reader import _Reader
from cam.model import CamError, Move, MoveType, Tool, Toolpath
from cam.post.format_sinumerik import SINUMERIK

_WORD = re.compile(r"([A-Z])([+-]?(?:\d+\.?\d*|\.\d+))")
G_OK = {0, 1, 2, 3, 17, 40, 54, 55, 56, 57, 71, 90, 94}
M_OK = {0, 3, 5, 6, 7, 8, 9, 30}  # M7/M8/M9 soğutma (SPEC AT3): kabul, yola yansımaz
LETTERS = set("GMXYZIJFSTD")
G_REFUSED = {
    70: "G70 (inç) desteklenmiyor; birim dönüşümü yapılmaz",
    91: "G91 (artımsal) desteklenmiyor",
    58: "G58 Siemens'te eksen ofsetidir, iş sıfırı değil",
    59: "G59 Siemens'te eksen ofsetidir, iş sıfırı değil",
}


def _parse(raw: str) -> tuple[list[int], list[int], dict[str, float]] | None:
    """Yorumsuz satır → (G, M, kelimeler); boş satırda None. Beyaz liste dışı her şey CamError."""
    s = raw.split(";", 1)[0].strip().upper()
    if not s:
        return None
    if "=" in s or "(" in s or ")" in s:
        raise CamError(f"desteklenmeyen ifade '{s}' (CR=, AC/IC, değişken, çevrim yok)")
    gs: list[int] = []
    ms: list[int] = []
    w: dict[str, float] = {}
    for tok in s.split():
        m = _WORD.fullmatch(tok)
        if m is None or m.group(1) not in LETTERS:
            raise CamError(f"bilinmeyen kelime '{tok}'")
        letter, v = m.group(1), float(m.group(2))
        if letter in "GM":
            if not v.is_integer():
                raise CamError(f"bilinmeyen {letter} kodu '{tok}'")
            code = int(v)
            if letter == "G":
                if code in G_REFUSED:
                    raise CamError(G_REFUSED[code])
                if code not in G_OK:
                    raise CamError(f"bilinmeyen G kodu G{code}")
                gs.append(21 if code == 71 else code)
            else:
                if code not in M_OK:
                    raise CamError(f"bilinmeyen M kodu M{code}")
                ms.append(code)
        elif letter in w:
            raise CamError(f"'{letter}' kelimesi satırda iki kez var")
        else:
            w[letter] = v
    return gs, ms, w


_MCALL = re.compile(r"MCALL\s*(?:(CYCLE8[1-4])\s*\((.*)\))?")
_SAYI = re.compile(r"[+-]?(?:\d+\.?\d*|\.\d+)")
PARAMS = {
    "CYCLE81": ("RTP", "RFP", "SDIS", "DP", "DPR"),
    "CYCLE82": ("RTP", "RFP", "SDIS", "DP", "DPR", "DTB"),
    "CYCLE83": ("RTP", "RFP", "SDIS", "DP", "DPR", "FDEP", "FDPR", "DAM", "DTB", "DTS", "FRF", "VARI"),
    "CYCLE84": ("RTP", "RFP", "SDIS", "DP", "DPR", "DTB", "SDAC", "MPIT", "PIT", "POSS", "SST", "SST1"),
}
ZORUNLU = {"RTP", "RFP", "SDIS", "DP", "FDEP", "DAM", "SDAC", "PIT", "SST"}
BOS = {"DPR": "DPR (artımlı derinlik)", "FDPR": "FDPR (artımlı ilk derinlik)", "MPIT": "MPIT (diş büyüklüğü)"}
VRT = 1.0  # VARI = 0 talaş kırmada geri çekilme [mm] (Siemens _VRT = 0 → 1 mm)


def _cagri(ad: str, metin: str) -> dict[str, float | None]:
    """`CYCLE8x(...)` parametreleri → ad: değer (boş None). Desteklenmeyen / eksik parametre CamError."""
    ham = [a.strip() for a in metin.split(",")]
    adlar = PARAMS[ad]
    if any(ham[len(adlar) :]):
        raise CamError(f"{ad}: {len(adlar)}. parametreden sonrası desteklenmiyor ('{metin}')")
    p: dict[str, float | None] = {}
    for k, a in enumerate(adlar):
        v = ham[k] if k < len(ham) else ""
        if v and _SAYI.fullmatch(v) is None:
            raise CamError(f"{ad}: {a} sayı olmalı ('{v}')")
        p[a] = float(v) if v else None
        if a in BOS and p[a] is not None:
            raise CamError(f"{ad}: {BOS[a]} desteklenmiyor; boş bırakın")
        if a in ZORUNLU and p[a] is None:
            raise CamError(f"{ad}: {a} verilmemiş")
    if p["SDIS"] < 0:
        raise CamError(f"{ad}: SDIS işaretsiz olmalı ({p['SDIS']:g})")
    if not p["DP"] < p["RFP"] + p["SDIS"] <= p["RTP"]:
        raise CamError(f"{ad}: DP < RFP + SDIS ≤ RTP olmalı (DP={p['DP']:g}, R={p['RFP'] + p['SDIS']:g})")
    if ad == "CYCLE83":
        if p["DAM"] <= 0:
            raise CamError(f"CYCLE83: DAM pozitif olmalı ({p['DAM']:g})")
        if p["VARI"] not in (None, 0.0, 1.0):
            raise CamError(f"CYCLE83: VARI {p['VARI']:g} desteklenmiyor (0 talaş kırma, 1 talaş boşaltma)")
        if p["FRF"] is not None and not 0 <= p["FRF"] <= 1:
            raise CamError(f"CYCLE83: FRF 0..1 olmalı ({p['FRF']:g})")
    if ad == "CYCLE84":
        if p["SDAC"] not in (3.0, 4.0, 5.0):
            raise CamError(f"CYCLE84: SDAC 3, 4 veya 5 olmalı ({p['SDAC']:g})")
        if p["PIT"] <= 0 or p["SST"] <= 0:
            raise CamError("CYCLE84: PIT ve SST pozitif olmalı (sol diş desteklenmiyor)")
    return p


def derinlikler(rfp: float, fdep: float, dam: float, dp: float) -> list[float]:
    """CYCLE83 dalma derinlikleri: ilk FDEP; dalma boyu s_k+1 = s_k − DAM (DAM'dan küçükse DAM); son DP."""
    out: list[float] = []
    d, s = fdep, rfp - fdep
    while d > dp + 1e-9:
        out.append(d)
        s = s - dam if s - dam > dam else dam
        d -= s
    out.append(dp)
    return out


class _SinumerikReader(_Reader):
    """ISO okuyucusu + `D` kuralı: takım değişiminden sonra ilk hareketten önce `D<n>` (n ≥ 1)."""

    def __init__(self, tools: dict[int, Tool], arc_tol: float) -> None:
        super().__init__(tools, SINUMERIK, arc_tol)
        self.d_ok = False
        self.mcall: tuple[str, dict[str, float | None]] | None = None  # açık modal çağrı (AT4)

    def mcall_line(self, s: str) -> None:
        """`MCALL CYCLE8x(...)` açar, yalnız `MCALL` kapatır."""
        m = _MCALL.fullmatch(s)
        if m is None:
            raise CamError(f"MCALL yalnız 'MCALL CYCLE81..84(...)' veya 'MCALL' biçiminde ('{s}')")
        if m.group(1) is None:
            if self.mcall is None:
                raise CamError("kapatılacak modal çağrı (MCALL) yok")
            self.mcall = None
            return
        if self.mcall is not None:
            raise CamError("açık modal çağrı kapanmadan yeni MCALL")
        self.mcall = (m.group(1), _cagri(m.group(1), m.group(2)))

    def delik(self, gs: list[int], ms: list[int], w: dict[str, float]) -> None:
        """Modal çağrı açıkken konum satırı: yalnız G0 X Y; delik hareketleri açık yola eklenir."""
        ad, p = self.mcall
        if ms or set(gs) - {0} or set(w) - {"X", "Y"}:
            raise CamError(f"MCALL {ad} açıkken yalnız 'X.. Y..' konum satırı desteklenir")
        st = self.state
        if self.pending or self.path is None or st.pos is None or not self.d_ok:
            raise CamError(f"MCALL {ad}: delikten önce takım, D ve G0 konumu gerekir")
        if st.distance == "G91":
            raise CamError("G91 altında çevrim desteklenmiyor")
        r, dp, rtp = p["RFP"] + p["SDIS"], p["DP"], p["RTP"]
        if st.pos[2] < r:
            raise CamError(f"{ad}: takım ({st.pos[2]:g}) R düzleminin ({r:g}) altında")
        x, y = w.get("X", st.pos[0]), w.get("Y", st.pos[1])
        if ad == "CYCLE83":
            moves = self.gaga(st.pos, x, y, p, r)
        else:
            feed = p["SST"] * p["PIT"] if ad == "CYCLE84" else st.feed
            if feed is None or feed <= 0:
                raise CamError(f"{ad}: ilerleme (F) yok")
            kind = {"CYCLE81": "G81", "CYCLE82": "G82", "CYCLE84": "G84"}[ad]
            moves = hole_moves(kind, st.pos, x, y, dp, r, rtp, feed)
        self.path.moves += moves
        st.pos = (x, y, rtp)
        st.motion = "G0"

    def gaga(self, p0, x: float, y: float, p: dict, r: float) -> list[Move]:
        """CYCLE83 açılımı (VARI 1: R'ye boşaltma, VARI 0: 1 mm kırma)."""
        F = self.state.feed
        if F is None or F <= 0:
            raise CamError("CYCLE83: ilerleme (F) yok")
        frf = p["FRF"] or 1.0
        c = self.d.peck_clearance
        d = derinlikler(p["RFP"], p["FDEP"], p["DAM"], p["DP"])
        seq = [(MoveType.RAPID, (x, y, p0[2]), None), (MoveType.RAPID, (x, y, r), None)]
        for k, d_k in enumerate(d):
            if k > 0:
                if p["VARI"] == 1.0:
                    seq.append((MoveType.RAPID, (x, y, r), None))
                    seq.append((MoveType.RAPID, (x, y, d[k - 1] + c), None))
                else:
                    seq.append((MoveType.RAPID, (x, y, d[k - 1] + VRT), None))
            seq.append((MoveType.LINEAR, (x, y, d_k), F * frf if k == 0 else F))
        seq.append((MoveType.RAPID, (x, y, p["RTP"]), None))
        moves, prev = [], tuple(float(v) for v in p0)
        for t, pt, f in seq:
            pt = tuple(float(v) for v in pt)
            if pt != prev:
                moves.append(Move(t, pt, f))
                prev = pt
        return moves

    def line(self, gs: list[int], ms: list[int], w: dict[str, float]) -> None:
        if self.mcall is not None:
            self.delik(gs, ms, w)
            return
        if "T" in w:
            self.d_ok = False
        if "D" in w:
            D = w.pop("D")
            if not D.is_integer() or D < 1:
                raise CamError(f"D{D:g}: takım boyu telafisi kapalı (D ≥ 1 olmalı)")
            if any(k in w for k in "XYZIJ"):
                raise CamError("D aynı satırda hareketle yazılmamalı (takım değişiminden sonra ayrı satır)")
            self.d_ok = True
        if any(k in w for k in "XYZIJ") and not self.d_ok:
            raise CamError("D'siz hareket: takım değişiminden sonra D<n> yok (telafisiz takım boyu)")
        super().line(gs, ms, w)


def read_sinumerik(text: str, tools: dict[int, Tool], arc_tol: float = 0.005) -> list[Toolpath]:
    rd = _SinumerikReader(tools, arc_tol)
    for n, raw in enumerate(text.splitlines(), start=1):
        try:
            s = raw.split(";", 1)[0].strip().upper()
            if s.startswith("MCALL"):
                rd.mcall_line(s)
                continue
            parsed = _parse(raw)
            if parsed is not None:
                rd.line(*parsed)
        except CamError as e:
            raise CamError(f"satır {n}: {e}") from None
    if rd.mcall is not None:
        raise CamError("program sonunda modal çağrı (MCALL) açık")
    return rd.finish()
