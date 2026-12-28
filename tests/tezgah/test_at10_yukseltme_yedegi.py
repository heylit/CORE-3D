"""SPEC AT10 — eski sürümlü proje Tezgah kabuğundan kaydedilirken yedek (B1 §4).

Testler yalnız SPEC AT10'dan, specs/37-ek-b1-proje-surumu.md §4'ten ve mevcut testlerden
(tests/fileio/test_proje_goc.py, tests/tezgah/test_kabuk.py) yazıldı; `Kabuk._yukle` gövdesi okunmadı.

Varsayımlar:
- Yedek adı B1 §4'e göre `<kök>.sema<D>-<8 onaltılık>[-N].3dc.yedek`; SPEC'teki "`<ad>.yedek`" bu adın
  kısaltması sayıldı. Testler `<kök>.sema1-` önekine ve `.3dc.yedek` sonekine bakar.
- Örnek dosya `tests/fileio/goc/deneme-sema1.3dc`'nin "deneme" bölümü yalnız test göç kaydıyla açılır
  (test_proje_goc.py `_deneme_kaydi`). Kabuk `fileio.proje.ac`'ı varsayılan kayıtla çağırdığı için testte
  `fileio.proje.ac` bu kayıtla sarılır (monkeypatch); kabuğun kendisi değiştirilmez.
- Kabuk ekransız (`Kabuk([])`) kurulur; sahipsiz "deneme" bölümü projede kalır.
"""

from __future__ import annotations

import copy
import hashlib
import os
import re
import shutil
from pathlib import Path

import pytest

pytest.importorskip("fastapi")

import fileio.proje as pj  # noqa: E402
from fileio.proje import Goc, GocKaydi, ProjeError  # noqa: E402
from tezgah.ekranlar import kabuk as kabuk_mod  # noqa: E402

KOK = Path(__file__).resolve().parents[2]
ORNEK = KOK / "tests" / "fileio" / "goc" / "deneme-sema1.3dc"

KIRMIZI = pytest.mark.xfail(
    strict=True, reason="AT10: Kabuk._yukle goc/kaynak_yol alanlarını taşımıyor, yedek alınmıyor"
)


def _deneme_kaydi() -> GocKaydi:
    k = GocKaydi()
    k.kaydet(Goc("deneme", 1, lambda b: {**copy.deepcopy(b), "sema": 2, "goc": "1-2"}, "deneme 1 → 2"))
    return k


@pytest.fixture
def deneme_goc(monkeypatch):
    """`fileio.proje.ac` deneme göç kaydıyla açsın (kabuk `pj.ac(yol)` çağırır)."""
    kayit = _deneme_kaydi()
    asil = pj.ac
    monkeypatch.setattr(pj, "ac", lambda yol, gocler=None: asil(yol, kayit))
    return kayit


def _sha(yol: Path) -> str:
    return hashlib.sha256(yol.read_bytes()).hexdigest()


def _yedekler(klasor: Path) -> list[str]:
    return sorted(a for a in os.listdir(klasor) if a.endswith(".yedek"))


def _eski_kopya(klasor: Path, ad: str = "x.3dc") -> Path:
    hedef = klasor / ad
    shutil.copyfile(ORNEK, hedef)
    return hedef


# ---------------------------------------------------------------------------
# Ön koşul: örnek dosya gerçekten eski sürümde (fileio düzeyi, kabuktan bağımsız)
# ---------------------------------------------------------------------------


def test_sample_is_old_version(deneme_goc):
    p = pj.ac(ORNEK)
    assert dict(p.goc).get("deneme") == (1, 2)


def test_fileio_level_backup_still_works(tmp_path, deneme_goc):
    """B1 §4 fileio düzeyinde sağlam: hata yalnız kabukta (bu test main'de de yeşil)."""
    f = _eski_kopya(tmp_path)
    ozgun = _sha(f)
    p = pj.ac(f)
    pj.kaydet(p, f)
    y = _yedekler(tmp_path)
    assert len(y) == 1
    assert hashlib.sha256((tmp_path / y[0]).read_bytes()).hexdigest() == ozgun


# ---------------------------------------------------------------------------
# K1 Eski sürümlü dosya kabukla açılıp aynı yola kaydedilince yedek oluşur
# ---------------------------------------------------------------------------


@KIRMIZI
def test_k1_shell_carries_migration_fields(tmp_path, deneme_goc):
    f = _eski_kopya(tmp_path)
    k = kabuk_mod.Kabuk([])
    k.ac(f)
    p = k.proje
    assert dict(p.goc).get("deneme") == (1, 2)
    assert p.kaynak_yol is not None and Path(p.kaynak_yol).resolve() == f.resolve()


@KIRMIZI
def test_k1_save_same_path_makes_backup(tmp_path, deneme_goc):
    f = _eski_kopya(tmp_path)
    ozgun = _sha(f)
    k = kabuk_mod.Kabuk([])
    k.ac(f)
    k.kaydet(f)
    y = _yedekler(tmp_path)
    assert len(y) == 1, y
    assert re.fullmatch(r"x\.sema1-[0-9a-f]{8}(-\d+)?\.3dc\.yedek", y[0]), y[0]
    assert hashlib.sha256((tmp_path / y[0]).read_bytes()).hexdigest() == ozgun
    # kaydedilen dosya artık göç edilmiş sürümde
    assert dict(pj.ac(f).goc) == {}


@KIRMIZI
def test_k1_save_without_path_uses_last_path_and_backs_up(tmp_path, deneme_goc):
    """`kaydet()` yolsuz çağrılınca son açılan yola yazar: bu da 'aynı yol' sayılır."""
    f = _eski_kopya(tmp_path)
    ozgun = _sha(f)
    k = kabuk_mod.Kabuk([])
    k.ac(f)
    k.kaydet()
    y = _yedekler(tmp_path)
    assert len(y) == 1, y
    assert hashlib.sha256((tmp_path / y[0]).read_bytes()).hexdigest() == ozgun


@KIRMIZI
def test_k1_rest_open_save_makes_backup(tmp_path, deneme_goc):
    from fastapi.testclient import TestClient

    from tezgah.sunucu import uygulama

    f = _eski_kopya(tmp_path)
    ozgun = _sha(f)
    c = TestClient(uygulama(dist=None, ekranlar=[kabuk_mod.EKRAN]))
    assert c.post("/api/proje/ac", json={"yol": str(f)}).status_code == 200
    assert c.post("/api/proje/kaydet", json={"yol": str(f)}).status_code == 200
    y = _yedekler(tmp_path)
    assert len(y) == 1, y
    assert hashlib.sha256((tmp_path / y[0]).read_bytes()).hexdigest() == ozgun


def test_k1_second_save_makes_no_new_backup(tmp_path, deneme_goc):
    """Kaydedilip kabukla yeniden açılan (artık güncel) proje aynı yola kaydedilince yeni yedek yok."""
    f = _eski_kopya(tmp_path)
    k = kabuk_mod.Kabuk([])
    k.ac(f)
    k.kaydet(f)
    once = _yedekler(tmp_path)
    k2 = kabuk_mod.Kabuk([])
    k2.ac(f)
    k2.kaydet(f)
    assert _yedekler(tmp_path) == once


# ---------------------------------------------------------------------------
# K2 Güncel sürümlü dosya açılıp kaydedilince yedek oluşmaz
# ---------------------------------------------------------------------------


def test_k2_current_version_no_backup(tmp_path, deneme_goc):
    g = tmp_path / "g.3dc"
    pj.kaydet(pj.ac(ORNEK), g)  # göç edilip yeni yola yazıldı: güncel sürüm
    assert _yedekler(tmp_path) == []
    k = kabuk_mod.Kabuk([])
    k.ac(g)
    assert dict(k.proje.goc) == {}
    k.kaydet(g)
    assert _yedekler(tmp_path) == []


def test_k2_bytes_opened_project_no_backup(tmp_path, deneme_goc):
    """Yolsuz açılan (bayt) eski proje bir dosyaya kaydedilince yedek yok (kaynak yol yok)."""
    f = _eski_kopya(tmp_path)
    k = kabuk_mod.Kabuk([])
    try:
        k.ac_bayt(f.read_bytes())
    except ProjeError:
        pytest.skip("ac_bayt deneme bölümünü göç kaydı olmadan açamıyor")
    hedef = tmp_path / "yeni.3dc"
    k.kaydet(hedef)
    assert _yedekler(tmp_path) == []


# ---------------------------------------------------------------------------
# K3 Farklı yola kaydedilince yedek oluşmaz; özgün dosya değişmez
# ---------------------------------------------------------------------------


def test_k3_save_as_other_path_no_backup(tmp_path, deneme_goc):
    f = _eski_kopya(tmp_path)
    ozgun = _sha(f)
    k = kabuk_mod.Kabuk([])
    k.ac(f)
    baska = tmp_path / "baska.3dc"
    k.kaydet(baska)
    assert _yedekler(tmp_path) == []
    assert _sha(f) == ozgun
    assert baska.exists()


def test_k3_save_as_then_same_original_untouched(tmp_path, deneme_goc):
    """Farklı kaydet sonrası (son yol artık 'baska') yolsuz kayıt da özgünü ezmez ve yedek üretmez."""
    f = _eski_kopya(tmp_path)
    ozgun = _sha(f)
    k = kabuk_mod.Kabuk([])
    k.ac(f)
    baska = tmp_path / "baska.3dc"
    k.kaydet(baska)
    k.kaydet()
    assert _yedekler(tmp_path) == []
    assert _sha(f) == ozgun


# ---------------------------------------------------------------------------
# K4 Yükleme hatasında hiçbir şey değişmez
# ---------------------------------------------------------------------------


@KIRMIZI
def test_k4_failed_open_keeps_previous_project_backup_rule(tmp_path, deneme_goc):
    """Eski proje açıkken bozuk bir dosya açılamazsa önceki proje (göç bilgisi ve kaynağı) yerinde kalır:
    ardından aynı yola kayıt hâlâ yedek alır."""
    f = _eski_kopya(tmp_path)
    ozgun = _sha(f)
    k = kabuk_mod.Kabuk([])
    k.ac(f)
    bozuk = tmp_path / "bozuk.3dc"
    bozuk.write_bytes(b"zip degil")
    with pytest.raises(ProjeError):
        k.ac(bozuk)
    assert dict(k.proje.goc).get("deneme") == (1, 2)
    k.kaydet(f)
    y = _yedekler(tmp_path)
    assert len(y) == 1, y
    assert hashlib.sha256((tmp_path / y[0]).read_bytes()).hexdigest() == ozgun
