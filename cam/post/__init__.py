"""
Postprosesör katmanı (SPEC 30): tezgâh profili, tezgâh sınır denetimi, blok planı ve ISO biçimleyici.
SPEC 31 aynı planı Siemens Sinumerik ve Heidenhain Klartext'e biçimler (`format_sinumerik`,
`format_heidenhain`; okuyucular `read_sinumerik`, `read_heidenhain`). SPEC 51 5 eksen çıkışı: `post5`,
`swivel_angles`, `read_program5`.

- `post(ops, machine, ...)` = `check_machine` + `plan` + `format(..., dialect_for(machine))`; programın başına
  `(POST <AD> <DIL>)` ve doğrulanmamış profilde `(DOGRULANMAMIS PROFIL - ILK PARCADA KURU CALISTIRIN)`.
- `read_program(text, machine, tools)`: dile göre okuyucu; yorumlar ve `G53 G0 Z` yola yansımaz.
"""

from __future__ import annotations

from dataclasses import replace

from cam.gcode.cycles import DrillOp
from cam.gcode.dialect import FANUC, GRBL, Dialect
from cam.gcode.lathe import FANUC_TORNA, LatheDialect
from cam.gcode.reader import _read
from cam.model import AxisLimits, CamError, MachineProfile, Setup, Tool, Toolpath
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
    ToolLength,
    sogutma_kodu,
)
from cam.post.check import check_machine, check_safe_z, machine_extents
from cam.post.format_heidenhain import HEIDENHAIN, HEIDENHAIN_CEVRIM, format_heidenhain
from cam.post.format_iso import HAAS, _guvenli_z, format, plan
from cam.post.format_sinumerik import SINUMERIK, SINUMERIK_CEVRIM, format_sinumerik
from cam.post.lathe import check_lathe, post_lathe
from cam.post.machine import builtin_machines, load_machine, save_machine
from cam.post.multiaxis import post5, swivel_angles
from cam.post.read_heidenhain import read_heidenhain
from cam.post.read_multiaxis import read_program5
from cam.post.read_sinumerik import read_sinumerik

__all__ = [
    "HAAS",
    "HEIDENHAIN",
    "HEIDENHAIN_CEVRIM",
    "SINUMERIK",
    "SINUMERIK_CEVRIM",
    "Arc",
    "AxisLimits",
    "Block",
    "Comment",
    "Coolant",
    "Cycle",
    "CycleEnd",
    "End",
    "Linear",
    "MachineProfile",
    "MachineZ",
    "Rapid",
    "Spindle",
    "Start",
    "ToolChange",
    "ToolLength",
    "builtin_machines",
    "check_lathe",
    "check_machine",
    "dialect_for",
    "format",
    "format_heidenhain",
    "format_sinumerik",
    "load_machine",
    "machine_extents",
    "plan",
    "post",
    "post5",
    "post_lathe",
    "read_heidenhain",
    "read_program",
    "read_program5",
    "read_sinumerik",
    "save_machine",
    "swivel_angles",
]


UYARI = "DOGRULANMAMIS PROFIL - ILK PARCADA KURU CALISTIRIN"
DILLER = {"grbl": GRBL, "fanuc": FANUC, "haas": HAAS, "sinumerik": SINUMERIK, "heidenhain": HEIDENHAIN}


def dialect_for(machine: MachineProfile) -> Dialect | LatheDialect:
    """grbl → GRBL, fanuc → FANUC, haas → HAAS, sinumerik → SINUMERIK, heidenhain → HEIDENHAIN (SPEC 31);
    torna profili (kind = "lathe", SPEC 40 Ek E2) → FANUC_TORNA."""
    if machine.kind == "lathe":
        return FANUC_TORNA
    d = DILLER.get(machine.controller)
    if d is None:
        raise CamError(f"Tezgâh profili '{machine.name}': {machine.controller} dili henüz yok (SPEC 31)")
    return d


def _cevrimli(machine: MachineProfile) -> Dialect:
    """`post(cycles=True)` lehçesi: Sinumerik → `SINUMERIK_CEVRIM` (AT4), Heidenhain → `HEIDENHAIN_CEVRIM`
    (AT5); başka dilde CamError (ISO dilleri çevrimi zaten yazar, seçim yok)."""
    if machine.controller == "sinumerik":
        return SINUMERIK_CEVRIM
    if machine.controller == "heidenhain":
        return HEIDENHAIN_CEVRIM
    raise CamError(f"{machine.controller}: cycles=True yalnız Sinumerik (AT4) ve Heidenhain'de (AT5) geçerli")


def _ayni_boy(ops: list[Toolpath | DrillOp], machine: MachineProfile) -> None:
    """Ofsetsiz GRBL programında ölçü boyları (gauge_length) farklıysa CamError: ikinci takım
    ΔL kadar yanlış Z'de keserdi. Boyu bilinmeyen takım, boyu bilinenle aynı sayılmaz."""
    boylar = {op.tool.id: op.tool.gauge_length for op in ops}
    if len({None if L is None else round(L, machine.decimals) for L in boylar.values()}) > 1:
        liste = ", ".join(f"T{n}: {'bilinmiyor' if L is None else f'{L:g}'}" for n, L in boylar.items())
        raise CamError(
            f"Tezgâh profili '{machine.name}': takımların boyu farklı ({liste}); "
            "GRBL'de length_offsets (G43.1) verin"
        )


def post(
    ops: list[Toolpath | DrillOp],
    machine: MachineProfile,
    setup: Setup | None = None,
    program_no: int = 1,
    safe_z: float | None = None,
    stock_top: float | None = None,
    length_offsets: dict[int, float] | None = None,
    coolant: str | None = None,
    cycles: bool = False,
) -> str:
    """Denetim + plan + biçim. İş sıfırı kodu `setup.wcs.code` (yoksa G54); koordinat basamağı profilden.

    `length_offsets` (yalnız GRBL, SPEC 14): her takım değişiminden sonra `G43.1 Z<ΔL>`. GRBL'de takım boyu
    tablosu olmadığından, verilmezse bütün takımların ölçü boyu aynı olmalıdır.
    `cycles` (AT4, Sinumerik): True → delik op'ları `MCALL CYCLE81..84` ile (`SINUMERIK_CEVRIM`);
    RFP = `stock_top`, verilmezse kurulumun ham malzeme üstü. False → çıktı öncekiyle bayt bayt aynı.
    `coolant` (SPEC AT3): "M8" sıvı, "M7" sis (GRBL'de yok), `None` → soğutma yazılmaz (çıktı bayt bayt aynı).
    `cycles` (SPEC AT5, Heidenhain): True → `CYCL DEF 200 / 203 / 207` + `M99` (G82 ve kılavuz da);
    başka dillerde True → CamError.
    Önce bütün denetimler: ihlalde CamError, metin üretilmez."""
    if machine.kind == "lathe":
        raise CamError(f"Tezgâh profili '{machine.name}' torna profili; post_lathe kullanın")
    if length_offsets is not None and machine.controller != "grbl":
        raise CamError(f"{machine.controller}: length_offsets (G43.1 takım boyu) yalnız GRBL'de geçerli")
    coolant = sogutma_kodu(coolant, grbl=machine.controller == "grbl")
    check_machine(machine, ops, setup, program_no)
    if machine.controller == "grbl" and length_offsets is None:
        _ayni_boy(ops, machine)
    d = replace(_cevrimli(machine) if cycles else dialect_for(machine), decimals=machine.decimals)
    check_safe_z(machine, ops, setup, _guvenli_z(ops, d, safe_z, stock_top))
    blocks = plan(
        ops,
        d,
        program_no,
        safe_z,
        stock_top,
        tool_change_z=machine.tool_change_z,
        length_offsets=length_offsets,
        coolant=coolant,
    )
    wcs = "G54" if setup is None else setup.wcs.code
    yorum = [Comment(f"POST {machine.name} {machine.controller.upper()}")]
    if not machine.verified:
        yorum.append(Comment(UYARI))
    blocks = [Start(program_no, wcs), *yorum, *blocks[1:]]
    if machine.controller == "sinumerik":
        rfp = stock_top if stock_top is not None or setup is None else setup.stock.zmax
        return format_sinumerik(blocks, d, rfp)
    if machine.controller == "heidenhain":
        return format_heidenhain(blocks, machine.presets or {}, d, str(program_no))
    return format(blocks, d)


def read_program(
    text: str, machine: MachineProfile, tools: dict[int, Tool], arc_tol: float = 0.005
) -> list[Toolpath]:
    """Profilin diliyle okuma (yorumlar ve `G53 G0 Z` / `M91` yola yansımaz)."""
    if machine.controller == "sinumerik":
        return read_sinumerik(text, tools, arc_tol)
    if machine.controller == "heidenhain":
        return read_heidenhain(text, tools, arc_tol)
    return _read(text, tools, dialect_for(machine), arc_tol, machine_z=True)
