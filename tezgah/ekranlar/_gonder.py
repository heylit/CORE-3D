"""
SPEC 63 K8 — freze ekranının gönderme uçları: işin G-code'unu tezgâhın okuduğu klasöre yazar (atolye.dnc).

Uçlar (/api/ekran/freze altında):
    GET  /gonder/hedefler         → {"sema", "tezgahlar": [Hedef], "kontrolorler": [Sablon]}
    POST /gonder/hedef            gövde YeniHedef → Hedef; profil dosyasını da yazar (hep doğrulanmamış)
    POST /gonder/hedef/sil        gövde {"ad"} → {"sema"}; yalnız tanımı siler, klasöre dokunmaz
    GET  /gonder/kayitlar         → {"sema", "kayitlar": [son 10 gönderim, yeniden eskiye]}
    GET  /{ad}/gonder/onizle      ?tezgah=&program_no=&dosya_adi= → Onizleme; hiçbir şey yazmaz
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

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from atolye import dnc
from cam.model import CamError, MachineProfile, Toolpath
from cam.post import builtin_machines, dialect_for, load_machine, post, save_machine
from tezgah import SEMA, depo, kopru

router = APIRouter()

HEDEFLER = Path("yerel_parcalar/dnc-hedefleri.json")
PROFILLER = Path("yerel_parcalar/tezgah-profilleri")
KAYIT = Path("yerel_parcalar/gonderim-kaydi.jsonl")
AD_DESENI = r"[A-Z0-9][A-Z0-9_-]{0,31}"  # profil adı kuralı (cam.model); program yorumuna da girer
_kilit = threading.Lock()


class Gonder(BaseModel):
    tezgah: str
    operator: str
    program_no: int
    zaman: str | None = None  # "YYYY-AA-GGTSS:DD:SSZ"; None → UTC şimdi
    ad: str | None = None  # uzantısız dosya adı; None → kontrolörün varsayılanı
    ezme: bool = False
    gerekce: str = ""
    ozet: str | None = None  # önizlenen dosyanın sha256'sı; verilirse yazılacak dosya aynı olmalı


class YeniHedef(BaseModel):
    ad: str
    kontrolor: str
    klasor: str
    rpm_max: float
    feed_max: float
    tool_slots: int | None = None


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
            "Eksen kursları denetlenmedi: takım boyları ve iş sıfırı tanımlı değil. "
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


@router.get("/gonder/hedefler")
def hedefler() -> dict:
    sablon = [
        {"kontrolor": k, "rpm_max": m.rpm_max, "feed_max": m.feed_max, "tool_slots": m.tool_slots}
        for k, m in sorted(_sablonlar().items())
    ]
    return {"sema": SEMA, "tezgahlar": [_hedef_json(ad) for ad in _hedefleri_oku()], "kontrolorler": sablon}


@router.post("/gonder/hedef")
def hedef_ekle(h: YeniHedef) -> dict:
    """Yeni tezgâh: hazır profilden girilen sınırlarla profil yazar ve hedefi ekler.

    Eksen kursu bilerek boştur: denetimi, işin takımlarında ölçü boyu ve makinede iş sıfırı ister; Tezgah
    işlerinde bunlar yok. Ekran denetlenmeyenleri `_eksikler` ile söyler.
    Profil her zaman verified=False'tur."""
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
    m = replace(
        sablon,
        name=ad,
        x=None,
        y=None,
        z=None,
        tool_change_z=None,  # makine Z'si, Z kursu olmadan denetlenemez (cam.model)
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
    return {"sema": SEMA, "kayitlar": dnc.kayitlari_oku(KAYIT)[:-11:-1]}


# ---------------------------------------------------------------- önizleme ve gönderim


def _grbl_boylari(m: MachineProfile, ops: list) -> None:
    """GRBL'de takım boyu tablosu yoktur. Boyu bilinmeyen birden çok takımla program, ilk takımdan sonra
    boy farkı kadar yanlış Z'de keser; `post` bilinmeyen boyları birbirine eşit saydığı için burada durur."""
    boy = {op.tool.id: op.tool.gauge_length for op in ops}
    if m.controller == "grbl" and len(boy) > 1 and None in boy.values():
        raise CamError(
            f"GRBL: işte {len(boy)} takım var ama boyları tanımlı değil. Boy telafisi yazılamadığı için "
            "ikinci takımdan sonra Z yanlış olurdu; program gönderilmez."
        )


def _hazirla(ad: str, m: MachineProfile, program_no: int) -> Callable[..., dnc.Gonderim]:
    """`ad` işinin programını `m` diliyle üretir; dönen fonksiyon onu `dnc.gonder` ile bir klasöre yazar."""
    if not depo.var_mi(ad):
        raise HTTPException(404, f"Bilinmeyen iş: {ad!r}")
    tanim = depo.al(ad)
    ops = [i.op for i in tanim.islemler]
    _grbl_boylari(m, ops)
    metin = post(ops, m, setup=tanim.kurulum, program_no=program_no, safe_z=tanim.safe_z)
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


@router.get("/{ad}/gonder/onizle")
def onizle(ad: str, tezgah: str, program_no: int, dosya_adi: str | None = None) -> dict:
    """Bütün ön koşulları denetler ve yazılacak dosyayı gösterir; hedef klasöre ve kayda dokunmaz."""
    klasor, m = _hedef(tezgah)
    dosya, b, uyarilar = _prova(_hazirla(ad, m, program_no), dosya_adi)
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
    yaz = _hazirla(ad, m, g.program_no)
    if g.ozet is not None and hashlib.sha256(_prova(yaz, g.ad)[1]).hexdigest() != g.ozet:
        raise CamError("Program önizlemeden sonra değişti; dosya yazılmadı. Yeniden önizleyip onaylayın.")
    zaman = g.zaman if g.zaman is not None else datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    with _kilit:  # kayıt dosyasına satırlar sırayla eklenir
        s = yaz(klasor, KAYIT, operator=g.operator, zaman=zaman, ad=g.ad, ezme=g.ezme, gerekce=g.gerekce)
    return {"yol": str(s.yol), "sonuc": s.sonuc, "kayit": s.kayit}
