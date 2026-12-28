"""
Dilden bağımsız G-code blokları (SPEC 30): `plan()` üretir, biçimleyici (`format`) yazar.

Bloklar yuvarlanmış değerleri taşır: yazılacak sayının ta kendisi. Modal bastırma `plan()`'dadır:
eksen veya ilerleme alanı `None` ise "değişmedi, yazma" demektir. Biçimleyici karar vermez, yalnız yazar.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from cam.model import CamError


@dataclass(frozen=True)
class Start:
    """Program başı: program numarası ve iş sıfırı kodu (G54..G59)."""

    program_no: int
    wcs: str = "G54"


@dataclass(frozen=True)
class Comment:
    """Yorum satırı; metin ASCII ve büyük harf (SPEC 30, `post` yorumları)."""

    text: str


@dataclass(frozen=True)
class ToolChange:
    """Takım değişimi; `first` programın ilk takımı mı (GRBL'de ilk takımda M0 yazılmaz)."""

    tool: int
    first: bool


@dataclass(frozen=True)
class ToolLength:
    """Takım boyu telafisi: GRBL `G43.1 Z<delta>` (Fanuc/Haas'ta G43 H, `Rapid.g43_h` ile)."""

    tool: int
    delta: float


@dataclass(frozen=True)
class Spindle:
    """İş mili: `rpm` (tam sayı) ile saat yönü dönüş (M3); `None` → dur (M5)."""

    rpm: int | None


@dataclass(frozen=True)
class Coolant:
    """Soğutma (SPEC AT3): `kod` "M8" (sıvı) veya "M7" (sis) → aç; `None` → kapat (M9).

    Plan, her iş mili başlatmasından hemen sonra açar; her `Spindle(None)`'dan ve program sonundan hemen
    önce kapatır. Bütün lehçeler aynı kelimeyi yazar."""

    kod: str | None


SOGUTMA_KODLARI = ("M7", "M8")


def sogutma_kodu(coolant: str | None, grbl: bool = False) -> str | None:
    """`post(..., coolant=...)` değerinin denetimi: None, "M7" veya "M8"; aksi CamError.

    GRBL'de M7 (sis) varsayılan derlemede kapalıdır (`ENABLE_M7`) ve profil bunu bildiremez → CamError."""
    if coolant is None:
        return None
    if not isinstance(coolant, str) or coolant not in SOGUTMA_KODLARI:
        raise CamError(f"Soğutma kodu {coolant!r} geçersiz; 'M8' (sıvı), 'M7' (sis) veya None olmalı")
    if grbl and coolant == "M7":
        raise CamError("GRBL: M7 (sis soğutma) varsayılan GRBL derlemesinde yok; 'M8' kullanın")
    return coolant


@dataclass(frozen=True)
class MachineZ:
    """Makine koordinatında Z'ye hızlı gidiş (`G53 G0 Z<z>`); sonra iş koordinatında Z bilinmez."""

    z: float


@dataclass(frozen=True)
class Doner:
    """Döner eksen sözcüğü (SPEC 51): ad (A/B/C), açı [derece]; `sonsuz` → sınırsız (modulo) eksen."""

    ad: str
    aci: float
    sonsuz: bool = False


@dataclass(frozen=True)
class Rapid:
    """G0. Eksen `None` → değişmedi. `g43_h` verilirse satır `G0 G43 X Y Z H<n>` (Fanuc/Haas).

    `rot`, `vec`: 5 eksen (SPEC 51) döner eksen değerleri ve takım yönü; 3 eksen planında boştur."""

    x: float | None
    y: float | None
    z: float | None
    g43_h: int | None = None
    rot: tuple[Doner, ...] = ()
    vec: tuple[float, float, float] | None = None


@dataclass(frozen=True)
class Linear:
    """G1. Eksen veya `F` `None` → değişmedi. `rot`, `vec`: `Rapid`'teki gibi (SPEC 51)."""

    x: float | None
    y: float | None
    z: float | None
    F: float | None
    rot: tuple[Doner, ...] = ()
    vec: tuple[float, float, float] | None = None


@dataclass(frozen=True)
class Arc:
    """G2 (`ccw=False`) / G3 (`ccw=True`); `i`, `j` başlangıca göre bağıl merkez, her zaman yazılır.

    `end`: yuvarlanmamış model bitişi (SPEC 31): bitişi yazılmayan, açıyla tanımlanan helis (Heidenhain
    `CP IPA`) okunan bitişi bu noktaya yakın tutmak için kullanır. ISO biçimleyici kullanmaz; blok
    eşitliğine katılmaz (yazılan metni belirlemez)."""

    x: float | None
    y: float | None
    z: float | None
    i: float
    j: float
    ccw: bool
    F: float | None
    end: tuple[float, float, float] | None = field(default=None, compare=False)


@dataclass(frozen=True)
class Cycle:
    """Delik çevrimi satırı (G81/G82/G83/G84, G98/G99). `first` → çevrimin ilk satırı (Z R Q P F yazılır).

    `p`: G82 dipte bekleme [s] (SPEC 04b); biçimleyici dile göre ms (Fanuc) veya s (Haas) yazar.
    `pitch`: yalnız G84 ilk satırında, takımın hatvesi (AT4)."""

    kind: str
    retract: str
    x: float | None
    y: float | None
    z: float | None
    r: float | None
    q: float | None
    F: float | None
    first: bool
    p: float | None = None
    pitch: float | None = None  # G84 diş hatvesi [mm] (AT4: Sinumerik CYCLE84 PIT); ISO biçimleyici kullanmaz


@dataclass(frozen=True)
class RigidTap:
    """Rijit kılavuz modu (SPEC 04b): Fanuc `M29 S<rpm>`; Haas'ta satır yok (G84 doğrudan rijit)."""

    rpm: int


@dataclass(frozen=True)
class Dwell:
    """Bekleme [s] (açılmış G82, SPEC 04b): GRBL `G4 P<s>`."""

    seconds: float


@dataclass(frozen=True)
class CycleEnd:
    """G80."""


@dataclass(frozen=True)
class End:
    """Program sonu (dilin son satırları)."""


# ---------------------------------------------------------------- 5 eksen blokları (SPEC 51)


@dataclass(frozen=True)
class Retract:
    """Döner eksen hareketinden önce makinede geri çekme. `z`: makine Z'si; `None` → profil Z kursunu
    vermiyor: konum uydurulmaz, program durur (M0) ve operatör takımı uzaklaştırır."""

    z: float | None


@dataclass(frozen=True)
class Rotary:
    """Döner eksenleri konumlama (TCP ve döndürülmüş düzlem kapalıyken, takım geri çekilmişken)."""

    rot: tuple[Doner, ...]


@dataclass(frozen=True)
class LengthOn:
    """Takım boyu telafisini yeniden aç (geri çekme kapatmıştı)."""


@dataclass(frozen=True)
class Swivel:
    """Döndürülmüş iş düzlemi: yerel sıfır ve dile göre üç açı (`swivel_angles` sırasında).

    `yon`: seçilen döner eksen çözümü. Heidenhain'de ana eksenin işareti (SEQ), Sinumerik'te iki çözümden
    küçük (−1) / büyük (+1) olanı (`_DIR`)."""

    origin: tuple[float, float, float]
    angles: tuple[float, float, float]
    yon: int
    data: str = ""


@dataclass(frozen=True)
class SwivelReset:
    """Döndürülmüş düzlemi kapat."""


@dataclass(frozen=True)
class TcpOn:
    """Takım ucu kontrolünü aç: `kind` profildeki `tcp`, `vector` → yön vektörü biçimi."""

    kind: str
    vector: bool
    tool: int


@dataclass(frozen=True)
class TcpOff:
    """Takım ucu kontrolünü kapat."""

    kind: str


@dataclass(frozen=True)
class FeedMode:
    """İlerleme kipi: `inverse` → G93 (ters zaman, 1/dk), değilse G94 (mm/dk)."""

    inverse: bool


Block = (
    Start
    | Comment
    | ToolChange
    | ToolLength
    | Spindle
    | Coolant
    | MachineZ
    | Rapid
    | Linear
    | Arc
    | RigidTap
    | Dwell
    | Cycle
    | CycleEnd
    | End
    | Retract
    | Rotary
    | LengthOn
    | Swivel
    | SwivelReset
    | TcpOn
    | TcpOff
    | FeedMode
)
