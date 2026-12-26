"""
5 eksen postprosesör (SPEC 51): döndürülmüş iş düzlemi, takım ucu kontrolü (TCP), ters zaman ilerlemesi.

Biçim seçimi yolun `meta.axis_mode`'u ve profilin `multiaxis` alanıyla (SPEC 51 tablosu):
- `3+2` + `swivel ≠ yok` → döndürülmüş düzlem (`CYCLE800`, `PLANE SPATIAL`, `G68.2`), yerel 3 eksen blokları;
- `3+2` + `swivel = yok` → 41 `machine_toolpath` (makine koordinatı + sabit açılar);
- `5` + `tcp ≠ yok` → TCP açık (`TRAORI`, `M128` / `FUNCTION TCPM`, `G43.4` / `G43.5`),
  açı ya da vektör biçimi;
- `5` + `tcp = yok` → 42 `linearize` + `to_machine` → eklem değerleri, `G93`.

Op'lar arası güvenlik (her op aynı sırayla):
1. Takım makinede geri çekilir (`Retract`), sonra döner eksenler konumlanır ya da düzlem döndürülür.
2. Yaklaşma: ham malzeme ve bağlama elemanlarının tamamını takım ekseni yönünde `CLEARANCE` kadar aşan
   düzleme G0, oradan eksen boyunca op başına G0. 3 eksendeki güvenli Z'nin eğik eksendeki karşılığı.
3. Op sonunda aynı düzleme eksen boyunca çıkılır; kip kapatılır ve takım yeniden geri çekilir.

TCP kapalı çıkışta program koordinatı = eklem değeri − iş sıfırı kaydı; kayıt = `wcs.origin − kin.gauge`
(eksenler sıfırdayken ölçü noktası `gauge`'da). Z ölçü hattınındır, takım boyu telafisi kapalıdır (Fanuc
G49, Sinumerik D0). Heidenhain'de TOOL CALL boyu hep telafi ettiğinden Z'den L çıkarılır. Böyle bir program
yalnız hesapta kullanılan iş sıfırı ve takım boyuyla doğrudur; ikisi de programa yorum olarak yazılır.
"""

from __future__ import annotations

import itertools
import math
from dataclasses import replace

import numpy as np

from cam.gcode.dialect import FANUC, Dialect
from cam.gcode.modal import ModalState, fmt, snap
from cam.gcode.writer import _yazilabilir
from cam.model import (
    CamError,
    CylinderStock,
    Frame,
    Kinematics,
    LatheTool,
    MachineProfile,
    Move,
    MoveType,
    Plane,
    Setup,
    Tool,
    ToolLibrary,
    Toolpath,
    Wcs,
)
from cam.model import (
    FeedMode as YolIlerleme,
)
from cam.multiaxis.indexed import machine_toolpath, to_world, xyz_angles, zxz_angles
from cam.multiaxis.kinematics import all_solutions, forward, inverse_axes
from cam.multiaxis.linearize import inverse_time, joint_path, linearize
from cam.post.blocks import (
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
from cam.post.check import _devir, _ilerleme, _takim
from cam.post.format_heidenhain import HEIDENHAIN
from cam.post.format_iso import _Planner
from cam.post.format_multiaxis import G93_ONDALIK, bicimle
from cam.post.format_sinumerik import SINUMERIK
from cam.setups import CLEARANCE

__all__ = ["post5", "swivel_angles"]

DILLER = {"sinumerik": SINUMERIK, "heidenhain": HEIDENHAIN, "fanuc": FANUC}
Z = (0.0, 0.0, 1.0)
SINIR_TOL = 1e-6  # mm, derece: kurs / açı sınırı karşılaştırma payı
UYARILAR = (
    "DOGRULANMAMIS PROFIL - ILK PARCADA KURU CALISTIRIN",
    "5 EKSEN CIKTISI GERCEK TEZGAHTA DOGRULANMADI",
)


def swivel_angles(
    frame: Frame, machine: MachineProfile, prev: tuple[float, ...] | None = None
) -> tuple[float, ...]:
    """Dile göre döndürme açıları: Sinumerik `CYCLE800` ve Heidenhain `PLANE SPATIAL` için `xyz_angles`,
    Fanuc `G68.2` için `zxz_angles` (derece).

    Açılar yalnız çerçeveye bağlıdır; `prev` (önceki döner eksen açıları) sonucu değiştirmez, tezgâhın
    çözüm dalını `Swivel.yon` seçer."""
    if machine.controller in ("sinumerik", "heidenhain"):
        return xyz_angles(frame)
    if machine.controller == "fanuc":
        return zxz_angles(frame)
    raise CamError(f"Tezgâh profili '{machine.name}': {machine.controller} dilinde döndürülmüş düzlem yok")


# ---------------------------------------------------------------- op denetimi ve biçim seçimi


def _mod(tp: Toolpath) -> str:
    """'3' | '3+2' | '5'. `meta` yoksa: çerçeve → 3+2, takım ekseni → 5, ikisi de yok → 3."""
    if tp.meta is not None:
        mod = tp.meta.axis_mode
        if mod not in ("3", "3+2", "5"):
            raise CamError(f"'{tp.name}': eksen modu {mod!r} 5 eksen postunda yok (3, 3+2, 5)")
        return mod
    if tp.frame is not None:
        return "3+2"
    return "5" if any(m.axis is not None for m in tp.moves) else "3"


def _op_denetle(tp: Toolpath, mod: str) -> None:
    if not isinstance(tp.tool, Tool) or isinstance(tp.tool, LatheTool):
        raise CamError(f"'{tp.name}': 5 eksen postu yalnız freze takımı yazar")
    if not tp.moves:
        raise CamError(f"'{tp.name}': yolda hareket yok")
    if tp.plane is not Plane.XY or tp.feed_mode is not YolIlerleme.PER_MIN or tp.css is not None:
        raise CamError(f"'{tp.name}': yalnız G17, G94 (mm/dk) ve sabit devirli yol yazılır")
    if tp.coord != "kartezyen" or any(m.c is not None for m in tp.moves):
        raise CamError(f"'{tp.name}': polar / silindirik koordinat ve C indeksi bu postta yok (SPEC 49)")
    if mod == "3":
        _yazilabilir(tp)
    if mod == "3+2":
        if tp.frame is None:
            raise CamError(f"'{tp.name}': 3+2 yolunda iş düzlemi (frame) yok")
        for i, m in enumerate(tp.moves, start=1):
            if m.axis is not None and max(abs(a - b) for a, b in zip(m.axis, Z, strict=True)) > 1e-9:
                raise CamError(
                    f"'{tp.name}' hareket {i}: 3+2 yolunda takım ekseni iş düzleminin z'si olmalı "
                    "(eş zamanlı yol için axis_mode = '5')"
                )


def _boy(tp: Toolpath, tools: ToolLibrary) -> float:
    """Takım ölçü boyu L; kütüphanedeki takım yoldakiyle aynı boy ve çapta olmalı."""
    t = tools.get(tp.tool.id)
    if isinstance(t, LatheTool):
        raise CamError(f"'{tp.name}': T{tp.tool.id} kütüphanede torna takımı")
    if t.gauge_length is None:
        raise CamError(f"'{tp.name}': takım '{t.name}' ölçü boyu bilinmiyor (tutucu / taşma yok)")
    if tp.tool.gauge_length != t.gauge_length or tp.tool.D != t.D:
        raise CamError(f"'{tp.name}': T{t.id} yoldaki takımla kütüphanedeki takım farklı (boy / çap)")
    return float(t.gauge_length)


def _eksenler(tp: Toolpath) -> list[np.ndarray]:
    """Her hareketin takım ekseni, WCS'de."""
    R = np.eye(3) if tp.frame is None else np.array(tp.frame.R)
    return [R @ np.array(Z if m.axis is None else m.axis) for m in tp.moves]


def _aci_denetle(tp: Toolpath, kin: Kinematics, max_jump: float) -> None:
    """Her hareketin döner eksen açıları sınır içinde mi, ardışık değişim `max_jump`'ı aşıyor mu."""
    prev = None
    for i, a in enumerate(_eksenler(tp), start=1):
        try:
            q = inverse_axes(kin, a, prev)
        except CamError as e:
            raise CamError(f"'{tp.name}' hareket {i}: {e}") from None
        if prev is not None:
            _sicrama(tp.name, f"hareket {i}", kin, prev, q, max_jump)
        prev = q


def _dal_sec(tp: Toolpath, kin: Kinematics, max_jump: float) -> Kinematics:
    """Yolun tamamını sıçramadan taşıyan çözüm dalı.

    Ters kinematik yola sıfıra en yakın çözümden başlar; sınırları simetrik olmayan eksende (ör. A −120…30)
    bu dal yolun ortasında sınıra dayanabilir. O zaman sınırlı eksenler tek işarete kısıtlanıp öbür dal
    denenir. Hiçbiri olmazsa ilk denemenin hatası verilir."""
    try:
        _aci_denetle(tp, kin, max_jump)
        return kin
    except CamError as e:
        ilk = e
    for k, e in enumerate(kin.rotary):
        if e.min is None or not e.min < 0.0 < e.max:
            continue
        for lo, hi in ((e.min, 0.0), (0.0, e.max)):
            rot = list(kin.rotary)
            rot[k] = replace(e, min=lo, max=hi)
            aday = replace(kin, rotary=tuple(rot))
            try:
                _aci_denetle(tp, aday, max_jump)
                return aday
            except CamError:
                continue
    raise ilk


def _sicrama(ad: str, yer: str, kin: Kinematics, q0, q1, max_jump: float) -> None:
    for e, a, b in zip(kin.rotary, q0, q1, strict=True):
        if abs(b - a) > max_jump:
            raise CamError(
                f"'{ad}' {yer}: {e.name} ekseni {a:.3f}° → {b:.3f}° sıçrıyor (> max_jump {max_jump:g}°; "
                "tekillik geçişi)"
            )


def _kurs_denetle(tp: Toolpath, machine: MachineProfile, Q: np.ndarray) -> None:
    """Eklem değerleri doğrusal kursların içinde mi (yaklaşma ve çıkış noktaları dahil)."""
    for i, (ad, lim) in enumerate((("X", machine.x), ("Y", machine.y), ("Z", machine.z))):
        if lim is None:
            continue
        kotu = np.flatnonzero((Q[:, i] < lim.min - SINIR_TOL) | (Q[:, i] > lim.max + SINIR_TOL))
        if len(kotu):
            v = Q[kotu[0], i]
            raise CamError(
                f"'{tp.name}': {ad} makinede {v:.4f}, kurs [{lim.min:g}, {lim.max:g}] dışında "
                "(yaklaşma / çıkış hareketleri dahil)"
            )


# ---------------------------------------------------------------- yaklaşma ve çıkış


def _koseler(setup: Setup) -> np.ndarray:
    """Ham malzeme ve bağlama elemanlarının sınır kutusu köşeleri, WCS."""
    out = []
    for b in [setup.stock, *setup.fixtures]:
        if isinstance(b, CylinderStock):
            lo, hi = b.bbox()
        else:
            lo, hi = (b.xmin, b.ymin, b.zmin), (b.xmax, b.ymax, b.zmax)
        out += itertools.product(*zip(lo, hi, strict=True))
    return np.array(out, dtype=float)


def _guvenli(p: np.ndarray, a: np.ndarray, koseler: np.ndarray) -> np.ndarray:
    """p'den a boyunca, bütün köşeleri a yönünde CLEARANCE kadar aşan düzleme çıkış; zaten üstündeyse p."""
    s = float(np.max(koseler @ a)) + CLEARANCE - float(p @ a)
    return p + max(s, 0.0) * a


def _sarmala(tp: Toolpath, koseler: np.ndarray) -> Toolpath:
    """Yolun başına güvenli düzlemden iniş, sonuna güvenli düzleme çıkış (G0, takım ekseni boyunca)."""
    A = _eksenler(tp)
    fr = tp.frame

    def uc(p, a) -> tuple[float, float, float]:
        w = np.array(p, dtype=float) if fr is None else fr.to_world(p)
        g = _guvenli(w, a, koseler)
        if np.array_equal(g, w):
            return tuple(p)
        return tuple(float(v) for v in (g if fr is None else fr.to_local(g)))

    moves = list(tp.moves)
    start = uc(tp.start, A[0])
    if start != tuple(tp.start):
        moves.insert(0, Move(MoveType.RAPID, tp.start, axis=tp.moves[0].axis))
    son = tp.moves[-1]
    bitis = uc(son.end, A[-1])
    if bitis != tuple(son.end):
        moves.append(Move(MoveType.RAPID, bitis, axis=son.axis))
    return replace(tp, start=start, moves=moves)


# ---------------------------------------------------------------- blok planı


class _Plan5(_Planner):
    """SPEC 30 planlayıcısı + döner eksen / yön sözcükleri ve 5 eksen kip blokları."""

    def __init__(self, d: Dialect, machine: MachineProfile) -> None:
        super().__init__(d, 0.0, None)
        self.m = machine
        self.kin = machine.kinematics
        self.rot: tuple[float, ...] | None = None  # yazılmış açılar; None → bilinmiyor
        self.cekili = False  # takım makinede geri çekilmiş mi
        self.z_cekme = machine.tool_change_z
        if self.z_cekme is None and machine.z is not None:
            self.z_cekme = machine.z.max

    # --- kipler -----------------------------------------------------------------------
    def bilinmez(self) -> None:
        """Kip değişti: konum, F ve hareket tipi yeniden yazılacak."""
        self.state = ModalState(rpm=self.state.rpm, tool=self.state.tool)

    def kip(self, blok) -> None:
        self.blocks.append(blok)
        self.bilinmez()

    def cek(self) -> None:
        """Makinede geri çekme. Z kursu bilinmiyorsa program durur: önce iş mili durdurulur (Heidenhain
        hariç: orada `M140 MB MAX` kurs bilgisi istemez). Zaten çekiliyse blok yazılmaz."""
        if self.cekili:
            return
        if self.z_cekme is None and self.m.controller != "heidenhain" and self.state.rpm is not None:
            self.blocks.append(Spindle(None))
            self.state.rpm = None
        self.kip(Retract(self.z_cekme))
        self.cekili = True

    def mil(self, rpm: float) -> None:
        S = round(rpm)
        if self.state.rpm != S:
            self.blocks.append(Spindle(S))
            self.state.rpm = S

    def takim(self, tp: Toolpath) -> None:
        """Gerekirse takım değişimi, sonra geri çekme. Heidenhain'de devir TOOL CALL'ın parçasıdır; diğer
        dillerde Z kursu bilinmiyorsa iş mili elle uzaklaştırma durağından (M0) sonra açılır."""
        if tp.tool.id != self.state.tool:
            if self.z_cekme is not None:
                self.cek()
            self.tool_and_spindle(tp.tool.id, tp.rpm)
            self.cekili = False  # takım değişiminden sonraki konum tezgâha bağlı
            if self.z_cekme is None and self.m.controller != "heidenhain":
                self.blocks.pop()
                self.state.rpm = None
        elif self.m.controller == "heidenhain":
            self.mil(tp.rpm)
        self.cek()

    def acilar(self, acilar) -> tuple[Doner, ...]:
        """Değişen döner eksen sözcükleri; açılar yazılacak ondalığa yuvarlanır."""
        yeni = tuple(self.s(float(a)) for a in acilar)
        eski = self.rot
        self.rot = yeni
        return tuple(
            Doner(e.name, v, e.min is None)
            for i, (e, v) in enumerate(zip(self.kin.rotary, yeni, strict=True))
            if eski is None or eski[i] != v
        )

    def konumla(self, acilar) -> None:
        """Döner eksenleri takım geri çekilmişken konumla (üç dilde de bütün eksenler yazılır)."""
        self.rot = None
        self.kip(Rotary(self.acilar(acilar)))

    # --- hareketler -------------------------------------------------------------------
    def basla(self, p, g43: int | None = None, rot=(), vec=None) -> None:
        """Op'un ilk G0'ı: üç eksen de yazılır."""
        self.cekili = False
        self.blocks.append(Rapid(*(self.s(v) for v in p), g43, rot, vec))
        self.set_pos(p)
        self.p_true = tuple(p)

    def git(self, t: MoveType, p, F: float | None, rot=(), vec=None) -> None:
        """G0 / G1, döner eksen veya vektörle. Yalnız döner harekette de bir doğrusal eksen yazılır."""
        x, y, z = self.changed_axes(p)
        if x is None and y is None and z is None:
            x = self.s(p[0])
        if t is MoveType.RAPID:
            self.blocks.append(Rapid(x, y, z, None, rot, vec))
        else:
            self.blocks.append(Linear(x, y, z, F, rot, vec))
        self.set_pos(p)
        self.p_true = tuple(p)

    # --- op biçimleri -----------------------------------------------------------------
    def uc_eksen(self, tp: Toolpath) -> None:
        """3 eksen op: döner eksenler sıfırda, iş koordinatında SPEC 30 / 31 blokları."""
        self.konumla(inverse_axes(self.kin, Z))
        self._yerel(tp)

    def _yerel(self, tp: Toolpath) -> None:
        self.blocks.append(LengthOn())
        self.mil(tp.rpm)
        self.basla(tp.start, tp.tool.id if self.d.tool_length_comp else None)
        for m in tp.moves:
            self.move(m)

    def duzlem(self, tp: Toolpath) -> None:
        """Döndürülmüş iş düzlemi: yerel 3 eksen blokları."""
        fr = tp.frame
        acilar = inverse_axes(self.kin, fr.to_world_vec(Z))
        a3 = tuple(self.s(v) for v in swivel_angles(fr, self.m))
        o = tuple(self.s(v) for v in fr.origin)
        self.kip(Swivel(o, a3, _yon(self.kin, acilar, self.m.controller), self.m.multiaxis.swivel_data or ""))
        self.rot = None  # döner eksenleri kontrolör konumladı
        self._yerel(tp)
        self.kip(SwivelReset())

    def tcp(self, tp: Toolpath) -> None:
        """TCP açık: uç WCS'de, yön açı ya da vektör."""
        ma = self.m.multiaxis
        w = to_world(tp)
        q = inverse_axes(self.kin, w.moves[0].axis)
        self.konumla(q)
        self.mil(tp.rpm)
        self.kip(TcpOn(ma.tcp, ma.vector, tp.tool.id))
        self.basla(w.start, None, (), w.moves[0].axis if ma.vector else None)
        for m in w.moves:
            q = inverse_axes(self.kin, m.axis, q)
            F = None if m.type is MoveType.RAPID else self.feed_value(m.feed)
            if ma.vector:
                self.git(m.type, m.end, F, vec=m.axis)
            else:
                self.git(m.type, m.end, F, rot=self.acilar(q))
        self.kip(TcpOff(ma.tcp))

    def makine_sabit(self, tp: Toolpath, wcs, L: float, kayit: np.ndarray) -> None:
        """3+2, düzlem döndürme komutu yok: makine koordinatı, sabit açılar (yaylar kalır)."""
        mt, acilar = machine_toolpath(tp, self.kin, wcs, L)
        self.konumla(acilar)
        self.mil(tp.rpm)
        self.basla(np.array(mt.start) - kayit)
        for m in mt.moves:
            c = None if m.center is None else (m.center[0] - kayit[0], m.center[1] - kayit[1])
            self.move(replace(m, end=tuple(np.array(m.end) - kayit), center=c))

    def makine_g93(self, tp: Toolpath, lin: Toolpath, Q: np.ndarray, kayit: np.ndarray) -> None:
        """TCP kapalı eş zamanlı: eklem değerleri; her G1'de G93 F'si, G0'dan önce ve sonda G94."""
        self.konumla(Q[0, 3:])
        self.mil(tp.rpm)
        self.basla(Q[0, :3] - kayit)
        n = len(lin.moves)
        F = _ters_zaman(lin, Q)
        ters = False
        for i, m in enumerate(lin.moves):
            if F[i] is None and m.type is not MoveType.RAPID:
                continue  # ne uç ne eksen değişiyor
            kesme = m.type is not MoveType.RAPID
            if kesme != ters:
                self.blocks.append(FeedMode(kesme))
                self.state.feed = None
                ters = kesme
            f = None
            if kesme:
                f = snap(F[i], G93_ONDALIK)
                if f <= 0:
                    raise CamError(f"'{tp.name}' hareket {i + 1}/{n}: G93 F değeri sıfıra yuvarlanıyor")
            self.git(m.type, Q[i + 1, :3] - kayit, f, rot=self.acilar(Q[i + 1, 3:]))
        if ters:
            self.blocks.append(FeedMode(False))
            self.state.feed = None


def _yon(kin: Kinematics, acilar, dil: str) -> int:
    """Seçilen çözüm dalı. Ana eksen: takıma en yakın kafa ekseni, yoksa masanın tabandaki ekseni."""
    kafa = [i for i, e in enumerate(kin.rotary) if e.carrier == "kafa"]
    k = kafa[-1] if kafa else 0
    if dil == "heidenhain":
        return 1 if acilar[k] >= -1e-9 else -1
    a = forward(kin, [0.0, 0.0, 0.0, *acilar], 0.0, Wcs())[1]
    diger = [s[k] for s in all_solutions(kin, a / np.linalg.norm(a))]
    return 1 if acilar[k] > min(diger) + 1e-6 else -1


def _ters_zaman(lin: Toolpath, Q: np.ndarray) -> list[float | None]:
    """Hareket başına G93 F'si (42 `inverse_time`); G0 ve sıfır boylu dönmesiz harekette None.

    Yalnız döner harekette F_rot = hareketin ilerlemesi, derece/dk sayılır (G94'te döner eksen kuralı)."""
    P = lin.points()
    out: list[float | None] = []
    for i, m in enumerate(lin.moves):
        duruyor = np.linalg.norm(P[i + 1] - P[i]) < 1e-9 and np.max(np.abs(Q[i + 1, 3:] - Q[i, 3:])) < 1e-9
        if m.type is MoveType.RAPID or duruyor:
            out.append(None)
            continue
        tek = replace(lin, start=tuple(P[i]), moves=[m])
        out.append(float(inverse_time(tek, Q[i : i + 2], F_rot=m.feed)[0]))
    return out


# ---------------------------------------------------------------- program


def _profil_denetle(machine: MachineProfile, setup: Setup, program_no: int) -> None:
    machine.validate()
    ad = f"Tezgâh profili '{machine.name}'"
    if machine.kind != "mill":
        raise CamError(f"{ad}: 5 eksen postu yalnız freze profilinde ({machine.kind})")
    if machine.kinematics is None or not machine.kinematics.rotary:
        raise CamError(f"{ad}: kinematik (döner eksen) yok; 5 eksen programı yazılamaz")
    if machine.controller not in DILLER:
        raise CamError(f"{ad}: {machine.controller} dilinde 5 eksen çıkışı yok ({', '.join(DILLER)})")
    if not isinstance(setup, Setup):
        raise CamError("post5: kurulum (setup) verilmeli (iş sıfırı ve ham malzeme)")
    lo, hi = machine.program_no_range
    if not lo <= program_no <= hi:
        raise CamError(f"Program numarası {program_no} tezgâh aralığı [{lo}, {hi}] dışında")


def _tolerans(**kw: float) -> None:
    for ad, v in kw.items():
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not (math.isfinite(v) and v > 0):
            raise CamError(f"post5: {ad} pozitif ve sonlu olmalı ({v!r}); doğrusallaştırma kapatılamaz")


def _bicim(machine: MachineProfile, tp: Toolpath, mod: str) -> str:
    """'3' | 'duzlem' | 'sabit' | 'tcp' | 'g93' (SPEC 51 tablosu)."""
    if mod == "3":
        return "3"
    ma = machine.multiaxis
    if ma is None:
        raise CamError(f"'{tp.name}': profilde 5 eksen seçenekleri (multiaxis) yok; {mod} yolu yazılamaz")
    if mod == "3+2":
        return "duzlem" if ma.swivel != "yok" else "sabit"
    if ma.tcp != "yok":
        if ma.vector != (ma.tcp == "g43.5") and machine.controller == "fanuc":
            raise CamError(f"'{tp.name}': Fanuc'ta vektör biçimi G43.5, açı biçimi G43.4 ister ({ma.tcp})")
        return "tcp"
    if machine.controller == "heidenhain":
        raise CamError(f"'{tp.name}': TNC 640'ta TCP kapalı eş zamanlı yol yok; M128 / TCPM kullanın")
    return "g93"


def post5(
    ops: list[Toolpath],
    machine: MachineProfile,
    setup: Setup,
    tools: ToolLibrary,
    program_no: int = 1,
    tol_p: float = 1e-3,
    tol_a: float = 0.05,
    max_jump: float = 90.0,
) -> str:
    """Denetim + biçim seçimi + program metni; SPEC 30 `post` ile aynı başlık / yorum kuralları.
    `kinematics` yok → CamError. Bütün denetimler geçmeden metin üretilmez."""
    _profil_denetle(machine, setup, program_no)
    _tolerans(tol_p=tol_p, tol_a=tol_a, max_jump=max_jump)
    if max_jump > 180.0:
        raise CamError(f"post5: max_jump en çok 180° olmalı ({max_jump:g}); sınırsız eksen kısa yoldan döner")
    if not ops:
        raise CamError("post5: op yok")
    wcs = setup.wcs
    d = replace(DILLER[machine.controller], decimals=machine.decimals)
    koseler = _koseler(setup)
    p = _Plan5(d, machine)
    bicimler: set[str] = set()
    boylar: dict[int, float] = {}
    for tp in ops:
        if not isinstance(tp, Toolpath):
            raise CamError(f"post5: op Toolpath olmalı ({type(tp).__name__})")
        tp.validate()
        mod = _mod(tp)
        _op_denetle(tp, mod)
        bicim = _bicim(machine, tp, mod)
        bicimler.add(bicim)
        L = boylar[tp.tool.id] = _boy(tp, tools)
        _takim(machine, tp.name, tp.tool.id)
        _devir(machine, tp.name, tp.rpm)
        for i, m in enumerate(tp.moves, start=1):
            if m.type is not MoveType.RAPID:
                _ilerleme(machine, tp, i, m.feed)
        kin = p.kin = _dal_sec(tp, machine.kinematics, max_jump)

        yol = _sarmala(tp, koseler)
        # Doğrusal kurs: TCP açıkken de eksenlerin gideceği yer (yaylar kirişlenmiş, uçlar arası bölünmüş).
        lin = linearize(yol, kin, wcs, L, tol_p, tol_a) if bicim == "g93" else to_world(yol)
        Q = joint_path(lin, kin, wcs, L)
        for i in range(1, len(Q)):
            _sicrama(tp.name, f"doğrusallaştırılmış nokta {i}", kin, Q[i - 1, 3:], Q[i, 3:], max_jump)
        _kurs_denetle(tp, machine, Q)

        kayit = np.array(wcs.origin) - np.array(kin.gauge)
        p.takim(tp)
        if bicim == "3":
            p.uc_eksen(yol)
        elif bicim == "duzlem":
            p.duzlem(yol)
        elif bicim == "tcp":
            p.tcp(yol)
        elif bicim == "sabit":
            boy = np.array([0.0, 0.0, L if machine.controller == "heidenhain" else 0.0])
            p.makine_sabit(yol, wcs, L, kayit + boy)
        else:
            p.makine_g93(yol, lin, Q, kayit)
        p.cek()
    if p.state.rpm is not None and machine.controller == "heidenhain":
        p.blocks.append(Spindle(None))
    blocks = [Start(program_no, wcs.code), *_yorumlar(machine, setup, bicimler, boylar)]
    if "duzlem" in bicimler:
        blocks.append(SwivelReset())  # yarıda kesilmiş programdan kalan düzlem / TCP
    if "tcp" in bicimler:
        blocks.append(TcpOff(machine.multiaxis.tcp))
    return bicimle([*blocks, *p.blocks, End()], machine, d, str(program_no))


def _yorumlar(machine: MachineProfile, setup: Setup, bicimler: set[str], boylar: dict) -> list[Comment]:
    out = [Comment(f"POST {machine.name} {machine.controller.upper()} 5X")]
    if not machine.verified:
        out += [Comment(u) for u in UYARILAR]
    if bicimler & {"g93", "sabit"}:
        kayit = np.array(setup.wcs.origin) - np.array(machine.kinematics.gauge)
        xyz = " ".join(f"{a}{fmt(v, 6).rstrip('.')}" for a, v in zip("XYZ", kayit, strict=True))
        out.append(Comment("TCP KAPALI - YALNIZ BU IS SIFIRI VE TAKIM BOYU ILE GECERLI"))
        out.append(Comment(f"IS SIFIRI {setup.wcs.code} {xyz}"))
        out += [Comment(f"T{t} BOY {fmt(L, 3).rstrip('.')}") for t, L in sorted(boylar.items())]
    return out
