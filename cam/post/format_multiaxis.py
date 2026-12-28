"""
5 eksen bloklarının dile göre satırları (SPEC 51). SPEC 30 / 31 biçimleyicilerini genişletir; 3 eksen
çıktıları (`format_iso`, `format_sinumerik`, `format_heidenhain`) değişmez.

Kaynaklar ve kesinlik:
- Sinumerik `CYCLE800(_FR, _TC, _ST, _MODE, _X0, _Y0, _Z0, _A, _B, _C, _X1, _Y1, _Z1, _DIR, _FR_I, _DMODE)`
  (SINUMERIK Operate). `_MODE = 27`: eksen eksen, sıra Z, Y, X. `_A`, `_B`, `_C` sırayla 1., 2., 3. dönüştür.
  Dönmüş eksenler etrafında Z-Y-X sırası, sabit eksenler etrafında X-Y-Z sırasıyla aynı dönmedir:
  R = Rz(c)·Ry(b)·Rx(a). Bu yüzden `xyz_angles`'ın (a, b, c)'si çağrıya (c, b, a) sırasıyla yazılır.
  Geri çekme burada yapılmaz (`_FR = 0`): takım önceden `SUPA` ile çekilmiştir.
- Heidenhain `PLANE SPATIAL SPA SPB SPC`: sabit X, Y, Z sırası; sıfır `TRANS DATUM AXIS` ile taşınır.
- Fanuc `G68.2 X Y Z I J K` (ZXZ) + `G53.1`; `G43.4` / `G43.5` ilk G0 satırında `H` ile.
Tezgâhtaki döngü sürümü, parametre ve döner eksen yönleri doğrulanmış değildir (profilde `verified`).
"""

from __future__ import annotations

from cam.gcode.dialect import Dialect
from cam.gcode.modal import fmt, snap
from cam.model import CamError, MachineProfile
from cam.post.blocks import (
    Block,
    Comment,
    Doner,
    End,
    FeedMode,
    LengthOn,
    Linear,
    Rapid,
    Retract,
    Rotary,
    Spindle,
    Start,
    Swivel,
    SwivelReset,
    TcpOff,
    TcpOn,
)
from cam.post.format_heidenhain import _HeidenhainFormatter
from cam.post.format_heidenhain import sayi as isaretli
from cam.post.format_iso import XYZ, _Formatter
from cam.post.format_sinumerik import _SinumerikFormatter, sayi

G93_ONDALIK = 3  # ters zaman F'si [1/dk]
VEKTOR_ONDALIK = 6  # takım yönü bileşenleri
CYCLE800_MODE = 27  # eksen eksen, sıra Z → Y → X


def mod360(v: float, decimals: int) -> float:
    """Açının [0°, 360°) karşılığı, yazılacak ondalıkta (yuvarlama 360 verirse 0)."""
    w = snap(v % 360.0, decimals)
    return 0.0 if w >= 360.0 else w


class _Iso5(_Formatter):
    """Fanuc. Sinumerik alt sınıfı yalnız sözcükleri değiştirir."""

    ters = False  # G93 etkin
    acilis: TcpOn | None = None  # ilk G0'a yazılacak G43.4 / G43.5
    boy = False  # G43 / G43.4 / G43.5 etkin (başlık satırında G49 var)

    def feed(self, F: float | None) -> list[str]:
        if F is not None and self.ters:
            return [f"F{fmt(F, G93_ONDALIK)}"]
        return super().feed(F)

    def doner(self, r: Doner) -> str:
        return f"{r.ad}{self.c(r.aci)}"

    def vektor(self, v) -> list[str]:
        return [f"{h}{fmt(x, VEKTOR_ONDALIK)}" for h, x in zip("IJK", v, strict=True)]

    def axes(self, b, names=XYZ) -> list[str]:
        out = super().axes(b, names)
        if isinstance(b, (Rapid, Linear)):
            out += [self.doner(r) for r in b.rot]
            if b.vec is not None:
                out += self.vektor(b.vec)
        return out

    def block(self, b: Block) -> None:
        if isinstance(b, Retract):
            self.cek(b.z)
        elif isinstance(b, Rotary):
            self.emit(["G0", *(self.doner(r) for r in b.rot)])
        elif isinstance(b, LengthOn):
            self.boy_ac()
        elif isinstance(b, Swivel):
            self.duzlem(b)
        elif isinstance(b, SwivelReset):
            self.duzlem_kapat()
        elif isinstance(b, TcpOn):
            self.tcp_ac(b)
        elif isinstance(b, TcpOff):
            self.tcp_kapat()
        elif isinstance(b, FeedMode):
            self.ters = b.inverse
            self.emit(["G93" if b.inverse else "G94"])
        elif isinstance(b, Rapid) and self.acilis is not None:
            a, self.acilis = self.acilis, None
            self.emit(["G0", a.kind.upper(), *self.axes(b), f"H{a.tool}"])
            self.motion = "G0"
            self.boy = True
            return
        else:
            self.boy = self.boy or (isinstance(b, Rapid) and b.g43_h is not None)
            super().block(b)
            return
        self.motion = None

    def cek(self, z: float | None) -> None:
        self.boy_kapat()  # G53, G43.4 / G43 etkinken yazılmaz
        if z is None:
            self.dur()
        else:
            self.emit(["G53", "G0", f"Z{self.c(z)}"])

    def dur(self) -> None:
        super().block(Comment("Z KURSU BILINMIYOR - TAKIMI ELLE UZAKLASTIRIN - DONER EKSENLER DONECEK"))
        self.emit(["M0"])

    def boy_ac(self) -> None:
        pass  # G43 H ilk G0 satırında

    def duzlem(self, b: Swivel) -> None:
        xyz = [f"{a}{self.c(v)}" for a, v in zip("XYZ", b.origin, strict=True)]
        ijk = [f"{a}{self.c(v)}" for a, v in zip("IJK", b.angles, strict=True)]
        self.emit(["G68.2", *xyz, *ijk])
        self.emit(["G53.1"])

    def duzlem_kapat(self) -> None:
        self.boy_kapat()  # boy telafisi G68.2 içinde açıldı, önce o kapanır
        self.emit(["G69"])

    def tcp_ac(self, b: TcpOn) -> None:
        self.acilis = b

    def tcp_kapat(self) -> None:
        self.boy_kapat()

    def boy_kapat(self) -> None:
        if self.boy:
            self.emit(["G49"])
        self.boy = False


class _Sinumerik5(_Iso5, _SinumerikFormatter):
    def block(self, b: Block) -> None:
        if self.baslik is not None and not isinstance(b, (Start, Comment)):
            self.start(self.baslik)
            self.baslik = None
        super().block(b)

    def feed(self, F: float | None) -> list[str]:
        if F is not None and self.ters:
            return [f"F{sayi(F, G93_ONDALIK)}"]
        return _SinumerikFormatter.feed(self, F)

    def doner(self, r: Doner) -> str:
        """Sınırsız eksen en kısa yoldan (`DC`): sıçrama denetimi ardışık değişimi ≤ 180°'de tutar."""
        if r.sonsuz:
            return f"{r.ad}=DC({self.c(mod360(r.aci, self.d.decimals))})"
        return f"{r.ad}{self.c(r.aci)}"

    def vektor(self, v) -> list[str]:
        return [f"{h}3={sayi(x, VEKTOR_ONDALIK)}" for h, x in zip("ABC", v, strict=True)]

    def cek(self, z: float | None) -> None:
        if z is None:
            self.dur()
            self.emit(["D0"])
        else:
            self.emit(["G0", "SUPA", f"Z{self.c(z)}", "D0"])

    def boy_ac(self) -> None:
        self.emit(["D1"])

    def duzlem(self, b: Swivel) -> None:
        a = [self.c(v) for v in b.angles]
        self.emit([f"; CYCLE800 SIRA Z={a[2]} Y={a[1]} X={a[0]}"])
        args = [
            "0", f'"{b.data}"', "0", str(CYCLE800_MODE), *(self.c(v) for v in b.origin),
            *reversed(a), "0", "0", "0", str(b.yon), "", "1",
        ]  # fmt: skip
        self.emit([f"CYCLE800({','.join(args)})"])

    def duzlem_kapat(self) -> None:
        self.emit(["CYCLE800()"])

    def tcp_ac(self, b: TcpOn) -> None:
        self.emit(["D1"])
        self.emit(["TRAORI"])
        if b.vector:
            self.emit(["ORIWKS"])

    def tcp_kapat(self) -> None:
        self.emit(["TRAFOOF"])


class _Heidenhain5(_HeidenhainFormatter):
    vektorlu = False  # LN blokları

    def hareket(self, words: list[str]) -> None:
        if self.vektorlu and words[0] == "L":
            words[0] = "LN"
        super().hareket(words)

    def doner(self, r: Doner) -> str:
        return f"{r.ad}{self.c(r.aci)}"

    def axes(self, b) -> list[str]:
        out = super().axes(b) + [self.doner(r) for r in b.rot]
        if b.vec is not None:
            out += [f"T{h}{isaretli(x, VEKTOR_ONDALIK)}" for h, x in zip("XYZ", b.vec, strict=True)]
        return out

    def block(self, b: Block) -> None:
        if self.preset is not None and not isinstance(b, (Start, Comment)):
            # '~': blok sonraki satırda sürer; devam satırı blok numarası almaz (SPEC 31 biçimi)
            self.emit([f"CYCL DEF 247 DATUM SETTING ~\n  Q339=+{self.preset}"])
            self.preset = None
        if isinstance(b, Spindle) and b.rpm is None:
            self.emit(["M5"])  # son hareket satırına değil: arada kip satırları var
        elif isinstance(b, End):
            self.emit(["M30"])
            self.emit([f"END PGM {self.ad} MM"])
        elif isinstance(b, Retract):
            self.emit(["L", "M140", "MB", "MAX"])  # takım ekseni boyunca kurs sonuna
            self.pos = self.gercek = None
        elif isinstance(b, Rotary):
            self.emit(["M126"])  # sınırsız eksen en kısa yoldan
            self.hareket(["L", *(self.doner(r) for r in b.rot), "R0", "FMAX"])
        elif isinstance(b, LengthOn):
            pass  # TOOL CALL boyu hep etkin
        elif isinstance(b, Swivel):
            xyz = [f"{a}{self.c(v)}" for a, v in zip("XYZ", b.origin, strict=True)]
            sp = [f"SP{a}{self.c(v)}" for a, v in zip("ABC", b.angles, strict=True)]
            self.emit(["TRANS DATUM AXIS", *xyz])
            seq = "SEQ+" if b.yon > 0 else "SEQ-"
            self.emit(["PLANE SPATIAL", *sp, "TURN MB MAX FMAX", seq])
            self.pos = self.gercek = None
        elif isinstance(b, SwivelReset):
            self.emit(["PLANE RESET STAY"])
            self.emit(["TRANS DATUM RESET"])
            self.pos = self.gercek = None
        elif isinstance(b, TcpOn):
            self.emit(["M128"] if b.kind == "m128" else ["FUNCTION TCPM F TCP AXIS POS PATHCTRL AXIS"])
            self.vektorlu = b.vector
            self.pos = self.gercek = None
        elif isinstance(b, TcpOff):
            self.emit(["M129"] if b.kind == "m128" else ["FUNCTION RESET TCPM"])
            self.vektorlu = False
            self.pos = self.gercek = None
        elif isinstance(b, FeedMode):
            raise CamError("Heidenhain: G93 (ters zaman ilerlemesi) yok")
        else:
            super().block(b)


def bicimle(blocks: list[Block], machine: MachineProfile, d: Dialect, program_name: str) -> str:
    """Blok listesi → program metni ('\\n' ile biten), profilin dilinde."""
    if machine.controller == "heidenhain":
        h = _Heidenhain5(machine.presets or {}, d, program_name)
        for b in blocks:
            h.block(b)
        return "".join(f"{n} {' '.join(w)}\n" for n, w in enumerate(h.lines))
    f = (_Sinumerik5 if machine.controller == "sinumerik" else _Iso5)(d)
    for b in blocks:
        f.block(b)
    return "\n".join(f.lines) + "\n"
