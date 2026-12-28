"""
SPEC 64 §3 — MES uçları: /api/mes/v1/... (A3'te sayfasız "mes" ekranının kur kancasıyla bağlanır).

Hatalar: bilinmeyen kayıt 404, durum çakışması 409, şema dışı gövde 422 (pydantic), çekirdek hataları 422
(kabuğun SPEC 24 işleyicisi; ücret dosyası yoksa sure / maliyet dahil), depo dosyası bozuk 503. Hiçbir uç
500 vermez.
"""

from __future__ import annotations

import hashlib
import importlib.metadata
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict
from pathlib import Path as Yol
from typing import Annotated

from fastapi import APIRouter, HTTPException, Path, Query
from fastapi.responses import HTMLResponse, PlainTextResponse

from core.model import ModelError
from malzeme.kutuphane import kutuphane
from tezgah.mes import depo
from tezgah.mes.sema import (
    MES_ID_DESENI,
    Durum,
    GonderimKaydi,
    IptalIstek,
    IsEmri,
    IsEmriDurumu,
    Maliyet,
    Saglik,
    Sure,
    Takim,
)

router = APIRouter(prefix="/api/mes/v1", tags=["mes"])

MesId = Annotated[str, Path(pattern=MES_ID_DESENI)]
ANLIK_GORUNTU = Yol(__file__).resolve().parents[2] / "docs" / "mes-openapi-v1.json"


def _guncel() -> depo.MesDepo:
    """Depo dosyasının güncel hâli; gönderim kaydı eşitlenmiş, hazir kayıtlar tazelenmiş."""
    d = depo.yukle(depo.DEPO_YOLU)
    depo.esitle(d, depo.GONDERIM_KAYDI)
    for mes_id in list(d.kayitlar):
        depo.tazele(d, mes_id)
    return d


def _surum() -> str:
    try:
        return importlib.metadata.version("3d-core")
    except importlib.metadata.PackageNotFoundError:
        return "kurulmamis"


@router.get("/saglik")
def saglik() -> Saglik:
    try:
        ozet = hashlib.sha256(ANLIK_GORUNTU.read_bytes()).hexdigest()
    except OSError as e:
        raise depo.MesBozuk(f"Şema anlık görüntüsü okunamıyor: {ANLIK_GORUNTU} ({e})") from None
    return Saglik(tezgah_surum=_surum(), sema_ozeti=ozet)


@router.put("/is-emirleri/{mes_id}")
def is_emri_koy(mes_id: MesId, e: IsEmri) -> IsEmriDurumu:
    """Oluşturur ya da yeni revizyon; eş-etkili. Yoldaki mes_id gövdedekiyle aynı olmalı (değilse 422)."""
    if e.mes_id != mes_id:
        raise HTTPException(422, f"Yoldaki mes_id {mes_id!r} gövdedekiyle ({e.mes_id!r}) aynı değil")
    with depo.kilit:
        return depo.koy(_guncel(), e)


@router.get("/is-emirleri")
def is_emirleri(durum: Durum | None = None, sonra: Annotated[int, Query(ge=0)] = 0) -> list[IsEmriDurumu]:
    with depo.kilit:
        L = depo.degisenler(_guncel(), sonra)
    return [k for k in L if durum is None or k.durum == durum]


@router.get("/is-emirleri/{mes_id}")
def is_emri(mes_id: MesId) -> IsEmriDurumu:
    with depo.kilit:
        return depo.al(_guncel(), mes_id)


@router.post("/is-emirleri/{mes_id}/iptal")
def is_emri_iptal(mes_id: MesId, istek: IptalIstek) -> IsEmriDurumu:
    with depo.kilit:
        return depo.iptal(_guncel(), mes_id, istek.gerekce)


@router.get("/is-emirleri/{mes_id}/program", response_class=PlainTextResponse)
def program(mes_id: MesId) -> PlainTextResponse:
    """Dondurulmuş NC programı (text/plain), başlık X-Sha256; yalnız hazir / gonderildi, değilse 409."""
    with depo.kilit:
        metin = depo.program_metni(_guncel(), mes_id)
    ozet = hashlib.sha256(metin.encode("utf-8")).hexdigest()
    return PlainTextResponse(metin, headers={"X-Sha256": ozet})


@router.get("/is-emirleri/{mes_id}/takimlar")
def takimlar(mes_id: MesId) -> list[Takim]:
    with depo.kilit:
        return depo.takim_listesi(_guncel(), mes_id)


def _hesap(mes_id: str) -> depo.MaliyetGirdisi:
    with depo.kilit:
        return depo.maliyet_girdisi(_guncel(), mes_id)


def _spec58():
    from atolye import maliyet  # build123d'yi yükler; açılış beklemesin

    return maliyet


@contextmanager
def _spec58_hatasi() -> Iterator[None]:
    """malzeme.model.ModelError çekirdeğinkinden ayrı sınıf; 422 işleyicisi yalnız çekirdeğinkini tanır."""
    try:
        yield
    except _spec58().ModelError as e:
        raise ModelError(str(e)) from e


# sure / maliyet: docstring yok, çünkü OpenAPI anlık görüntüsüne girer (docs/mes-openapi-v1.json, K1).
# Süre SPEC 58 §1, n = adet: maliyet(...).t_parca_s ile aynı toplam, ama fiyat ve saat ücreti gerektirmez.
@router.get("/is-emirleri/{mes_id}/sure")
def sure(mes_id: MesId) -> Sure:
    g = _hesap(mes_id)
    with _spec58_hatasi():
        varsayilan = _spec58().ucretleri_oku().varsayilan_sureler
    eksik = [ad for ad in ("yukle_s", "hazirlik_s") if ad not in varsayilan]
    if eksik:
        raise ModelError(f"Varsayılan süre yok: {_spec58().VARSAYILAN_YOL} → varsayilan_sureler.{eksik[0]}")
    B = len(g.foy.setups)
    t_isleme = float(sum(s.time for s in g.foy.setups))
    t_yukle, t_hazirlik = B * varsayilan["yukle_s"], B * varsayilan["hazirlik_s"]
    return Sure(
        t_isleme_s=t_isleme,
        t_yukle_s=t_yukle,
        t_hazirlik_s=t_hazirlik,
        t_parca_s=t_isleme + t_yukle + t_hazirlik / g.is_emri.adet,
    )


@router.get("/is-emirleri/{mes_id}/maliyet")
def maliyet(mes_id: MesId) -> Maliyet:
    g = _hesap(mes_id)
    if g.is_emri.malzeme_id is None:
        raise ModelError(f"İş emri {mes_id}: malzeme_id boş; maliyet için malzeme gerekli")
    with _spec58_hatasi():
        ucretler = _spec58().ucretleri_oku()
        malz = kutuphane().get(g.is_emri.malzeme_id)
        m = _spec58().maliyet(g.foy, [g.profil] * len(g.foy.setups), g.stok, malz, ucretler, g.is_emri.adet)
    return Maliyet.model_validate(asdict(m))


@router.get("/is-emirleri/{mes_id}/is-foyu.html", response_class=HTMLResponse)
def is_foyu(mes_id: MesId) -> HTMLResponse:
    with depo.kilit:
        return HTMLResponse(depo.foy_html(_guncel(), mes_id))


@router.get("/gonderimler")
def gonderimler(sonra: Annotated[int, Query(ge=0)] = 0) -> list[GonderimKaydi]:
    with depo.kilit:
        d = _guncel()
    kayitlar = depo.gonderim_kayitlari(depo.GONDERIM_KAYDI)
    sonuc = []
    for sira, r in enumerate(kayitlar, start=1):
        if sira > sonra:
            mes_id = depo.mes_id_bul(d, r)
            sonuc.append(GonderimKaydi.model_validate({**r, "sira": sira, "mes_id": mes_id}))
    return sonuc
