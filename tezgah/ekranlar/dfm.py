"""
SPEC 61 K11 — DFM denetimi ucu: `GET /api/ekran/model/dfm`.

Sekme değil (uçsuz router, tuşsuz): uç `kur(app)` ile uygulamaya doğrudan bağlanır; model ekranının
dosyasına dokunmadan model bölümünü `paylasilan_bolum("model")` ile okur ve `tezgah.modelleme.insa` ile
katıyı kurar, `atolye.dfm.denetle` ile denetler.

Yanıt: {"bulgular": [Bulgu alanları], "tamam": bool, "sure_s": float, "uyarilar": [metin]}.
Her bulguda `yuzler` (Part yüz indisleri) var; model ekranı `GET /api/ekran/model/yuz/{index}` ile vurgular.
Takım kütüphanesi: Tezgah'ta seçili kütüphane yoksa repodaki örnek (`examples/takim_kutuphanesi.json`) ve
"örnek kütüphaneyle denetlendi" uyarısı (SPEC 61 Karar 2). Katı yoksa 422; katı var ama sonraki bir adım
hatalıysa hatadan önceki katı denetlenir ve bu "uyarilar"da yazar.

Süre (SPEC 61 §8, Karar 1): varsayılan çağrı 1 s bütçelidir, aşılırsa "tamam": false ve kısmi bulgular döner.
Ekran o zaman `?tam=true` ile bütçesiz denetimi ister ve gelene kadar "denetleniyor" gösterir.
"""

from __future__ import annotations

from dataclasses import asdict
from pathlib import Path

from fastapi import FastAPI

from cam.library import load_library
from tezgah.ekranlar import Ekran, paylasilan_bolum

AD = "dfm"
YOL = "/api/ekran/model/dfm"
ORNEK_KUTUPHANE = Path(__file__).resolve().parents[2] / "examples" / "takim_kutuphanesi.json"
ORNEK_UYARI = "örnek kütüphaneyle denetlendi"
BUTCE_S = 1.0  # s, canlı denetim (SPEC 61 §8)


def model_dfm(tam: bool = False) -> dict:
    """Güncel modelin DFM raporu (SPEC 61 K11). Katı yoksa GeometryError → 422. tam: süre bütçesi yok."""
    # build123d'yi yükleyenler: açılış beklemesin
    from atolye.dfm import denetle
    from geometry.part import GeometryError
    from tezgah.modelleme import insa

    p, r = insa(paylasilan_bolum("model"))
    neden = "" if r.hata is None else f"{r.hata.kimlik}: {r.hata.hata}"
    if p is None:
        raise GeometryError("Modelde denetlenecek katı yok" + (f" ({neden})" if neden else ""))
    # Tezgah'ta henüz seçili kütüphane yok → örnek kütüphane (Karar 2)
    rapor = denetle(p, load_library(ORNEK_KUTUPHANE), butce_s=None if tam else BUTCE_S)
    uyarilar = [ORNEK_UYARI]
    if neden:
        uyarilar.append(f"model kurulamadı, yalnız hatadan önceki katı denetlendi ({neden})")
    return {
        "bulgular": [asdict(b) for b in rapor.bulgular],
        "tamam": rapor.tamam,
        "sure_s": rapor.sure_s,
        "uyarilar": uyarilar,
    }


def kur(app: FastAPI) -> None:
    """`GET /api/ekran/model/dfm` ucunu uygulamaya bağlar."""
    app.add_api_route(YOL, model_dfm, methods=["GET"])


EKRAN = Ekran(ad=AD, baslik="DFM denetimi", sira=71, bagimli=("model",), kur=kur)
