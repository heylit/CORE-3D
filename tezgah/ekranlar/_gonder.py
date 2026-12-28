"""
SPEC 63 K8 — freze ekranının gönderme uçları: işin G-code'unu tezgâhın okuduğu klasöre yazar (atolye.dnc).

Uçlar (/api/ekran/freze altında):
    GET  /gonder/hedefler         → {"sema", "tezgahlar": [Hedef], "kontrolorler": [Sablon]}
    POST /gonder/hedef            gövde YeniHedef → Hedef; profil dosyasını da yazar (hep doğrulanmamış)
    POST /gonder/hedef/sil        gövde {"ad"} → {"sema"}; yalnız tanımı siler, klasöre dokunmaz
    GET  /gonder/kayitlar         → {"sema", "kayitlar": [son 10 gönderim, yeniden eskiye]}
    GET  /{ad}/gonder/olcu        ?tezgah= → işin takımları ve bu tezgâhta girilmesi gereken ölçüler
    GET  /{ad}/gonder/onizle      ?tezgah=&program_no=&dosya_adi=&olcu=<Olcu JSON> → Onizleme; yazmaz
    POST /{ad}/gonder             gövde Gonder → {"yol", "sonuc", "kayit"}
Bilinmeyen iş → 404. Ön koşul, ezme koruması ve tanımsız tezgâh → 422, metin aynen.

Hedefler `yerel_parcalar/dnc-hedefleri.json`'dadır (çalışma klasörüne göreli, repoya girmez):
{"tezgahlar": {<ad>: {"klasor": yol, "profil": hazır profil adı ya da profil JSON yolu}}}.
Yalnız dosya yazılır; tezgâhla bağlantı kurulmaz (SPEC 63 karar 3).
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import threading
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ValidationError

from cam.model import AxisLimits, CamError, MachineProfile, Tool, ToolHolder, Toolpath
from cam.post import builtin_machines, dialect_for, load_machine, post, save_machine
from tezgah import SEMA, depo, kopru

if TYPE_CHECKING:
    from atolye import dnc

router = APIRouter()

HEDEFLER = Path("yerel_parcalar/dnc-hedefleri.json")
PROFILLER = Path("yerel_parcalar/tezgah-profilleri")
KAYIT = Path("yerel_parcalar/gonderim-kaydi.jsonl")
AD_DESENI = r"[A-Z0-9][A-Z0-9_-]{0,31}"  # profil adı kuralı (cam.model); program yorumuna da girer
_kilit = threading.Lock()


class Olcu(BaseModel):
    """Tezgâhta ölçülen değerler [mm]; yalnız o gönderimin programında kullanılır, işi değiştirmez.

    boylar: takım no → ölçü boyu (iş mili ölçü hattı → takım ucu; Fanuc'ta H tablosundaki boy)
    sifir : iş sıfırının makine koordinatı (tezgâhın G54 satırı); kursu tanımlı tezgâhta gerekir.
            GRBL'de Z, ilk takım takılıyken ölçülen değerdir: boy tablosu yoktur, ilk takım referanstır.
    """

    boylar: dict[int, float]
    sifir: tuple[float, float, float] | None = None


class Kurs(BaseModel):
    """Makine koordinatında eksen kursu [en az, en çok] mm; Z iş mili ölçü hattı için."""

    x: tuple[float, float]
    y: tuple[float, float]
    z: tuple[float, float]


class Gonder(BaseModel):
    tezgah: str
    operator: str
    program_no: int
    zaman: str | None = None  # "YYYY-AA-GGTSS:DD:SSZ"; None → UTC şimdi
    ad: str | None = None  # uzantısız dosya adı; None → kontrolörün varsayılanı
    ezme: bool = False
    gerekce: str = ""
    olcu: Olcu | None = None
    ozet: str | None = None  # önizlenen dosyanın sha256'sı; verilirse yazılacak dosya aynı olmalı


class YeniHedef(BaseModel):
    ad: str
    kontrolor: str
    klasor: str
    rpm_max: float
    feed_max: float
    tool_slots: int | None = None
    kurs: Kurs | None = None  # None → kurs denetlenmez
    tool_change_z: float | None = None  # takım değişiminden önce çekilinen makine Z'si (G53); kurs ister


class HedefAdi(BaseModel):
    ad: str


# ---------------------------------------------------------------- hedef tanımları


def _hedefleri_oku() -> dict[str, dict]:
    """Tezgâh adı → {"klasor", "profil"}; dosya yoksa boş, bozuksa CamError."""
    if not HEDEFLER.exists():
        return {}
    try:
        T = json.loads(HEDEFLER.read_text(encoding="utf-8"))["tezgahlar"]
        if not all(isinstance(h["klasor"], str) and isinstance(h["profil"], str) for h in T.values()):
            raise TypeError("klasor ve profil metin olmalı")
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        raise CamError(f"{HEDEFLER} okunamadı ({e!r}); dosya değiştirilmedi") from None
    return T


def _hedefleri_yaz(T: dict[str, dict]) -> None:
    HEDEFLER.parent.mkdir(parents=True, exist_ok=True)
    gecici = HEDEFLER.with_name(HEDEFLER.name + ".gecici")
    gecici.write_text(json.dumps({"tezgahlar": T}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(gecici, HEDEFLER)


def _hedef(ad: str) -> tuple[Path, MachineProfile]:
    """Tezgâhın (klasör, profil) çifti; tanımsız → CamError."""
    h = _hedefleri_oku().get(ad)
    if h is None:
        raise CamError(f"{HEDEFLER.name}'da {ad} yok")
    hazir = builtin_machines()
    return Path(h["klasor"]), hazir[h["profil"]] if h["profil"] in hazir else load_machine(h["profil"])


def _sablonlar() -> dict[str, MachineProfile]:
    """Kontrolör → o kontrolörün hazır freze profili (yeni tezgâhın başlangıç değerleri)."""
    return {m.controller: m for m in builtin_machines().values() if m.kind == "mill"}


def _eksikler(m: MachineProfile) -> list[str]:
    """Profilde sınır olmadığı için yapılamayan denetimler; ekran onaydan önce gösterir."""
    e = []
    if any(lim is None for lim in (m.x, m.y, m.z)):
        e.append(
            "Eksen kursları denetlenmedi: bu tezgâhın kursu tanımlı değil. "
            "Hareketlerin tezgâhın kursuna sığdığını siz doğrulayın."
        )
    if m.tool_change_z is None:
        e.append(
            "Takım değişiminden önce makine Z'sine çekilme satırı yazılmaz; takım güvenli Z'de kalır. "
            "Tezgâhın takım değişiminde kendisi çekildiğinden emin olun."
        )
    return e


def _hedef_json(ad: str) -> dict:
    """Ekrandaki tezgâh satırı; okunamayan tanım listeyi düşürmez, `hata`da görünür."""
    try:
        klasor, m = _hedef(ad)
    except CamError as e:
        return {"ad": ad, "hata": str(e)}
    return {
        "ad": ad,
        "hata": None if klasor.is_dir() else f"Hedef klasör yok ya da bağlı değil: {klasor}",
        "klasor": str(klasor),
        "kontrolor": m.controller,
        "dogrulanmis": bool(m.verified),
        "program_no": list(m.program_no_range),
        "eksikler": _eksikler(m),
    }


def _cekilebilir(m: MachineProfile) -> bool:
    """Dilin takım değişiminden önce makine Z'sine çekilme satırı var mı (hazır profilinde tanımlı mı)?"""
    return m.tool_change_z is not None


@router.get("/gonder/hedefler")
def hedefler() -> dict:
    sablon = [
        {
            "kontrolor": k,
            "rpm_max": m.rpm_max,
            "feed_max": m.feed_max,
            "tool_slots": m.tool_slots,
            "cekilme": _cekilebilir(m),
        }
        for k, m in sorted(_sablonlar().items())
    ]
    return {"sema": SEMA, "tezgahlar": [_hedef_json(ad) for ad in _hedefleri_oku()], "kontrolorler": sablon}


@router.post("/gonder/hedef")
def hedef_ekle(h: YeniHedef) -> dict:
    """Yeni tezgâh: hazır profilden girilen sınırlarla profil yazar ve hedefi ekler.

    Kurs verilirse her gönderimde takım boyu ve iş sıfırı istenir ve hareketler kursa göre denetlenir.
    Verilmezse ekran, yapılamayan denetimleri `_eksikler` ile söyler. Profil her zaman verified=False'tur."""
    ad = h.ad.strip().upper()
    if not re.fullmatch(AD_DESENI, ad, flags=re.ASCII):
        raise CamError(f"Tezgâh adı {h.ad!r}: yalnız İngilizce harf, rakam, - ve _ (en çok 32 karakter)")
    klasor = Path(h.klasor.strip()).expanduser()
    if not klasor.is_absolute():
        raise CamError(f"Hedef klasör tam yol olmalı (ör. E:\\ ya da /media/usb): {h.klasor!r}")
    if not klasor.is_dir():
        raise CamError(f"Hedef klasör yok ya da bağlı değil: {klasor}")
    sablon = _sablonlar().get(h.kontrolor)
    if sablon is None:
        raise CamError(f"Bilinmeyen kontrol ünitesi {h.kontrolor!r} ({sorted(_sablonlar())})")
    if h.tool_change_z is not None and not _cekilebilir(sablon):
        raise CamError(f"{h.kontrolor}: takım değişiminden önce makine Z'sine çekilme bu dilde yazılmıyor")
    kurs = {} if h.kurs is None else {e: AxisLimits(*getattr(h.kurs, e)) for e in "xyz"}
    m = replace(
        sablon,
        name=ad,
        x=kurs.get("x"),
        y=kurs.get("y"),
        z=kurs.get("z"),
        tool_change_z=h.tool_change_z,
        rpm_max=h.rpm_max,
        feed_max=h.feed_max,
        tool_slots=h.tool_slots,
        verified=False,
    )
    m.validate()
    with _kilit:
        T = _hedefleri_oku()
        if ad in T:
            raise CamError(f"{ad} adlı tezgâh zaten var; önce onu silin")
        PROFILLER.mkdir(parents=True, exist_ok=True)
        dosya = PROFILLER / f"tezgah-{ad}.json"
        save_machine(m, dosya)
        _hedefleri_yaz({**T, ad: {"klasor": str(klasor), "profil": dosya.as_posix()}})
    return _hedef_json(ad)


@router.post("/gonder/hedef/sil")
def hedef_sil(h: HedefAdi) -> dict:
    with _kilit:
        T = _hedefleri_oku()
        if h.ad not in T:
            raise CamError(f"{HEDEFLER.name}'da {h.ad} yok")
        _hedefleri_yaz({ad: v for ad, v in T.items() if ad != h.ad})
    return {"sema": SEMA}


@router.get("/gonder/kayitlar")
def kayitlar() -> dict:
    from atolye import dnc  # build123d'yi yükler; açılış beklemesin

    return {"sema": SEMA, "kayitlar": dnc.kayitlari_oku(KAYIT)[:-11:-1]}


# ---------------------------------------------------------------- önizleme ve gönderim


def _is(ad: str) -> kopru.IsTanimi:
    if not depo.var_mi(ad):
        raise HTTPException(404, f"Bilinmeyen iş: {ad!r}")
    return depo.al(ad)


def _takimlar(tanim: kopru.IsTanimi) -> dict[int, Tool]:
    """Takım no → takım, programdaki sırayla."""
    return {op.tool.id: op.tool for op in (i.op for i in tanim.islemler)}


def _gerekenler(m: MachineProfile, takimlar: dict[int, Tool]) -> tuple[bool, bool]:
    """(takım boyları, iş sıfırı) girilmeli mi? Kurs denetimi ikisini, çok takımlı GRBL boyları ister.

    GRBL'de takım boyu tablosu yoktur: boyu bilinmeyen birden çok takımla program, ilk takımdan sonra
    boy farkı kadar yanlış Z'de keser; `post` bilinmeyen boyları birbirine eşit sayar."""
    kurs = any(lim is not None for lim in (m.x, m.y, m.z))
    return kurs or (m.controller == "grbl" and len(takimlar) > 1), kurs


def _olculu_takim(t: Tool, L: float) -> Tool:
    """Ölçü boyu `L` olan takım. Tutucu yalnız boyu taşır; çarpışma işin kendi takımlarıyla denetlenir."""
    if not L > t.flute_length:
        raise CamError(f"T{t.id}: takım boyu {L:g} mm, kesici boydan ({t.flute_length:g} mm) uzun olmalı")
    g = L - t.flute_length
    return replace(
        t, holder=ToolHolder("OLCU", g, ((0.0, t.D / 2), (g, t.D / 2))), stickout=float(t.flute_length)
    )


def _olc(tanim: kopru.IsTanimi, m: MachineProfile, olcu: Olcu | None) -> tuple[list, object, dict | None]:
    """(op'lar, kurulum, GRBL boy farkları): girilen ölçüler kopyalara işlenir, iş değişmez."""
    ops, kurulum = [i.op for i in tanim.islemler], tanim.kurulum
    takimlar = _takimlar(tanim)
    boy_gerekli, sifir_gerekli = _gerekenler(m, takimlar)
    if olcu is None:
        if boy_gerekli:
            raise CamError(
                f"{m.name}: bu iş için her takımın boyunu"
                + (" ve iş sıfırının makine koordinatını girin" if sifir_gerekli else " girin (GRBL)")
            )
        return ops, kurulum, None
    if olcu.boylar.keys() != takimlar.keys():
        raise CamError(f"Takım boyları {sorted(takimlar)} için girilmeli, {sorted(olcu.boylar)} verildi")
    if sifir_gerekli and olcu.sifir is None:
        raise CamError(f"{m.name}: iş sıfırının makine koordinatını girin")
    yeni = {n: _olculu_takim(t, olcu.boylar[n]) for n, t in takimlar.items()}
    ops = [replace(op, tool=yeni[op.tool.id]) for op in ops]
    L_ref = olcu.boylar[next(iter(takimlar))]
    if olcu.sifir is not None:
        x, y, z = olcu.sifir
        # Wcs.origin boysuzdur (makine Z'si = z + origin + L); GRBL'deki G54 Z ilk takımın boyunu içerir.
        origin = (x, y, z - L_ref if m.controller == "grbl" else z)
        kurulum = replace(kurulum, wcs=replace(kurulum.wcs, origin=origin))
    fark = {n: L - L_ref for n, L in olcu.boylar.items()} if m.controller == "grbl" else None
    return ops, kurulum, fark


def _hazirla(ad: str, m: MachineProfile, program_no: int, olcu: Olcu | None) -> Callable[..., dnc.Gonderim]:
    """`ad` işinin programını `m` diliyle üretir; dönen fonksiyon onu `dnc.gonder` ile bir klasöre yazar."""
    from atolye import dnc

    tanim = _is(ad)
    ops, kurulum, fark = _olc(tanim, m, olcu)
    metin = post(ops, m, setup=kurulum, program_no=program_no, safe_z=tanim.safe_z, length_offsets=fark)
    # Ö2 programın her hareketini arar: delik işlemi, programı yazan lehçenin açılımıyla verilir.
    d = dialect_for(m)
    yollar = [op if isinstance(op, Toolpath) else op.to_toolpath(d) for op in ops]
    kontroller = kopru.kontroller(tanim)

    def yaz(hedef: Path, kayit_dosyasi: Path, **kw) -> dnc.Gonderim:
        return dnc.gonder(
            metin, m, yollar, kontroller, hedef, program_no=program_no, kayit_dosyasi=kayit_dosyasi, **kw
        )

    return yaz


def _prova(yaz: Callable[..., dnc.Gonderim], dosya_adi: str | None) -> tuple[str, bytes, list[str]]:
    """Gerçek gönderimi geçici klasöre yapar: (dosya adı, yazılacak baytlar, uyarılar). İz bırakmaz."""
    with tempfile.TemporaryDirectory(prefix="3dcore-onizleme-") as g:
        klasor = Path(g) / "hedef"
        klasor.mkdir()
        s = yaz(klasor, Path(g) / "kayit.jsonl", operator="-", zaman="2000-01-01T00:00:00Z", ad=dosya_adi)
        return s.yol.name, s.yol.read_bytes(), s.kayit["denetim"]["uyarilar"]


@router.get("/{ad}/gonder/olcu")
def olcu_iste(ad: str, tezgah: str) -> dict:
    """İşin takımları (program sırasıyla) ve bu tezgâha gönderirken hangi ölçülerin girileceği."""
    _, m = _hedef(tezgah)
    takimlar = _takimlar(_is(ad))
    boy, sifir = _gerekenler(m, takimlar)
    return {
        "sema": SEMA,
        "takimlar": [
            {"T": t.id, "ad": t.name, "kesici_boy": t.flute_length, "boy": t.gauge_length}
            for t in takimlar.values()
        ],
        "boy_gerekli": boy,
        "sifir_gerekli": sifir,
        "wcs": _is(ad).kurulum.wcs.code,
    }


def _olcu_coz(metin: str | None) -> Olcu | None:
    if metin is None:
        return None
    try:
        return Olcu.model_validate_json(metin)
    except ValidationError as e:
        raise CamError(f"Takım boyu / iş sıfırı okunamadı: {e.errors()[0]['msg']}") from None


@router.get("/{ad}/gonder/onizle")
def onizle(
    ad: str, tezgah: str, program_no: int, dosya_adi: str | None = None, olcu: str | None = None
) -> dict:
    """Bütün ön koşulları denetler ve yazılacak dosyayı gösterir; hedef klasöre ve kayda dokunmaz."""
    klasor, m = _hedef(tezgah)
    dosya, b, uyarilar = _prova(_hazirla(ad, m, program_no, _olcu_coz(olcu)), dosya_adi)
    if not klasor.is_dir():
        raise CamError(f"Hedef klasör yok ya da bağlı değil: {klasor}")
    yol = klasor / dosya
    return {
        "sema": SEMA,
        "yol": str(yol),
        "ozet": hashlib.sha256(b).hexdigest(),
        "metin": b.decode("ascii").replace("\r\n", "\n"),
        "hedefte": "yok" if not yol.exists() else "ayni" if yol.read_bytes() == b else "farkli",
        "uyarilar": uyarilar,
        "dogrulanmis": bool(m.verified),
        "eksikler": _eksikler(m),
    }


@router.post("/{ad}/gonder")
def gonder(ad: str, g: Gonder) -> dict:
    klasor, m = _hedef(g.tezgah)
    yaz = _hazirla(ad, m, g.program_no, g.olcu)
    if g.ozet is not None and hashlib.sha256(_prova(yaz, g.ad)[1]).hexdigest() != g.ozet:
        raise CamError("Program önizlemeden sonra değişti; dosya yazılmadı. Yeniden önizleyip onaylayın.")
    zaman = g.zaman if g.zaman is not None else datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    with _kilit:  # kayıt dosyasına satırlar sırayla eklenir
        s = yaz(klasor, KAYIT, operator=g.operator, zaman=zaman, ad=g.ad, ezme=g.ezme, gerekce=g.gerekce)
    return {"yol": str(s.yol), "sonuc": s.sonuc, "kayit": s.kayit}
