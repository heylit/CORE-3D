"""
Heidenhain Klartext okuyucusu (SPEC 31): program metni → Toolpath listesi.

Kabul: BEGIN PGM, END PGM, TOOL CALL n Z S, L, CC, C, CP IPA IZ, FMAX, F, R0, DR±, M3 M5 M7 M8 M9 M30 M91,
`CYCL DEF 247 DATUM SETTING ~` ve numarasız devam satırı `Q339=+<n>`, `; yorum`. Blok numaraları 0'dan
ardışık (değilse CamError). FMAX bloğu modal F'yi değiştirmez. RL/RR, IX gibi artımsal koordinat, LP, CT,
RND, CHF, diğer çevrimler, FN / Q parametreleri, END PGM'siz program → CamError. Mesajlarda 'satır <n>'
(1 tabanlı satır sırası).

SPEC AT5: `CYCL DEF 200 DRILLING`, `203 UNIVERSAL DRILLING`, `207 RIGID TAPPING [NEW]`; Q'lar `~` ile süren
numarasız devam satırlarında (`Q<n>=<değer> ;yorum ~`). Çevrim `L ... M99` bloğunun sonunda, bloğun
konumunda bir kez çalışır ve kanonik harekete açılır (`hole_moves` kuralları): FMAX ile Q203 + Q200'e,
dalmalar Q203'ten Q202 adımla (son dalma Q203 + Q201), her dalmadan sonra Q203 + Q200'e (203'te Q208:
0 → Q206, ≥ 99999 → FMAX), dönüşü sonraki dalmanın c = 0,5 mm üstüne FMAX; sonunda FMAX ile
Q203 + max(Q200, Q204). 207: dibe ve geri F = S · |Q239| (iş mili dönmeli). Bekleme süreleri yola yansımaz.
Bilinmeyen / eksik Q, pozitif ya da sıfır Q201, Q395 ≠ 0, 203'te Q212 ≠ 0 veya Q213 ≠ 0, çevrimsiz M99
→ CamError.

Yol bölme, yay denetimi ve modal F, ISO okuyucusunun (`cam.gcode.reader._Reader`) kurallarıyla:
`TOOL CALL`'dan sonraki ilk `L ... FMAX` yolun başlangıcıdır; `M91` bloğundan sonra yeni `TOOL CALL`
gelmeden hareket CamError. Helis `CP IPA IZ`: bitiş, başlangıcın CC çevresinde IPA kadar dönmesidir;
|IPA| > 360 eşit parçalara (her biri ≤ 1 tur) bölünür.
"""

from __future__ import annotations

import math
import re

from cam.gcode.reader import _Reader
from cam.model import R_MIN, CamError, Move, MoveType, Tool, Toolpath
from cam.post.format_heidenhain import FMAX_F, HEIDENHAIN, dondur

_NO = re.compile(r"(\d+) (.*)")
_SAYI = r"[+-]?(?:\d+\.?\d*|\.\d+)"
_EKSEN = re.compile(rf"([XYZ])({_SAYI})")
_BEGIN = re.compile(r"BEGIN PGM (\S+) MM")
_END = re.compile(r"END PGM (\S+) MM")
_PRESET = "CYCL DEF 247 DATUM SETTING"
_QATAMA = re.compile(rf"Q(\d+)\s*=\s*({_SAYI})")  # devam satırı
_CEVRIM = re.compile(
    r"CYCL DEF (200) DRILLING|CYCL DEF (203) UNIVERSAL DRILLING|CYCL DEF (207) RIGID TAPPING(?: NEW)?"
)
# çevrim → (zorunlu Q'lar, isteğe bağlı Q'lar); kılavuz 892905-20 örnek blokları
_Q_KUME = {
    200: ({200, 201, 206, 202, 210, 203, 204, 211}, {395}),
    203: ({200, 201, 206, 202, 210, 203, 204, 212, 213, 205, 211, 208, 256}, {395}),
    207: ({200, 201, 239, 203, 204}, {336}),  # Q336 iş mili açısı: yola yansımaz
}
_TOOL = re.compile(rf"TOOL CALL(?: (\d+))? Z S({_SAYI})")


class _HeidenhainReader(_Reader):
    def __init__(self, tools: dict[int, Tool], arc_tol: float) -> None:
        super().__init__(tools, HEIDENHAIN, arc_tol)
        self.cc: tuple[float, float] | None = None
        self.bitti = False  # M30 geldi
        self.cevrim: tuple[int, dict[int, float]] | None = None  # SPEC AT5: tanımlı çevrim (M99 çağırır)

    # --- çevrimler (SPEC AT5) ------------------------------------------------------------
    def cycl_def(self, s: str, qs: list[str]) -> None:
        """`CYCL DEF` bloğu; `qs` devam satırlarının içeriği (yorumsuz)."""
        q: dict[int, float] = {}
        for t in qs:
            m = _QATAMA.fullmatch(t)
            if m is None:
                raise CamError(f"devam satırı 'Q<n>=<değer>' biçiminde olmalı ('{t}')")
            n = int(m.group(1))
            if n in q:
                raise CamError(f"Q{n} iki kez")
            q[n] = float(m.group(2))
        if s == _PRESET:
            if set(q) != {339} or q[339] != int(q[339]) or q[339] < 0:
                raise CamError(f"'{_PRESET} ~' yalnız numarasız 'Q339=+<n>' devam satırıyla")
            return
        m = _CEVRIM.fullmatch(s)
        if m is None:
            raise CamError(f"desteklenmeyen çevrim '{s}' (247 DATUM SETTING, 200, 203, 207)")
        no = int(next(g for g in m.groups() if g is not None))
        zorunlu, istege = _Q_KUME[no]
        if set(q) - zorunlu - istege:
            raise CamError(f"CYCL DEF {no}: tanınmayan Q {sorted(set(q) - zorunlu - istege)}")
        if zorunlu - set(q):
            raise CamError(f"CYCL DEF {no}: eksik Q {sorted(zorunlu - set(q))}")
        _q_denetim(no, q)
        self.cevrim = (no, q)

    def cevrim_cagir(self) -> None:
        """M99: tanımlı çevrim takımın şimdiki XY'sinde çalışır."""
        if self.cevrim is None:
            raise CamError("M99: tanımlı çevrim yok (önce CYCL DEF 200 / 203 / 207)")
        if self.pending or self.path is None:
            raise CamError("M99: takım (TOOL CALL) ve yol başlangıcı yok")
        p = self.state.pos
        if p is None:
            raise CamError("M99: konum bilinmiyor")
        no, q = self.cevrim
        s = q[203]
        r, z, z_ret = s + q[200], s + q[201], s + max(q[200], q[204])
        if p[2] < r - 1e-9:
            raise CamError(f"M99: takım güvenlik mesafesinin (Z{r:g}) altında (Z{p[2]:g})")
        x, y = p[0], p[1]
        seq: list[tuple[MoveType, float, float | None]] = [(MoveType.RAPID, r, None)]
        if no == 207:
            if not self.spindle_on:
                raise CamError("CYCL DEF 207: iş mili dönmüyor (M3 yok)")
            F = self.state.rpm * abs(q[239])
            seq += [(MoveType.LINEAR, z, F), (MoveType.LINEAR, r, F)]
        else:
            F = q[206]
            geri = (MoveType.RAPID, None)
            if no == 203 and q[208] < FMAX_F:
                geri = (MoveType.LINEAR, q[208] if q[208] > 0 else F)
            d = _dalmalar(s, z, q[202])
            c = min(HEIDENHAIN.peck_clearance, 0.5 * q[202])
            for k, d_k in enumerate(d):
                if k > 0:
                    seq.append((MoveType.RAPID, d[k - 1] + c, None))
                seq.append((MoveType.LINEAR, d_k, F))
                seq.append((geri[0], r, geri[1]))
        seq.append((MoveType.RAPID, z_ret, None))
        prev = tuple(float(v) for v in p)
        for t, zz, f in seq:
            pt = (float(x), float(y), float(zz))
            if pt != prev:
                self.path.moves.append(Move(t, pt, f, None))
                prev = pt
        self.state.pos = prev

    # --- bloklar ----------------------------------------------------------------------
    def blok(self, s: str) -> None:
        if self.bitti:
            raise CamError("M30'dan sonra hareket bloğu olamaz")
        if s.startswith("CYCL DEF"):
            self.cycl_def(s, [])
            return
        if s.startswith("TOOL CALL"):
            self.tool_call(s)
            return
        cins, _, kalan = s.partition(" ")
        if cins == "L":
            self.dogru(kalan.split())
        elif cins == "CC":
            self.merkez(kalan.split())
        elif cins == "C":
            self.c(kalan.split())
        elif cins == "CP":
            self.cp(kalan.split())
        else:
            raise CamError(f"desteklenmeyen blok '{s}'")

    def tool_call(self, s: str) -> None:
        m = _TOOL.fullmatch(s)
        if m is None:
            raise CamError(f"TOOL CALL yalnız 'TOOL CALL <n> Z S<devir>' biçiminde ('{s}')")
        w = {"S": float(m.group(2))}
        if m.group(1) is not None:
            w["T"] = float(m.group(1))
        elif self.state.tool is None:
            raise CamError("takım numarasız TOOL CALL: etkin takım yok")
        self.words(w)

    def kelimeler(self, toks: list[str], izin: str) -> tuple[dict[str, float], set[str]]:
        """Eksen kelimeleri ve bayraklar (R0, FMAX, DR±, M, F). R0 zorunlu; izin dışı her şey CamError."""
        w: dict[str, float] = {}
        bayrak: set[str] = set()
        for t in toks:
            m = _EKSEN.fullmatch(t)
            if m is not None and m.group(1) in izin:
                if m.group(1) in w:
                    raise CamError(f"'{m.group(1)}' blokta iki kez var")
                w[m.group(1)] = float(m.group(2))
            elif t in ("R0", "FMAX", "DR+", "DR-", "M3", "M5", "M7", "M8", "M9", "M30", "M91", "M99"):
                bayrak.add(t)
            elif re.fullmatch(rf"F{_SAYI}", t):
                if "F" in w:
                    raise CamError("F blokta iki kez var")
                w["F"] = float(t[1:])
            elif t in ("RL", "RR"):
                raise CamError(f"{t} (yarıçap telafisi) desteklenmiyor; yalnız R0")
            else:
                raise CamError(f"bilinmeyen kelime '{t}'")
        if "R0" not in bayrak:
            raise CamError("R0 yok (yarıçap telafisi modal kalabilir; her blokta R0 yazılmalı)")
        return w, bayrak

    def m_kodlari(self, bayrak: set[str]) -> None:
        if "M3" in bayrak:
            self.spindle_on = True
        if "M5" in bayrak:
            self.spindle_on = False
        if "M30" in bayrak:
            self.spindle_on = False
            self.bitti = True

    def ilerleme(self, w: dict[str, float]) -> None:
        if "F" in w:
            if not w["F"] > 0:
                raise CamError(f"ilerleme pozitif olmalı (F{w['F']:g})")
            self.state.feed = w["F"]

    def dogru(self, toks: list[str]) -> None:
        w, bayrak = self.kelimeler(toks, "XYZ")
        if not any(k in w for k in "XYZ"):
            raise CamError("L bloğunda eksen yok")
        if "M91" in bayrak:
            if set(w) != {"Z"} or "FMAX" not in bayrak or bayrak - {"R0", "FMAX", "M91"}:
                raise CamError("M91 yalnız 'L Z<v> R0 FMAX M91' biçiminde destekleniyor")
            self.state.pos = None
            self.g53 = True
            return
        if "FMAX" in bayrak:
            if "F" in w:
                raise CamError("FMAX ve F aynı blokta")
            self.add(MoveType.RAPID, self.target(w))
        else:
            self.ilerleme(w)
            self.add(MoveType.LINEAR, self.target(w))
        self.m_kodlari(bayrak)
        if "M99" in bayrak:
            if "M30" in bayrak:
                raise CamError("M99 ve M30 aynı blokta")
            self.cevrim_cagir()

    def merkez(self, toks: list[str]) -> None:
        w = {}
        for t in toks:
            m = _EKSEN.fullmatch(t)
            if m is None or m.group(1) not in "XY" or m.group(1) in w:
                raise CamError(f"CC yalnız 'CC X<x> Y<y>' biçiminde ('{t}')")
            w[m.group(1)] = float(m.group(2))
        if set(w) != {"X", "Y"}:
            raise CamError("CC'de X ve Y yazılmalı")
        self.cc = (w["X"], w["Y"])

    def yon(self, bayrak: set[str]) -> MoveType:
        dr = bayrak & {"DR+", "DR-"}
        if len(dr) != 1:
            raise CamError("yayda yön (DR+ / DR-) yok")
        if bayrak & {"FMAX", "M91", "M99"}:
            raise CamError("yayda FMAX / M91 / M99 olamaz")
        if self.cc is None:
            raise CamError("yay merkezi (CC) tanımlanmamış")
        return MoveType.ARC_CCW if "DR+" in dr else MoveType.ARC_CW

    def c(self, toks: list[str]) -> None:
        w, bayrak = self.kelimeler(toks, "XY")
        t = self.yon(bayrak)
        if set(w) - {"F"} != {"X", "Y"}:
            raise CamError("C'de X ve Y yazılmalı")
        p0 = self.state.pos
        if p0 is None:
            raise CamError("yay başlangıcı bilinmiyor")
        self.ilerleme(w)
        p1 = (w["X"], w["Y"], p0[2])
        self.add(t, p1, self.check_arc(p0, p1, self.cc))
        self.m_kodlari(bayrak)

    def cp(self, toks: list[str]) -> None:
        if len(toks) < 2 or not toks[0].startswith("IPA") or not toks[1].startswith("IZ"):
            raise CamError("CP yalnız 'CP IPA<açı> IZ<dz> DR± R0 [F]' biçiminde")
        try:
            ipa, iz = float(toks[0][3:]), float(toks[1][2:])
        except ValueError:
            raise CamError(f"CP sayısı çözülemedi ('{toks[0]} {toks[1]}')") from None
        w, bayrak = self.kelimeler(toks[2:], "")
        t = self.yon(bayrak)
        if ipa == 0 or (ipa > 0) != (t is MoveType.ARC_CCW):
            raise CamError(f"IPA{ipa:+g} yönle (DR) uyuşmuyor")
        p0 = self.state.pos
        if p0 is None:
            raise CamError("helis başlangıcı bilinmiyor")
        if math.hypot(p0[0] - self.cc[0], p0[1] - self.cc[1]) < R_MIN:
            raise CamError("helis yarıçapı sıfır")
        self.ilerleme(w)
        k = math.ceil(abs(ipa) / 360.0 - 1e-12)  # parça başına en çok bir tur
        for n in range(1, k + 1):
            p = self.state.pos
            if abs(ipa / k) == 360.0:
                xy = (p[0], p[1])  # tam tur: bitiş başlangıca tam eşit
            else:
                xy = dondur(p, self.cc, ipa / k)
            self.add(t, (xy[0], xy[1], p0[2] + iz * n / k), self.cc)
        self.m_kodlari(bayrak)


def _q_denetim(no: int, q: dict[int, float]) -> None:
    """Desteklenen değer aralıkları; dışı CamError (sessizce yok sayılmaz)."""
    if not q[201] < 0:
        raise CamError(
            f"CYCL DEF {no}: Q201 (derinlik) negatif olmalı (Q201={q[201]:+g}; + yön desteklenmiyor)"
        )
    for n in (200, 204, 210, 211, 205, 256):
        if n in q and q[n] < 0:
            raise CamError(f"CYCL DEF {no}: Q{n} negatif olamaz ({q[n]:g})")
    if q.get(395, 0.0) != 0:
        raise CamError(f"CYCL DEF {no}: Q395={q[395]:g} desteklenmiyor (yalnız 0: takım ucu)")
    if no in (200, 203):
        if not q[206] > 0 or not q[202] > 0:
            raise CamError(f"CYCL DEF {no}: Q206 ve Q202 pozitif olmalı")
    if no == 203:
        if q[212] != 0 or q[213] != 0:
            raise CamError("CYCL DEF 203: yalnız Q212 = 0 ve Q213 = 0 (her dalmada tam geri çekme)")
        if q[208] < 0:
            raise CamError(f"CYCL DEF 203: Q208 negatif olamaz ({q[208]:g})")
    if no == 207 and q[239] == 0:
        raise CamError("CYCL DEF 207: Q239 (hatve) sıfır olamaz")


def _dalmalar(s: float, z: float, q202: float) -> list[float]:
    """Q203'ten Q202 adımla dalma Z'leri; son dalma tam dipte."""
    n = max(1, math.ceil((s - z) / q202 - 1e-9))
    return [s - k * q202 for k in range(1, n)] + [z]


def read_heidenhain(text: str, tools: dict[int, Tool], arc_tol: float = 0.005) -> list[Toolpath]:
    return yurut(_HeidenhainReader(tools, arc_tol), text)


def yurut(rd: _HeidenhainReader, text: str) -> list[Toolpath]:
    """Blok numaraları, BEGIN / END PGM, yorumlar ve `~` devam satırları; bloklar `rd.blok`'a, çok satırlı
    `CYCL DEF` blokları `rd.cycl_def`'e gider (SPEC 51 paylaşır)."""
    ad: str | None = None
    son = False
    bas: str | None = None  # '~' ile süren bloğun başlığı
    qs: list[str] = []  # devam satırlarının içeriği
    n_devam = 0  # numarasız devam satırı sayısı
    satirlar = text.splitlines()
    for n, raw in enumerate(satirlar, start=1):
        try:
            if not raw.strip():
                continue
            surer = raw.rstrip().endswith("~")
            if bas is not None:
                t = raw.split(";", 1)[0].strip().rstrip("~").strip().upper()
                if not t.startswith("Q"):
                    raise CamError(
                        f"'~' sonrası numarasız 'Q<n>=<değer>' devam satırı bekleniyordu ('{raw}')"
                    )
                n_devam += 1
                qs.append(t)
                if not surer:
                    rd.cycl_def(bas, qs)
                    bas = None
                continue
            m = _NO.fullmatch(raw.strip())
            if m is None:
                raise CamError(f"blok numarası yok ('{raw}')")
            no = n - 1 - n_devam
            if int(m.group(1)) != no:
                raise CamError(f"blok numarası {no} bekleniyordu, {m.group(1)} geldi (eksik blok)")
            s = m.group(2).split(";", 1)[0].strip().upper()
            if son:
                raise CamError("END PGM'den sonra blok olamaz")
            if n == 1:
                b = _BEGIN.fullmatch(s)
                if b is None:
                    raise CamError("program 'BEGIN PGM <ad> MM' ile başlamalı")
                ad = b.group(1)
                continue
            if not s:
                continue  # yorum bloğu
            e = _END.fullmatch(s)
            if e is not None:
                if e.group(1) != ad:
                    raise CamError(f"END PGM adı '{e.group(1)}', BEGIN PGM '{ad}'")
                son = True
                continue
            if surer and s.endswith("~"):
                if rd.bitti:
                    raise CamError("M30'dan sonra blok olamaz")
                bas = s[:-1].strip()
                if not bas.startswith("CYCL DEF"):
                    raise CamError(f"'~' (devam) yalnız CYCL DEF bloğunda destekleniyor ('{s}')")
                qs = []
                continue
            rd.blok(s)
        except CamError as err:
            raise CamError(f"satır {n}: {err}") from None
    if bas is not None:
        raise CamError(f"satır {len(satirlar)}: '~' ile süren blok bitmedi")
    if not son:
        raise CamError(f"satır {len(satirlar)}: END PGM yok (program eksik)")
    return rd.finish()
