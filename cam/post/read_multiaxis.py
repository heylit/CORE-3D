"""
5 eksen program okuyucusu (SPEC 51): program metni → Toolpath listesi (WCS'de uç konumu + `Move.axis`).

- Döndürülmüş düzlem → `frame` açılardan geri kurulur (`from_xyz` / `from_zxz`), yerel bloklar aynen.
- TCP açık açı biçimi → `forward`'ın döner kısmı; vektör biçimi → doğrudan.
- TCP kapalı → `forward(kin, q, L, wcs)`; `L` takım kütüphanesinden, yoksa CamError.
Desteklenmeyen sözcükler (`TRAORI(2)`, `ORIAXES` / `ORIVECT` dışı yönelim modları, `CYCLE832`,
Heidenhain `FN`, Fanuc `G43.4` ile vektör karışımı) → CamError, satır numarasıyla.

SPEC 30 / 31 okuyucuları (modal durum, yay denetimi, yol bölme) `_Bes` ile genişletilir. Her hareketle
birlikte o anki kip, açılar, vektör ve G93 F'si saklanır; WCS'ye çevirme programın sonunda yapılır.

TCP kapalı kipte eklem değeri = program koordinatı + iş sıfırı kaydı (+ boy telafisi etkinse L). Kayıt,
`post5`'in yazdığı `IS SIFIRI G5x X Y Z` yorumundan okunur: konum ona bağlıdır, yoksa program okunmaz.
Bütün açılar sıfır ve boy telafisi etkinse program koordinatı uç konumudur (3 eksen yolu).
Açıları sabit, kafası dönmemiş yol `frame` ile döner (yerel koordinat = program koordinatı; yaylar yay kalır).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

import numpy as np

from cam.gcode.dialect import FANUC
from cam.gcode.reader import _Reader
from cam.model import (
    ARCS,
    CamError,
    Frame,
    LatheTool,
    MachineProfile,
    Move,
    MoveType,
    ToolLibrary,
    Toolpath,
    Wcs,
)
from cam.multiaxis.indexed import from_xyz, from_zxz
from cam.multiaxis.kinematics import forward
from cam.post.format_multiaxis import CYCLE800_MODE
from cam.post.read_heidenhain import _HeidenhainReader, yurut
from cam.post.read_sinumerik import _parse as sinumerik_satiri
from cam.post.read_sinumerik import _SinumerikReader

__all__ = ["read_program5"]

_S = r"[+-]?(?:\d+\.?\d*|\.\d+)"
_KAYIT = re.compile(rf"IS SIFIRI (G5\d) X({_S}) Y({_S}) Z({_S})")
_DONER = re.compile(rf"([ABC])=?({_S})")
_DC = re.compile(rf"([ABC])=DC\(({_S})\)")
_VEK_S = re.compile(rf"([ABC])3=({_S})")
_VEK_H = re.compile(rf"T([XYZ])({_S})")
_KELIME = re.compile(rf"([A-Z])({_S})")
_CYCLE800 = re.compile(r"CYCLE800\((.*)\)")
_SUPA = re.compile(rf"G0 SUPA Z{_S} D0")
_TRANS = re.compile(rf"TRANS DATUM AXIS X({_S}) Y({_S}) Z({_S})")
_PLANE = re.compile(rf"PLANE SPATIAL SPA({_S}) SPB({_S}) SPC({_S}) TURN MB MAX FMAX(?: SEQ[+-])?")
_TCPM = "FUNCTION TCPM F TCP AXIS POS PATHCTRL AXIS"
BIRIM_TOL = 1e-3  # yazılan yön vektörünün boyu 1'den en çok bu kadar sapabilir
SIFIR_ACI = 1e-9


@dataclass
class _Ek:
    """Bir hareketin (veya yol başının) o anki 5 eksen durumu."""

    tcp: str | None  # None | 'aci' | 'vektor'
    frame: Frame | None
    aci: tuple[float, ...]
    vec: tuple[float, float, float] | None
    boy: bool  # takım boyu telafisi etkin
    ters: float | None = None  # G93 F'si [1/dk]


@dataclass
class _YolEk:
    bas: _Ek
    hareket: list[_Ek] = field(default_factory=list)


class _Bes(_Reader):
    """Ortak kısım: kip durumu, hareketlerin eşlenmesi ve sonda WCS'ye çevirme."""

    def kur(self, machine: MachineProfile, metin: str) -> None:
        self.kin = machine.kinematics
        self.adlar = [e.name for e in self.kin.rotary]
        self.aci = [0.0] * len(self.adlar)
        self.vec: tuple[float, float, float] | None = None
        self.tcp: str | None = None
        self.frame: Frame | None = None
        self.boy = False
        self.ters = False
        self.ters_f: float | None = None
        self.ekler: list[_YolEk] = []
        m = _KAYIT.search(metin.upper())
        self.kayit = None if m is None else np.array([float(m.group(i)) for i in (2, 3, 4)])

    # --- durum ------------------------------------------------------------------------
    def kip_degisti(self) -> None:
        """Koordinatların anlamı değişti: konum bilinmez, sonraki G0 yeni yol başlatır."""
        self.state.pos = None
        self.state.motion = None
        if self.path is not None:
            self.pending = True

    def cekildi(self) -> None:
        """Makine koordinatında geri çekme (yola yansımaz)."""
        if self.tcp is not None:
            raise CamError("TCP etkinken makine koordinatında hareket olamaz")
        self.kip_degisti()

    def doner_yaz(self, acilar: dict[str, float], en_kisa: set[str] = frozenset()) -> None:
        """Döner eksen sözcükleri; `en_kisa` (DC) olanlar önceki açıya en yakın eşdeğerine açılır."""
        for ad, v in acilar.items():
            if ad not in self.adlar:
                raise CamError(f"döner eksen {ad} profilin kinematiğinde yok ({', '.join(self.adlar)})")
            i = self.adlar.index(ad)
            if ad in en_kisa:
                v += 360.0 * round((self.aci[i] - v) / 360.0)
            self.aci[i] = v
        if acilar and self.frame is not None:
            raise CamError("döndürülmüş düzlemde döner eksen sözcüğü desteklenmiyor")

    def vektor_yaz(self, v: dict[str, float], adlar: str) -> None:
        if set(v) != set(adlar):
            raise CamError(f"takım yönünün üç bileşeni de yazılmalı ({', '.join(sorted(v))} geldi)")
        a = np.array([v[k] for k in adlar])
        n = float(np.linalg.norm(a))
        if abs(n - 1.0) > BIRIM_TOL:
            raise CamError(f"takım yönü birim vektör değil (boy {n:.6f})")
        self.vec = tuple(float(x) for x in a / n)

    def _ek(self) -> _Ek:
        return _Ek(self.tcp, self.frame, tuple(self.aci), self.vec, self.boy, self.ters_f)

    # --- hareketler -------------------------------------------------------------------
    def add(self, t: MoveType, end, center=None) -> None:
        if self.tcp == "vektor" and self.vec is None:
            raise CamError("vektör biçiminde takım yönü yazılmadan hareket")
        if (self.tcp is not None or self.frame is not None) and not self.boy:
            raise CamError("TCP / döndürülmüş düzlemde takım boyu telafisi kapalı (D1 / G43 H yok)")
        if self.ters and t is not MoveType.RAPID and self.ters_f is None:
            raise CamError("G93 kipinde her kesme satırında F yazılmalı")
        yol = self.path
        super().add(t, end, center)
        if self.path is None:
            return
        if self.path is not yol:
            self.ekler.append(_YolEk(self._ek()))
        else:
            self.ekler[-1].hareket.append(self._ek())

    def yalniz_doner(self) -> None:
        """Doğrusal eksensiz döner eksen satırı: TCP kapalı G0'da konumlama, aksi halde yerinde dönme."""
        mo = self.state.motion
        if mo == "G0" and self.tcp is None:
            self.kip_degisti()
            self.state.motion = "G0"
        elif mo not in ("G0", "G1"):
            raise CamError("döner eksen sözcüğü yalnız G0 / G1 ile yazılabilir")
        elif self.state.pos is None:
            raise CamError("konum bilinmeden döner eksen hareketi")
        else:
            self.add(MoveType.RAPID if mo == "G0" else MoveType.LINEAR, self.state.pos)

    # --- WCS'ye çevirme ---------------------------------------------------------------
    def finish(self) -> list[Toolpath]:
        for tp, ek in zip(self.paths, self.ekler, strict=True):
            self._cevir(tp, ek)
        return super().finish()

    def _cevir(self, tp: Toolpath, ek: _YolEk) -> None:
        b = ek.bas
        if b.frame is not None:
            tp.frame = b.frame
        elif b.tcp is not None:
            for m, h in zip(tp.moves, ek.hareket, strict=True):
                if m.type in ARCS:
                    raise CamError(f"T{tp.tool.id}: TCP açıkken yay desteklenmiyor")
                a = h.vec if h.tcp == "vektor" else self._yon(h.aci)
                m.axis = tuple(float(v) for v in a)
        elif not b.boy or any(abs(v) > SIFIR_ACI for h in (b, *ek.hareket) for v in h.aci):
            self._makine(tp, ek)

    def _yon(self, aci) -> np.ndarray:
        a = forward(self.kin, [0.0, 0.0, 0.0, *aci], 0.0, Wcs())[1]
        return a / np.linalg.norm(a)

    def _makine(self, tp: Toolpath, ek: _YolEk) -> None:
        """TCP kapalı yol: eklem değerleri → uç ve eksen."""
        if self.kayit is None:
            raise CamError(
                f"T{tp.tool.id}: TCP kapalı (makine koordinatlı) yol için programda "
                "'IS SIFIRI G54 X.. Y.. Z..' yorumu yok; uç konumu hesaplanamaz"
            )
        L = tp.tool.gauge_length
        if L is None:
            raise CamError(f"takım '{tp.tool.name}' ölçü boyu bilinmiyor; TCP kapalı yol okunamaz")
        wcs = Wcs(origin=tuple(self.kayit + np.array(self.kin.gauge)))

        def ileri(p, e: _Ek) -> tuple[np.ndarray, np.ndarray]:
            q = np.array(p) + self.kayit + (0.0, 0.0, L if e.boy else 0.0)
            tip, a = forward(self.kin, [*q, *e.aci], L, wcs)
            return tip, a / np.linalg.norm(a)

        sabit = all(h.aci == ek.bas.aci for h in ek.hareket)
        kafa = any(
            e.carrier == "kafa" and abs(v) > SIFIR_ACI
            for e, v in zip(self.kin.rotary, ek.bas.aci, strict=True)
        )
        if sabit and not kafa:
            o = ileri((0.0, 0.0, 0.0), ek.bas)[0]
            R = np.column_stack([ileri(e, ek.bas)[0] - o for e in np.eye(3)])
            U, _, Vt = np.linalg.svd(R)  # yuvarlama hatası (~1e-13) temizlenir
            tp.frame = Frame(tuple(o), tuple(tuple(r) for r in U @ Vt))
            p0 = np.array(tp.start)
            for m, h in zip(tp.moves, ek.hareket, strict=True):
                self._ters_ilerleme(m, h, float(np.linalg.norm(np.array(m.end) - p0)), 0.0)
                p0 = np.array(m.end)
            return
        p0, _ = ileri(tp.start, ek.bas)
        tp.start = tuple(float(v) for v in p0)
        onceki = ek.bas
        for m, h in zip(tp.moves, ek.hareket, strict=True):
            if m.type in ARCS:
                raise CamError(f"T{tp.tool.id}: dönen eksenlerle makine koordinatında yay okunamaz")
            p, a = ileri(m.end, h)
            donme = max(abs(u - v) for u, v in zip(h.aci, onceki.aci, strict=True))
            self._ters_ilerleme(m, h, float(np.linalg.norm(p - p0)), donme)
            m.end = tuple(float(v) for v in p)
            m.axis = tuple(float(v) for v in a)
            p0, onceki = p, h

    @staticmethod
    def _ters_ilerleme(m: Move, h: _Ek, boy: float, donme: float) -> None:
        """G93: ilerleme [mm/dk] = F_inv · uç yolu; uç durup eksen dönüyorsa F_inv · Δθ (derece/dk)."""
        if h.ters is not None and m.type is not MoveType.RAPID:
            v = boy if boy >= 1e-6 else donme
            if v <= 0:
                raise CamError("G93: uzunluğu ve dönmesi sıfır kesme hareketi")
            m.feed = h.ters * v


# ---------------------------------------------------------------- Fanuc

_G_ONDALIK = {68.2, 53.1, 43.4, 43.5}


class _Fanuc5(_Bes):
    def satir(self, raw: str) -> None:
        s = re.sub(r"\([^()]*\)", "", raw).split(";", 1)[0]
        if "(" in s or ")" in s:
            raise CamError("kapanmamış yorum parantezi")
        s = "".join(s.split()).upper()
        if s in ("", "%"):
            return
        gs: list[float] = []
        ms: list[int] = []
        w: dict[str, float] = {}
        i = 0
        while i < len(s):
            m = _KELIME.match(s, i)
            if m is None:
                raise CamError(f"çözülemeyen ifade '{s[i:]}'")
            i = m.end()
            h, v = m.group(1), float(m.group(2))
            if h not in "GMXYZIJKABCFSTNOH":
                raise CamError(f"bilinmeyen kelime '{m.group(0)}'")
            if h == "G":
                if not v.is_integer() and v not in _G_ONDALIK:
                    raise CamError(f"bilinmeyen G kodu G{v:g}")
                gs.append(v)
            elif h == "M":
                if not v.is_integer():
                    raise CamError(f"bilinmeyen M kodu M{v:g}")
                ms.append(int(v))
            elif h in w:
                raise CamError(f"'{h}' kelimesi satırda iki kez var")
            else:
                w[h] = v
        w.pop("N", None)
        self.yurut(gs, ms, w)

    def yurut(self, gs: list[float], ms: list[int], w: dict[str, float]) -> None:
        if 68.2 in gs:
            if gs != [68.2] or ms or set(w) != set("XYZIJK"):
                raise CamError("G68.2 yalnız 'G68.2 X Y Z I J K' biçiminde destekleniyor")
            if self.tcp is not None or self.frame is not None or self.boy:
                raise CamError("G68.2: önce TCP, takım boyu telafisi ve önceki düzlem kapatılmalı (G49, G69)")
            self.frame = from_zxz((w["X"], w["Y"], w["Z"]), w["I"], w["J"], w["K"])
            self.g53_1 = False
            self.kip_degisti()
            return
        if 53.1 in gs:
            if gs != [53.1] or ms or w or self.frame is None:
                raise CamError("G53.1 tek başına ve G68.2'den sonra yazılmalı")
            self.g53_1 = True
            return
        if 53.0 in gs:
            self.cekildi()
            self.machine_z([int(g) for g in gs], ms, w)
            if self.path is not None:
                self.pending = True
            return
        if 69.0 in gs:
            if gs != [69.0] or ms or w:
                raise CamError("G69 tek başına yazılmalı")
            self.frame = None
            self.kip_degisti()
            return
        if 49.0 in gs:
            if self.tcp is not None or self.boy:
                self.kip_degisti()
            self.tcp = self.vec = None
            self.boy = False
        for g, tcp in ((43.4, "aci"), (43.5, "vektor")):
            if g in gs:
                if self.frame is not None:
                    raise CamError(f"G{g:g}: döndürülmüş düzlem etkinken TCP açılamaz")
                H = w.pop("H", None)
                if H is None or H != self.state.tool:
                    raise CamError(f"G{g:g}: H etkin takımla (T{self.state.tool}) aynı olmalı")
                gs = [x for x in gs if x != g]
                self.kip_degisti()
                self.tcp, self.vec, self.boy = tcp, None, True
        if 43.0 in gs:
            self.boy = True
        if 93.0 in gs:
            self.ters = True
            gs = [x for x in gs if x != 93.0]
        elif 94.0 in gs:
            self.ters = False
        self.yonelim(w)
        if self.frame is not None and not self.g53_1 and any(k in w for k in "XYZ"):
            raise CamError("G68.2'den sonra G53.1 (döner eksenleri konumla) yazılmadan hareket")
        self.ters_f = w.get("F") if self.ters else None
        doner = getattr(self, "_doner_var", False)
        self.line([int(g) for g in gs], ms, w)
        if doner and not any(k in w for k in "XYZ"):
            self.yalniz_doner()

    def yonelim(self, w: dict[str, float]) -> None:
        """A B C ve (vektör kipinde) I J K sözcüklerini ayırıp duruma işler."""
        aci = {k: w.pop(k) for k in "ABC" if k in w}
        self._doner_var = bool(aci)
        if self.tcp == "vektor":
            if aci:
                raise CamError("G43.5 (vektör biçimi) ile döner eksen sözcüğü karışamaz")
            v = {k: w.pop(k) for k in "IJK" if k in w}
            if v:
                self.vektor_yaz(v, "IJK")
                self._doner_var = True
            return
        if self.tcp == "aci" and any(k in w for k in "IJK"):
            raise CamError("G43.4 (açı biçimi) ile vektör (I J K) karışamaz; G43.5 gerekir")
        if "K" in w:
            raise CamError("K kelimesi desteklenmiyor (yalnız G17 ve G43.5)")
        self.doner_yaz(aci)


# ---------------------------------------------------------------- Sinumerik


class _Sinumerik5(_Bes, _SinumerikReader):
    oriwks = False

    def satir(self, raw: str) -> None:
        s = " ".join(raw.split(";", 1)[0].upper().split())
        if not s:
            return
        if self.komut(s):
            return
        aci: dict[str, float] = {}
        vec: dict[str, float] = {}
        dc: set[str] = set()
        kalan = []
        for tok in s.split(" "):
            if tok in ("G93", "G94"):
                self.ters = tok == "G93"
                if tok == "G94":
                    kalan.append(tok)
                continue
            for desen, hedef in ((_DC, aci), (_VEK_S, vec), (_DONER, aci)):
                m = desen.fullmatch(tok)
                if m is None:
                    continue
                if m.group(1) in hedef:
                    raise CamError(f"'{tok}': aynı sözcük satırda iki kez")
                hedef[m.group(1)] = float(m.group(2))
                if desen is _DC:
                    dc.add(m.group(1))
                break
            else:
                kalan.append(tok)
        self.yonelim(aci, vec, dc)
        gs, ms, w = sinumerik_satiri(" ".join(kalan)) or ([], [], {})
        if "T" in w:
            self.boy = False
        if "D" in w:
            D = w["D"]
            if D == 0:  # telafisiz: yalnız makine koordinatlı yol (Z ölçü hattı)
                if self.boy:
                    self.kip_degisti()
                w.pop("D")
                self.d_ok = True
            self.boy = D != 0
        self.ters_f = w.get("F") if self.ters else None
        self.line(gs, ms, w)
        if (aci or vec) and not any(k in w for k in "XYZ"):
            self.yalniz_doner()

    def yonelim(self, aci: dict[str, float], vec: dict[str, float], dc: set[str]) -> None:
        if vec:
            if self.tcp is None:
                raise CamError("A3= B3= C3= yalnız TRAORI etkinken yazılabilir")
            if not self.oriwks:
                raise CamError("A3= B3= C3=: önce ORIWKS yazılmalı (yönün koordinat sistemi belirsiz)")
            if aci or (self.tcp == "aci" and self.aci_yazildi):
                raise CamError("yön vektörü ile döner eksen sözcüğü karışamaz")
            self.tcp = "vektor"
            self.vektor_yaz(vec, "ABC")
        elif aci:
            if self.tcp == "vektor":
                raise CamError("yön vektörü ile döner eksen sözcüğü karışamaz")
            self.aci_yazildi = True
            self.doner_yaz(aci, dc)

    aci_yazildi = False

    def komut(self, s: str) -> bool:
        """Tek satırlık komutlar; tanındıysa True."""
        if s == "TRAORI":
            if self.frame is not None:
                raise CamError("TRAORI: CYCLE800 düzlemi etkinken desteklenmiyor")
            if not self.boy:
                raise CamError("TRAORI: takım boyu telafisi (D) kapalı")
            self.kip_degisti()
            self.tcp, self.vec, self.aci_yazildi, self.oriwks = "aci", None, False, False
        elif s == "TRAFOOF":
            if self.tcp is not None:
                self.kip_degisti()
            self.tcp = self.vec = None
        elif s in ("ORIWKS", "ORIAXES", "ORIVECT"):
            if self.tcp is None:
                raise CamError(f"{s} yalnız TRAORI etkinken destekleniyor")
            self.oriwks = self.oriwks or s == "ORIWKS"
        elif _SUPA.fullmatch(s):
            self.cekildi()
            self.boy = False
            self.d_ok = True  # D0 açıkça yazıldı: makine koordinatlı yol olabilir
        elif s.startswith("CYCLE800"):
            self.cycle800(s)
        else:
            return False
        return True

    def cycle800(self, s: str) -> None:
        m = _CYCLE800.fullmatch(s)
        if m is None:
            raise CamError(f"CYCLE800 çözülemedi ('{s}')")
        if self.tcp is not None:
            raise CamError("CYCLE800: TRAORI etkinken desteklenmiyor (önce TRAFOOF)")
        if m.group(1).strip() == "":
            self.frame = None
            self.kip_degisti()
            return
        a = [x.strip() for x in m.group(1).split(",")]
        if len(a) != 16 or a[2] != "0" or a[3] != str(CYCLE800_MODE):
            raise CamError(
                f"CYCLE800: yalnız 16 parametre, _ST = 0, _MODE = {CYCLE800_MODE} (Z-Y-X) çağrı destekleniyor"
            )
        try:
            x = [float(v) for v in a[4:13]]
        except ValueError:
            raise CamError(f"CYCLE800 sayısı çözülemedi ('{s}')") from None
        if any(v != 0 for v in x[6:]) or a[13] not in ("1", "-1"):
            raise CamError("CYCLE800: döndürmeden sonra kaydırma (_X1 _Y1 _Z1) ve _DIR = 0 desteklenmiyor")
        self.frame = from_xyz(x[:3], x[5], x[4], x[3])  # _A, _B, _C: Z, Y, X dönüşleri
        self.kip_degisti()


# ---------------------------------------------------------------- Heidenhain


class _Heidenhain5(_Bes, _HeidenhainReader):
    kayma: tuple[float, float, float] | None = None

    def kur(self, machine: MachineProfile, metin: str) -> None:
        super().kur(machine, metin)
        self.boy = True  # TOOL CALL boyu hep etkin

    def blok(self, s: str) -> None:
        s = " ".join(s.split())
        if self.bitti:
            raise CamError("M30'dan sonra blok olamaz")
        if s in ("M3", "M5", "M30"):
            self.m_kodlari({s})
        elif s in ("M126", "M127"):
            pass  # sınırsız eksende en kısa yol; açılar programda sürekli yazılır
        elif s in ("M128", _TCPM):
            if self.frame is not None or self.kayma is not None:
                raise CamError("TCP: döndürülmüş düzlem / sıfır kaydırma etkinken desteklenmiyor")
            self.kip_degisti()
            self.tcp, self.vec = "aci", None
        elif s in ("M129", "FUNCTION RESET TCPM"):
            if self.tcp is not None:
                self.kip_degisti()
            self.tcp = self.vec = None
        elif s == "L M140 MB MAX":
            self.kip_degisti()
        elif s == "PLANE RESET STAY":
            self.frame = None
            self.kip_degisti()
        elif s == "TRANS DATUM RESET":
            self.kayma = None
            self.kip_degisti()
        elif s.startswith("TRANS DATUM"):
            m = _TRANS.fullmatch(s)
            if m is None or self.tcp is not None:
                raise CamError(f"sıfır kaydırma yalnız 'TRANS DATUM AXIS X Y Z' ve TCP kapalıyken ('{s}')")
            self.kayma = tuple(float(v) for v in m.groups())
            self.kip_degisti()
        elif s.startswith("PLANE"):
            m = _PLANE.fullmatch(s)
            if m is None or self.tcp is not None:
                raise CamError(
                    f"yalnız 'PLANE SPATIAL SPA SPB SPC TURN MB MAX FMAX SEQ±' destekleniyor ('{s}')"
                )
            self.frame = from_xyz(self.kayma or (0.0, 0.0, 0.0), *(float(v) for v in m.groups()))
            self.kip_degisti()
        elif s.split(" ")[0] in ("L", "LN"):
            self.dogrusal(s)
        else:
            super().blok(s)

    def dogrusal(self, s: str) -> None:
        cins, *toks = s.split(" ")
        aci: dict[str, float] = {}
        vec: dict[str, float] = {}
        kalan = []
        for t in toks:
            for desen, hedef in ((_VEK_H, vec), (_DONER, aci)):
                m = desen.fullmatch(t)
                if m is not None:
                    if m.group(1) in hedef:
                        raise CamError(f"'{t}': aynı sözcük blokta iki kez")
                    hedef[m.group(1)] = float(m.group(2))
                    break
            else:
                kalan.append(t)
        if (cins == "LN") != bool(vec) or (vec and (aci or self.tcp is None)):
            raise CamError("LN yalnız TCP (M128 / TCPM) etkinken, TX TY TZ ile ve döner eksensiz yazılır")
        if vec:
            self.vektor_yaz(vec, "XYZ")
            self.tcp = "vektor"
        elif self.tcp == "vektor":
            self.tcp = "aci"
        self.doner_yaz(aci)
        if self.kayma is not None and self.frame is None:
            raise CamError("sıfır kaydırma (TRANS DATUM) yalnız PLANE SPATIAL ile destekleniyor")
        if aci and not any(t[0] in "XYZ" for t in kalan):
            w, bayrak = self.kelimeler(kalan, "")
            self.ilerleme(w)
            self.state.motion = "G0" if "FMAX" in bayrak else "G1"
            self.yalniz_doner()
            self.m_kodlari(bayrak)
        else:
            self.dogru(kalan)


# ---------------------------------------------------------------- giriş noktası


def read_program5(text: str, machine: MachineProfile, tools: ToolLibrary) -> list[Toolpath]:
    """Profilin diliyle 5 eksen programını okur; hatalar CamError, mesajda 'satır <n>' (1 tabanlı)."""
    machine.validate()
    if machine.kinematics is None or not machine.kinematics.rotary:
        raise CamError(
            f"Tezgâh profili '{machine.name}': kinematik (döner eksen) yok; 5 eksen programı okunamaz"
        )
    t = {x.id: x for x in tools.tools if not isinstance(x, LatheTool)}
    arc_tol = 0.005
    if machine.controller == "heidenhain":
        h = _Heidenhain5(t, arc_tol)
        h.kur(machine, text)
        return yurut(h, text)
    if machine.controller == "sinumerik":
        rd = _Sinumerik5(t, arc_tol)
    elif machine.controller == "fanuc":
        rd = _Fanuc5(t, FANUC, arc_tol, machine_z=True)
    else:
        raise CamError(f"Tezgâh profili '{machine.name}': {machine.controller} 5 eksen okuyucusu yok")
    rd.kur(machine, text)
    for n, raw in enumerate(text.splitlines(), start=1):
        try:
            rd.satir(raw)
        except CamError as e:
            raise CamError(f"satır {n}: {e}") from None
    return rd.finish()
