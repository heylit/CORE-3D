"""
Siemens Sinumerik 840D sl / 828D doğal dil biçimleyicisi (SPEC 31).

`plan()`'ın bloklarını biçimler; karar vermez. Farklar (Fanuc'a göre): `G71` metrik, noktasız sayı
(`10`, `-2.5`), `; yorum`, `T<n> M6` sonra ayrı satırda `D1` (G43 yok; D takımın kesici ağzıdır, Siemens
varsayılanı; "flat D number" (MD18102) açık tezgâhlarda D = T gerekir, desteklenmiyor), satır numarası yok,
`%` / `O` yok. Yorumlar başlık satırından önce yazılır.
İş sıfırı `G54..G57`; `G58` / `G59` Siemens'te eksen ofsetidir → CamError.
Delik op'ları `SINUMERIK`'te kanonik açılımla (canned_cycles = False). Kaynak: SINUMERIK 840D sl / 828D
Fundamentals Programming Manual (6FC5398-1BP40).

AT4: `SINUMERIK_CEVRIM` (`post(..., cycles=True)`) delik op'larını modal çağrıyla yazar:
`F<f>`, `MCALL CYCLE8x(...)`, her delik için `X.. Y..` (G0), kapanışta yalnız `MCALL`. Parametre sırası
(SINUMERIK 840D sl Cycles / G-code programlama kılavuzu, CYCLE81–84 tabloları; taşıma listesi):
- CYCLE81(RTP, RFP, SDIS, DP, DPR)
- CYCLE82(RTP, RFP, SDIS, DP, DPR, DTB)                      DTB > 0: bekleme saniye (uyumluluk kipi)
- CYCLE83(RTP, RFP, SDIS, DP, DPR, FDEP, FDPR, DAM, DTB, DTS, FRF, VARI)
  FDEP ilk delme derinliği (mutlak), DAM sonraki dalma (azalma) miktarı, FRF ilk dalma ilerleme çarpanı,
  VARI 0 talaş kırma / 1 talaş boşaltma.
- CYCLE84(RTP, RFP, SDIS, DP, DPR, DTB, SDAC, MPIT, PIT, POSS, SST, SST1)
  SDAC çevrim sonrası dönüş (3 = M3), MPIT metrik diş büyüklüğü (boş: PIT kullanılır), PIT hatve [mm],
  SST kılavuz devri, SST1 geri çıkış devri.
RTP, RFP, DP mutlak; DPR artımlı (hep boş); SDIS işaretsiz, R = RFP + SDIS.
Eşleme: RTP = G98 → çevrim öncesi Z (op başı), G99 → R; RFP = malzeme üstü (`stock_top`, yoksa kurulumun
ham malzeme üstü), R bunun altındaysa (alnı işlenmiş yüzeyde delik) RFP = R ve SDIS = 0; DP = dip Z;
CYCLE83: FDEP = RFP − Q, DAM = Q, FRF = 1, VARI = 1; CYCLE84: SDAC = 3,
SST = SST1 = devir, M29 yazılmaz (rijit kılavuz çevrimin kendisidir).
"""

from __future__ import annotations

from dataclasses import replace

from cam.gcode.dialect import Dialect
from cam.gcode.modal import fmt
from cam.model import CamError
from cam.post.blocks import (
    Arc,
    Block,
    Comment,
    Cycle,
    CycleEnd,
    Dwell,
    Linear,
    MachineZ,
    Rapid,
    RigidTap,
    Spindle,
    Start,
    ToolChange,
    ToolLength,
)
from cam.post.format_iso import _Formatter

__all__ = ["SINUMERIK", "SINUMERIK_CEVRIM", "format_sinumerik"]

SINUMERIK = Dialect(
    name="Sinumerik",
    decimals=3,
    feed_decimals=1,
    line_numbers=False,
    line_step=10,
    header=("G71 G90 G17 G94 G40 G54",),
    footer=("M5", "M30"),
    tool_change="M6",
    canned_cycles=False,
    peck_clearance=0.5,
)

SINUMERIK_CEVRIM = replace(SINUMERIK, name="Sinumerik cevrim", canned_cycles=True, rigid_tap="g84")
"""AT4: delik op'ları MCALL CYCLE81/82/83/84 ile (rijit kılavuz G84 çevrimiyle, M29 yok)."""

CYCLES = {"G81": "CYCLE81", "G82": "CYCLE82", "G83": "CYCLE83", "G84": "CYCLE84"}
PIT_DECIMALS = 4  # hatve ondalığı
DTB_DECIMALS = 3  # bekleme [s] ondalığı

WCS_SINUMERIK = ("G54", "G55", "G56", "G57")


def sayi(v: float, decimals: int) -> str:
    """Noktasız sayı: 10 → '10', -2.5 → '-2.5', 0 → '0' (fmt'nin sondaki noktası atılır)."""
    return fmt(v, decimals).rstrip(".")


class _SinumerikFormatter(_Formatter):
    """ISO biçimleyicisinin G kelimesi ve eksen kuralları; sayı, yorum, takım ve iş sıfırı Siemens'e göre."""

    def c(self, v: float) -> str:
        return sayi(v, self.d.decimals)

    def feed(self, F: float | None) -> list[str]:
        return [] if F is None else [f"F{sayi(F, self.d.feed_decimals)}"]

    baslik: Start | None = None  # başlık satırı yorumlardan sonra yazılır (dosya başı yorumla açılır)
    rfp: float | None = None  # AT4: malzeme üstü (CYCLE8x RFP)
    z: float | None = None  # son yazılan Z (G98'de RTP)
    rpm: int | None = None  # son iş mili devri (CYCLE84 SST)
    rtp: float | None = None  # açık çevrimin geri çekme düzlemi

    def cycle_args(self, b: Cycle) -> list[str]:
        """CYCLE8x parametreleri (sıra modül belgesinde); boş parametre ''."""
        if self.rfp is None:
            raise CamError("Sinumerik çevrimi: malzeme üstü (RFP) bilinmiyor; stock_top veya kurulum verin")
        rtp = self.z if b.retract == "G98" else b.r
        if rtp is None:
            raise CamError("Sinumerik çevrimi: geri çekme düzlemi (RTP) bilinmiyor")
        self.rtp = rtp  # MCALL kapanınca takım burada
        # Delik ağzı ham malzeme üstünün altında olabilir (alın işlenmiş yüzey, R ham üstün altında):
        # RFP = min(malzeme üstü, R) → SDIS ≥ 0 ve RFP + SDIS = R her zaman.
        rfp = min(self.rfp, b.r)
        sdis = b.r - rfp
        c = self.c
        a = [c(rtp), c(rfp), c(sdis), c(b.z), ""]
        if b.kind == "G82":
            a.append(sayi(b.p or 0.0, DTB_DECIMALS))
        elif b.kind == "G83":
            a += [c(rfp - b.q), "", c(b.q), "", "", "1", "1"]
        elif b.kind == "G84":
            if b.pitch is None or self.rpm is None:
                raise CamError("Sinumerik CYCLE84: hatve (PIT) veya devir (SST) bilinmiyor")
            a += ["", "3", "", sayi(b.pitch, PIT_DECIMALS), "", str(self.rpm), str(self.rpm)]
        return a

    def cycle(self, b: Cycle) -> None:
        """İlk satır: F, `MCALL CYCLE8x(...)`, ilk konum; sonraki satırlar yalnız konum (G0)."""
        if not self.d.canned_cycles:
            raise CamError("Sinumerik: Cycle bloğu yazılamaz (SPEC 31: kanonik açılım; AT4: cycles=True)")
        if b.first:
            if b.kind not in CYCLES:
                raise CamError(f"Sinumerik: {b.kind} çevrimi yok")
            if b.F is not None:
                self.emit(self.feed(b.F))
            self.emit([f"MCALL {CYCLES[b.kind]}({', '.join(self.cycle_args(b))})"])
        self.emit(self.g("G0") + self.axes(b, ("x", "y")))

    def block(self, b: Block) -> None:
        if isinstance(b, Start):
            if b.wcs not in WCS_SINUMERIK:
                raise CamError(
                    f"Sinumerik: iş sıfırı {b.wcs} yazılamaz; G58 / G59 Siemens'te eksen ofsetidir "
                    f"(iş sıfırı {', '.join(WCS_SINUMERIK)})"
                )
            self.baslik = b
            return
        if isinstance(b, Comment):
            self.emit([f"; {b.text}"])
            return
        if self.baslik is not None:
            self.start(self.baslik)
            self.baslik = None
        if isinstance(b, ToolChange):
            self.emit([f"T{b.tool}", self.d.tool_change])
            self.emit(["D1"])  # takımın 1. kesici ağzı: boy ve yarıçap ofseti (G43 yok)
        elif isinstance(b, MachineZ):
            raise CamError(
                "Sinumerik: makine koordinatında takım değişim Z'si (tool_change_z) SPEC 31'de tanımlı değil"
            )
        elif isinstance(b, Cycle):
            self.cycle(b)
        elif isinstance(b, CycleEnd) and self.d.canned_cycles:
            self.emit(["MCALL"])  # modal çağrı kapanır; takım RTP'de, hareket tipi G0 kalır
            self.z = self.rtp
        elif isinstance(b, RigidTap) and self.d.rigid_tap == "g84":
            pass  # CYCLE84 rijit kılavuzdur; M29 yok
        elif isinstance(b, (ToolLength, CycleEnd, RigidTap, Dwell)):
            raise CamError(f"Sinumerik: {type(b).__name__} bloğu yazılamaz (SPEC 31: kanonik açılım)")
        else:
            if isinstance(b, (Rapid, Linear, Arc)) and b.z is not None:
                self.z = b.z
            elif isinstance(b, Spindle):
                self.rpm = b.rpm
            super().block(b)


def format_sinumerik(blocks: list[Block], dialect: Dialect = SINUMERIK, rfp: float | None = None) -> str:
    """Blok listesi → Sinumerik program metni ('\\n' ile biten). `rfp`: çevrimlerin malzeme üstü (AT4)."""
    f = _SinumerikFormatter(dialect)
    f.rfp = rfp
    for b in blocks:
        f.block(b)
    return "\n".join(f.lines) + "\n"
