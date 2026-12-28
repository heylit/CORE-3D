"""
Heidenhain TNC 640 / 620 / 530 Klartext biçimleyicisi (SPEC 31).

`plan()`'ın bloklarını biçimler; karar vermez.
- Blok numarası 0'dan ardışık; `0 BEGIN PGM <ad> MM` … `<n> END PGM <ad> MM`.
- `L X+10 Y-2.5 R0 F300`: işaretli sayı, sondaki sıfırlar atılır; her `L`'de `R0`; yalnız değişen eksenler.
- `FMAX` yalnız o blokta geçerli; kesme `F`'si modaldır (FMAX'tan sonra tekrar yazılmaz).
- Yay: `CC X Y` (her yayda) sonra `C X Y DR± R0 F`; helis `CP IPA±<derece, 4 ondalık> IZ±<dz> DR± R0 F`.
- Takım `TOOL CALL n Z S<rpm>`; `M3` ilk hareket bloğunda, `M5` geri çekme bloğunda.
- Soğutma (SPEC AT3): `M8` / `M7` `M3`'ün bloğunda ondan sonra; `M9` `M5` / `M30`'un bloğunda ondan önce.
- İş sıfırı: `presets` eşlemesiyle `CYCL DEF 247 DATUM SETTING ~`, ardından numarasız devam
  satırı `  Q339=+<n>`; eşleme yoksa CamError.
- Makine Z'si (`tool_change_z`): `L Z+<v> R0 FMAX M91`. Program sonu `L Z+<safe_z> R0 FMAX M30`.
Delik op'ları `HEIDENHAIN`'de kanonik açılımla. Kaynak: HEIDENHAIN TNC 640 Klartext User's Manual (ID 892903).

Çevrimli lehçe (SPEC AT5, `HEIDENHAIN_CEVRIM`, `post(..., cycles=True)`):
G81 / G82 → `CYCL DEF 200 DRILLING`, G83 → `CYCL DEF 203 UNIVERSAL DRILLING`,
G84 → `CYCL DEF 207 RIGID TAPPING`; Q satırları numarasız devam satırı (`~`), her delik
`L X.. Y.. R0 FMAX M99`. Q sırası ve anlamı HEIDENHAIN TNC 640 "Cycle Programming" kılavuzunun
(ID 892905-20, bölüm 3.3, 3.6, 4) örnek bloklarıyla aynı:
- 200: Q200 güvenlik mesafesi, Q201 derinlik, Q206 dalma F, Q202 dalma derinliği, Q210 üstte bekleme,
  Q203 yüzey koordinatı, Q204 2. güvenlik mesafesi, Q211 dipte bekleme, Q395 derinlik referansı.
- 203: Q200 Q201 Q206 Q202 Q210 Q203 Q204, Q212 azalma, Q213 talaş kırma sayısı, Q205 en küçük dalma,
  Q211, Q208 geri çekme F (99999 = FMAX), Q256 talaş kırma geri çekmesi, Q395.
- 207: Q200 Q201, Q239 hatve (F = S · |Q239| denetimin hesabı), Q203 Q204.
Eşleme: Q203 = R (yüzey R düzlemi sayılır; plan malzeme üstünü bilmez), Q200 = 0, Q201 = dip − R,
G98 → Q204 = başlangıç Z − R, G99 → Q204 = 0 (çevrim Q203 + max(Q200, Q204)'e döner). Böylece dalmalar
ISO G83 gibi R'den Q202 adımla ölçülür. Çevrim Q206'yı modal F yapmadığından çevrimden sonraki ilk kesme
F'yi yeniden yazar.
"""

from __future__ import annotations

import math
from dataclasses import replace

from cam.gcode.dialect import Dialect
from cam.gcode.modal import fmt, snap
from cam.model import CamError
from cam.post.blocks import (
    Arc,
    Block,
    Comment,
    Coolant,
    Cycle,
    CycleEnd,
    End,
    Linear,
    MachineZ,
    Rapid,
    Spindle,
    Start,
    ToolChange,
)

__all__ = ["HEIDENHAIN", "HEIDENHAIN_CEVRIM", "format_heidenhain"]

HEIDENHAIN = Dialect(
    name="Heidenhain",
    decimals=3,
    feed_decimals=1,
    line_numbers=False,
    line_step=1,
    header=(),
    footer=(),
    tool_change="M6",
    canned_cycles=False,
    peck_clearance=0.5,
)

# SPEC AT5: çevrimli lehçe (G84 doğrudan rijit: denetim F'yi S · Q239'dan hesaplar, M29 yok)
HEIDENHAIN_CEVRIM = replace(HEIDENHAIN, canned_cycles=True, rigid_tap="g84")

# (no, ad, Q satırları sırası ve yorumları): kılavuz 892905-20 örnek blokları
CEVRIM_ADI = {200: "DRILLING", 203: "UNIVERSAL DRILLING", 207: "RIGID TAPPING"}
Q_YORUM = {
    200: "SET-UP CLEARANCE",
    201: "DEPTH",
    202: "PLUNGING DEPTH",
    203: "SURFACE COORDINATE",
    204: "2ND SET-UP CLEARANCE",
    205: "MIN. PLUNGING DEPTH",
    206: "FEED RATE FOR PLNGNG",
    208: "RETRACTION FEED RATE",
    210: "DWELL TIME AT TOP",
    211: "DWELL TIME AT DEPTH",
    212: "DECREMENT",
    213: "NR OF BREAKS",
    239: "PITCH",
    256: "DIST. FOR CHIP BRKNG",
    395: "DEPTH REFERENCE",
}
Q_SIRA = {
    200: (200, 201, 206, 202, 210, 203, 204, 211, 395),
    203: (200, 201, 206, 202, 210, 203, 204, 212, 213, 205, 211, 208, 256, 395),
    207: (200, 201, 239, 203, 204),
}
FMAX_F = 99999.0  # Q208 = 99999 → FMAX ile geri çekme
HATVE_DECIMALS = 4

IPA_DECIMALS = 4  # helis açısı ondalığı (derece)
CC_DECIMALS = 4  # helis (CP) merkezi ondalığı: TNC giriş çözünürlüğü 0.1 µm (doğrulanmalı)
CC_ARAMA = 2  # orta dikmedeki merkezin çevresinde ±2 ızgara basamağı


def sayi(v: float, decimals: int) -> str:
    """İşaretli, noktasız sayı: 10 → '+10', -2.5 → '-2.5', 0 → '+0'."""
    s = fmt(v, decimals).rstrip(".")
    return s if s.startswith("-") else "+" + s


def dondur(p, c, derece: float) -> tuple[float, float]:
    """`p` noktasını `c` merkezi çevresinde `derece` kadar döndürür (okuyucunun CP hesabı)."""
    a = math.radians(derece)
    dx, dy = p[0] - c[0], p[1] - c[1]
    return (c[0] + dx * math.cos(a) - dy * math.sin(a), c[1] + dx * math.sin(a) + dy * math.cos(a))


def _ipa(S, E, c, ccw: bool) -> float:
    """S'den E'ye `c` çevresinde süpürme [derece], 4 ondalık: DR+ için (0, 360], DR- için [−360, 0)."""
    a = math.degrees(math.atan2(E[1] - c[1], E[0] - c[0]) - math.atan2(S[1] - c[1], S[0] - c[0]))
    a = a % 360.0 if ccw else -((-a) % 360.0)
    a = round(a, IPA_DECIMALS)
    if a == 0.0:
        a = 360.0 if ccw else -360.0
    return a


def helis(S, T, c0, ccw: bool, decimals: int) -> tuple[tuple[float, float], float]:
    """Kısmi helis için (CC, IPA): S tezgâhın gerçek başlangıcı, T model bitişi, c0 yuvarlanmış merkez.

    `CP` bitişi yazılmaz, S'nin CC çevresinde IPA kadar dönmesidir; S ve c0'dan geçen çember T'den
    1.4·10⁻³ mm'ye kadar uzak geçebilir. CC, S ile T'nin orta dikmesine c0'ın izdüşümüdür (|CC − S| =
    |CC − T|); `CC_DECIMALS` ondalığa yuvarlanır ve çevresindeki ±2 ızgara noktasından okunan bitişi
    T'ye en yakın yapan seçilir. Yarıçap farkı ≤ 2·0.7·10⁻⁴ mm kalır (3 ondalıklı ızgarada eksene paralel
    kirişte 10⁻³'e çıkardı). c0 tutuyorsa (hata ≤ 10⁻⁹) c0 yazılır."""

    def hata(c):
        a = _ipa(S, T, c, ccw)
        p = dondur(S, c, a)
        return max(abs(p[0] - T[0]), abs(p[1] - T[1])), a

    e0, a0 = hata(c0)
    if e0 <= 1e-9:
        return c0, a0
    m = ((S[0] + T[0]) / 2, (S[1] + T[1]) / 2)
    d = (T[0] - S[0], T[1] - S[1])
    k = ((c0[0] - m[0]) * d[0] + (c0[1] - m[1]) * d[1]) / (d[0] ** 2 + d[1] ** 2)
    cs = (c0[0] - k * d[0], c0[1] - k * d[1])
    dec = max(decimals, CC_DECIMALS)
    h = 10.0**-dec
    best = (e0, c0, a0)
    for i in range(-CC_ARAMA, CC_ARAMA + 1):
        for j in range(-CC_ARAMA, CC_ARAMA + 1):
            c = (snap(cs[0] + i * h, dec), snap(cs[1] + j * h, dec))
            e, a = hata(c)
            if e < best[0]:
                best = (e, c, a)
    return best[1], best[2]


class _HeidenhainFormatter:
    def __init__(self, presets: dict[str, int], d: Dialect, program_name: str) -> None:
        self.presets = presets
        self.d = d
        self.ad = program_name
        self.lines: list[list[str]] = []
        self.pos: list[float] | None = None  # planın (yazılan) konumu
        self.gercek: list[float] | None = None  # tezgâhın konumu: CP'den sonra pos'tan biraz farklı
        self.preset: int | None = None  # yorumlardan sonra yazılacak ön ayar
        self.tool: int | None = None  # TOOL CALL bekleyen takım (devir Spindle'dan)
        self.m3 = False  # ilk hareket bloğuna M3
        self.m8: str | None = None  # ilk hareket bloğuna (M3'ten sonra) soğutma kodu
        self.son_hareket: int | None = None  # M5 / M30 eklenecek son hareket satırı
        self.rpm: int | None = None  # son devir (G84 hatvesi F / S)
        self.f_yaz: float | None = None  # çevrimden sonra modal sanılan F: ilk kesmede yeniden yazılır
        self.z_ret: float | None = None  # açık çevrimin dönüş düzlemi

    def c(self, v: float) -> str:
        return sayi(v, self.d.decimals)

    def emit(self, words: list[str]) -> None:
        self.lines.append(words)

    def hareket(self, words: list[str]) -> None:
        if self.m3:
            words.append("M3")
            self.m3 = False
        if self.m8 is not None:
            words.append(self.m8)
            self.m8 = None
        self.emit(words)
        self.son_hareket = len(self.lines) - 1

    def m_ekle(self, m: str) -> None:
        if self.son_hareket is None:
            raise CamError(f"Heidenhain: {m} eklenecek hareket bloğu yok")
        if "M99" in self.lines[self.son_hareket]:
            # M99 bloğu çevrimi çağırır: M5 / M9 / M30 çevrimden sonra, dönüş düzleminde ayrı blokta
            self.hareket(["L", f"Z{self.c(self.pos[2])}", "R0", "FMAX"])
        self.lines[self.son_hareket].append(m)

    def axes(self, b) -> list[str]:
        out = []
        for a in "xyz":
            v = getattr(b, a)
            if v is not None:
                out.append(f"{a.upper()}{self.c(v)}")
        return out

    def kesin(self) -> bool:
        """Tezgâhın konumu yazılan konumla aynı mı (CP sonrası değildir)."""
        return self.gercek is not None and all(
            abs(g - p) <= 1e-9 for g, p in zip(self.gercek, self.pos, strict=True)
        )

    def dogru(self, b, words: list[str]) -> None:
        """L bloğu; CP sonrası (konum kesin değil) üç eksen de yazılır, konum yeniden kesinleşir."""
        p = self.yeni_konum(b)
        if self.pos is not None and not self.kesin():
            ax = [f"{a}{self.c(v)}" for a, v in zip("XYZ", p, strict=True)]
        else:
            ax = self.axes(b)
        self.hareket(["L", *ax, "R0", *words])
        self.pos = p
        self.gercek = list(p)

    def yeni_konum(self, b) -> list[float]:
        if self.pos is None and any(getattr(b, a) is None for a in "xyz"):
            raise CamError("Heidenhain: konum bilinmiyken eksik eksenli hareket (M91 sonrası)")
        return [self.pos[i] if getattr(b, a) is None else getattr(b, a) for i, a in enumerate("xyz")]

    def feed(self, F: float | None) -> list[str]:
        if F is None:
            F = self.f_yaz  # plan çevrimin F'sini modal sayar; Klartext saymaz
        self.f_yaz = None
        return [] if F is None else [f"F{fmt(F, self.d.feed_decimals).rstrip('.')}"]

    def cevrim(self, b: Cycle) -> None:
        """SPEC AT5: ilk delikte `CYCL DEF`, her delikte `L X Y R0 FMAX M99`."""
        if b.first:
            self.cevrim_tanimi(b)
        if self.pos is None:
            raise CamError("Heidenhain: çevrim konumu bilinmiyor")
        self.dogru(Rapid(b.x, b.y, None), ["FMAX", "M99"])
        self.pos[2] = self.gercek[2] = self.z_ret

    def cevrim_tanimi(self, b: Cycle) -> None:
        if self.pos is None or b.z is None or b.r is None or b.F is None:
            raise CamError("Heidenhain: çevrim başında konum, Z, R veya F yok")
        no = {"G81": 200, "G82": 200, "G83": 203, "G84": 207}.get(b.kind)
        if no is None:
            raise CamError(f"Heidenhain: {b.kind} çevrimi yazılamaz")
        if b.retract not in ("G98", "G99"):
            raise CamError(f"Heidenhain: dönüş {b.retract!r} bilinmiyor")
        z0 = self.pos[2]
        q204 = z0 - b.r if b.retract == "G98" else 0.0
        q = {200: 0.0, 201: b.z - b.r, 203: b.r, 204: q204, 206: b.F, 210: 0.0, 211: b.p or 0.0, 395: 0.0}
        q[202] = -q[201] if no == 200 else b.q
        if no == 203:
            if b.q is None:
                raise CamError("Heidenhain: G83 dalma derinliği (Q) yok")
            q.update({211: 0.0, 212: 0.0, 213: 0.0, 205: 0.0, 208: FMAX_F, 256: 0.2})
        if no == 207:
            if b.pitch is not None:
                q[239] = b.pitch  # takımın hatvesi (AT4 Cycle.pitch)
            elif not self.rpm:
                raise CamError("Heidenhain: kılavuz çevriminde devir bilinmiyor")
            else:
                q[239] = round(b.F / self.rpm, 9)  # F = S · P tam yazılır (SPEC 04b tap_feed)
        self.z_ret = b.r + max(q[200], q[204])
        self.f_yaz = b.F
        satir = [f"CYCL DEF {no} {CEVRIM_ADI[no]}"]
        for n in Q_SIRA[no]:
            dec = self.d.feed_decimals if n in (206, 208) else self.d.decimals
            dec = HATVE_DECIMALS if n == 239 else dec
            satir.append(f"  Q{n}={sayi(q[n], dec)} ;{Q_YORUM[n]}")
        self.emit([" ~\n".join(satir)])

    def block(self, b: Block) -> None:
        if isinstance(b, Start):
            if b.wcs not in self.presets:
                raise CamError(
                    f"Heidenhain: iş sıfırı {b.wcs} için ön ayar (presets) yok; varsayılan eşleme yapılmaz"
                )
            self.preset = self.presets[b.wcs]
            self.emit([f"BEGIN PGM {self.ad} MM"])
            return
        if isinstance(b, Comment):
            self.emit([f"; {b.text}"])
            return
        if self.preset is not None:
            # '~': blok sonraki satırda sürer; devam satırı blok numarası almaz
            self.emit([f"CYCL DEF 247 DATUM SETTING ~\n  Q339=+{self.preset}"])
            self.preset = None
        if isinstance(b, ToolChange):
            self.tool = b.tool
        elif isinstance(b, Spindle):
            if b.rpm is None:
                self.m_ekle("M5")  # geri çekme bloğu
            elif self.tool is not None:
                self.rpm = b.rpm
                self.emit([f"TOOL CALL {self.tool} Z S{b.rpm}"])
                self.tool = None
                self.m3 = True
            else:
                self.rpm = b.rpm
                self.emit([f"TOOL CALL Z S{b.rpm}"])  # aynı takım, yeni devir (iş mili dönüyor)
        elif isinstance(b, Coolant):
            if b.kod is None:
                self.m_ekle("M9")  # M5 / M30'dan önce, aynı blokta
            else:
                self.m8 = b.kod  # M3 ile aynı blokta, ondan sonra
        elif self.tool is not None:
            raise CamError("Heidenhain: takım değişiminden sonra devir yok")
        elif isinstance(b, MachineZ):
            self.emit(["L", f"Z{self.c(b.z)}", "R0", "FMAX", "M91"])
            self.pos = self.gercek = None
        elif isinstance(b, Rapid):
            self.dogru(b, ["FMAX"])
        elif isinstance(b, Linear):
            self.dogru(b, self.feed(b.F))
        elif isinstance(b, Arc):
            self.yay(b)
        elif isinstance(b, Cycle) and self.d.canned_cycles:
            self.cevrim(b)
        elif isinstance(b, CycleEnd) and self.d.canned_cycles:
            self.z_ret = None  # Klartext'te kapanış satırı yok: çevrim yalnız M99 ile çağrılır
        elif isinstance(b, End):
            self.m_ekle("M30")
            self.emit([f"END PGM {self.ad} MM"])
        else:
            raise CamError(f"Heidenhain: {type(b).__name__} bloğu yazılamaz (SPEC 31: kanonik açılım)")

    def yay(self, b: Arc) -> None:
        """Düz yay `CC` + `C`; helis ve CP sonrası tam daire `CC` + `CP` (okuyucuyla aynı hesap)."""
        P, G = self.pos, self.gercek
        if P is None:
            raise CamError("Heidenhain: yay başlangıcı bilinmiyor")
        dec = self.d.decimals
        E = self.yeni_konum(b)
        c = (snap(P[0] + b.i, dec), snap(P[1] + b.j, dec))
        dr = "DR+" if b.ccw else "DR-"
        tam = E[0] == P[0] and E[1] == P[1]
        if E[2] == P[2] and not (tam and G[:2] != P[:2]):
            self.emit(["CC", f"X{self.c(c[0])}", f"Y{self.c(c[1])}"])
            self.hareket(["C", f"X{self.c(E[0])}", f"Y{self.c(E[1])}", dr, "R0", *self.feed(b.F)])
            self.gercek = [E[0], E[1], G[2]]
        else:
            if tam:
                ipa = 360.0 if b.ccw else -360.0  # tam tur: bitiş tezgâhın başlangıcına tam eşit
            else:
                c, ipa = helis(G, b.end or E, c, b.ccw, dec)
            iz = snap(E[2] - P[2], dec)
            ipa_s = sayi(ipa, IPA_DECIMALS)
            ipa = float(ipa_s)  # okuyucunun gördüğü açı
            cd = max(dec, CC_DECIMALS)
            self.emit(["CC", f"X{sayi(c[0], cd)}", f"Y{sayi(c[1], cd)}"])
            self.hareket(["CP", f"IPA{ipa_s}", f"IZ{self.c(iz)}", dr, "R0", *self.feed(b.F)])
            xy = (G[0], G[1]) if tam else dondur(G, c, ipa)
            self.gercek = [xy[0], xy[1], G[2] + iz]
        self.pos = E


def format_heidenhain(
    blocks: list[Block], presets: dict[str, int], dialect: Dialect = HEIDENHAIN, program_name: str = "1"
) -> str:
    """Blok listesi → Klartext program metni ('\\n' ile biten). `presets`: G54..G59 → ön ayar numarası."""
    f = _HeidenhainFormatter(presets, dialect, program_name)
    for b in blocks:
        f.block(b)
    return "".join(f"{n} {' '.join(w)}\n" for n, w in enumerate(f.lines))
