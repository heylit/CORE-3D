"""SPEC 64 K6 — gerçek `atolye.dnc.gonder` çağrısından sonra iş emri `gonderildi` olur.

`test_is_emri.py::test_gonderim` gönderim kaydını elle yazar; burada kayıt SPEC 63'ün kendisinden gelir.

Beklentilerin kaynağı:
- SPEC 64 §2: "`gonderildi`: SPEC 63 `gonder` bu iş emrinin programını yazdı"; K6: `gonderimler` listesinde
  `mes_id`'li kayıt. Kontrolöre göre ayrım yoktur, sonuç her profilde aynı olmalıdır.
- SPEC 63 §2: gönderilen dosya kontrolör biçimindedir (CRLF, `%`, Heidenhain PGM adı = dosya adı); K6:
  kayıttaki `program.ozet` yazılan DOSYANIN sha256'sıdır. MES'in çektiği program ise SPEC 64 K4 gereği `post`
  çıktısıdır. İki metin aynı olmak zorunda değildir; eşleşme buna rağmen kurulmalıdır.
- SPEC 64 Karar 4: programda `MES <mes_id> REV <revizyon>` satırı vardır (iş emri başına ayrı program).

Uydurma iş tek takımlı konturdur (SPEC 04 altın yolu): `gonder` yalnız `Toolpath` alır, delme çevrimi içermez.
Eşleşmenin NASIL kurulacağı sınanmaz; testler yalnız dosyaya, kayda ve HTTP yanıtlarına bakar.
"""

from __future__ import annotations

from dataclasses import replace
from hashlib import sha256
from pathlib import Path

import pytest

pytest.importorskip("pydantic")  # [web]: fastapi + pydantic
pytest.importorskip("atolye.dnc")  # K6: SPEC 63 yoksa atlanır

from atolye.dnc import Gonderim, gonder, kayitlari_oku
from cam.model import CamError
from cam.post import builtin_machines
from tests.tezgah.mes.ortak import (
    API,
    DEPO,
    HAAS_M,
    HEI_M,
    KAYIT,
    SIN_M,
    beklenen_post,
    govde,
    ornek_tanim,
    sha,
)
from tezgah import depo as is_deposu
from tezgah.mes import depo as mdepo

FANUC_M = "ORNEK-FANUC-DIK"
PROFILLER = [SIN_M, HAAS_M, FANUC_M, HEI_M]
KONTUR_ISI = "mes-kontur"
ZAMAN1 = "2026-10-18T12:00:00Z"
ZAMAN2 = "2026-10-18T12:05:00Z"
TEMIZ = [{"kimlik": "sim_carpisma", "baslik": "Çarpışma", "durum": "tamam", "aciklama": ""}]


def _tanim():
    tam = ornek_tanim()
    return replace(tam, ad=KONTUR_ISI, islemler=tam.islemler[:1])


@pytest.fixture
def c(istemci):
    """Tezgah istemcisi; depoda yalnız konturlu uydurma iş de var (`ornek_is` sonunda depo sıfırlanır)."""
    is_deposu.kaydet(KONTUR_ISI, _tanim())
    return istemci


@pytest.fixture
def hedef(calisma) -> Path:
    h = calisma / "tezgah-klasoru"
    h.mkdir()
    return h


def _durum(c, mid: str) -> dict:
    r = c.get(f"{API}/is-emirleri/{mid}")
    assert r.status_code == 200, r.text
    return r.json()


def _hazir(c, mid: str, profil: str, rev: int = 1) -> str:
    """İş emrini `hazir` yapar; MES'in çektiği program metnini döndürür."""
    r = c.put(f"{API}/is-emirleri/{mid}", json=govde(mes_id=mid, revizyon=rev, tezgah=profil))
    assert r.status_code == 200, r.text
    d = mdepo.yukle(DEPO)
    mdepo.bagla(d, mid, KONTUR_ISI)
    mdepo.hazirla(d, mid)
    assert _durum(c, mid)["durum"] == "hazir"
    return _program(c, mid)


def _program(c, mid: str) -> str:
    r = c.get(f"{API}/is-emirleri/{mid}/program")
    assert r.status_code == 200, r.text
    return r.content.decode("utf-8")


def _gonder(metin: str, profil: str, hedef: Path, zaman: str = ZAMAN1, ad: str | None = None) -> Gonderim:
    """Gerçek SPEC 63 gönderimi; kayıt dosyası varsayılan yolda (yerel_parcalar/gonderim-kaydi.jsonl)."""
    return gonder(
        metin,
        builtin_machines()[profil],
        [i.op for i in _tanim().islemler],
        TEMIZ,
        hedef=hedef,
        operator="op1",
        zaman=zaman,
        program_no=1,
        ad=ad,
    )


def _gonderimler(c) -> list[dict]:
    r = c.get(f"{API}/gonderimler")
    assert r.status_code == 200, r.text
    return r.json()


# ------------------------------------------------------------------ hazir → gonderildi


@pytest.mark.parametrize("profil", PROFILLER)
def test_gonder_sonrasi_gonderildi(c, hedef, profil):
    """K6: `gonder` → `gonderildi`, `gonderimler`'de mes_id'li kayıt; dondurulmuş program değişmez."""
    mid = "IE-6101"
    metin = _hazir(c, mid, profil)
    once = _durum(c, mid)
    g = _gonder(metin, profil, hedef)
    assert g.sonuc == "yazildi"
    # SPEC 63 K6: kayıttaki özet yazılan dosyanındır (eşleşme bunu bozarak kurulamaz)
    assert sha256(g.yol.read_bytes()).hexdigest() in kayitlari_oku(KAYIT)[0]["program"]["ozet"]

    J = _durum(c, mid)
    assert J["durum"] == "gonderildi"
    assert J["degisiklik"] > once["degisiklik"]  # §4: her durum değişikliği numara alır
    assert J["ciktilar"] == once["ciktilar"]
    assert [(k["sira"], k["mes_id"], k["sonuc"]) for k in _gonderimler(c)] == [(1, mid, "yazildi")]
    # gonderildi'de program hâlâ aynı baytlarla verilir (§3)
    r = c.get(f"{API}/is-emirleri/{mid}/program")
    assert r.content.decode("utf-8") == metin
    assert r.headers["x-sha256"] == sha(metin)


@pytest.mark.parametrize("profil", [SIN_M, HEI_M])
def test_ozel_dosya_adiyla(c, hedef, profil):
    """Dosya adı çağıranın verdiği adken de geçiş olur (Heidenhain'de PGM adı bu ada çevrilir, SPEC 63 §2)."""
    mid = "IE-6102"
    g = _gonder(_hazir(c, mid, profil), profil, hedef, ad="CEP_1")
    assert g.yol.stem == "CEP_1"
    assert _durum(c, mid)["durum"] == "gonderildi"
    assert [k["mes_id"] for k in _gonderimler(c)] == [mid]


@pytest.mark.parametrize("profil", PROFILLER)
def test_ayni_dosya_ikinci_gonderim(c, hedef, profil):
    """Aynı program ikinci kez (`ayni`): iki kayıt da iş emrine bağlı, durum numarası yeniden artmaz."""
    mid = "IE-6103"
    metin = _hazir(c, mid, profil)
    _gonder(metin, profil, hedef)
    ilk = _durum(c, mid)
    assert ilk["durum"] == "gonderildi"
    assert _gonder(metin, profil, hedef, zaman=ZAMAN2).sonuc == "ayni"
    assert _durum(c, mid) == ilk
    assert [(k["mes_id"], k["sonuc"]) for k in _gonderimler(c)] == [(mid, "yazildi"), (mid, "ayni")]


# ------------------------------------------------------------------ yanlış eşleşme olmamalı


@pytest.mark.parametrize("profil", PROFILLER)
def test_yalniz_gonderilen_is_emri(c, hedef, profil):
    """Aynı işe bağlı iki iş emri: yalnız programı gönderilen `gonderildi` olur (Karar 4: program ayrı)."""
    metin = _hazir(c, "IE-6201", profil)
    _hazir(c, "IE-6202", profil)
    _gonder(metin, profil, hedef)
    assert _durum(c, "IE-6202")["durum"] == "hazir"
    assert _durum(c, "IE-6201")["durum"] == "gonderildi"
    assert [k["mes_id"] for k in _gonderimler(c)] == ["IE-6201"]


@pytest.mark.parametrize("profil", PROFILLER)
def test_is_emrine_ait_olmayan_program(c, hedef, profil):
    """MES satırı olmayan aynı yol gönderilirse iş emri `hazir` kalır, kaydın `mes_id`'si null."""
    mid = "IE-6203"
    _hazir(c, mid, profil)
    _gonder(beklenen_post(_tanim(), profil), profil, hedef)
    assert _durum(c, mid)["durum"] == "hazir"
    assert [k["mes_id"] for k in _gonderimler(c)] == [None]


@pytest.mark.parametrize("profil", PROFILLER)
def test_eski_revizyonun_programi(c, hedef, profil):
    """Rev 1 programı gönderilirse `hazir` rev 2 `gonderildi` olmaz (§2: 'bu iş emrinin programı')."""
    mid = "IE-6204"
    eski = _hazir(c, mid, profil, rev=1)
    _hazir(c, mid, profil, rev=2)
    _gonder(eski, profil, hedef)
    J = _durum(c, mid)
    assert (J["is_emri"]["revizyon"], J["durum"]) == (2, "hazir")


@pytest.mark.parametrize("profil", PROFILLER)
def test_reddedilen_gonderim(c, hedef, profil):
    """SPEC 63 §3 ezme koruması gönderimi reddederse kayıt yazılmaz, iş emri `hazir` kalır."""
    mid = "IE-6205"
    metin = _hazir(c, mid, profil)
    _gonder(beklenen_post(_tanim(), profil), profil, hedef)  # aynı dosya adı, farklı içerik
    with pytest.raises(CamError):
        _gonder(metin, profil, hedef, zaman=ZAMAN2)
    assert len(_gonderimler(c)) == 1
    assert _durum(c, mid)["durum"] == "hazir"
