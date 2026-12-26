"""
SPEC 47d testlerinin ortak yardımcıları: uydurma STEP parçaları ve taşınmış parçanın bağımsız hesabı.

Beklenen konum, stok ve planlar burada, sunucudan bağımsız olarak kurulur (SPEC 09 `moved`, SPEC 29
`plan_mill`, SPEC 28 `turn_profile`). Yükleme ucu yokken `yukle` NotImplementedError verir: test
"uygulanmamış" sayılır.
"""

from __future__ import annotations

import base64
from pathlib import Path

import numpy as np

from tests.tezgah.ekranlar.plan_ortak import PLAN

# Tarayıcı testinin (e2e_47d.spec.ts) yüklediği dosya; `blok()` ile aynı parça
K1_DOSYASI = Path(__file__).parent / "veri" / "k1_blok.step"

YONLER = ("+z", "-z", "+x", "-x", "+y", "-y")  # SPEC 47d'nin deneme sırası
FREZE_PAY = {"yan": 2.0, "ust": 2.0, "alt": 3.0}
TORNA_PAY = {"yan": 1.0, "ust": 2.0, "alt": 10.0}
KURULUM_ALANLARI = {"tur", "yon", "yan", "ust", "alt", "olcu", "torna_uygun", "torna_neden"}
SATIR_ALANLARI = {"ad", "tur", "aciklama", "hazir", "neden", "parca", "kurulum"}


# ---------------------------------------------------------------- uydurma parçalar


def blok():
    """K1: 80×50×15 blok, 30×20×6 cep (r = 5) ve Ø8 boydan delik; ikisi de merkez dışı (yansıma görünsün)."""
    from geometry.features import block, hole, pocket

    return hole(pocket(block(80, 50, 15), 30, 20, 30, 20, 6, r=5), 65, 38, 8)


def mil():
    """K3: Ø30 × 20 omuz + Ø20 × 40 mil, z ∈ [34, 40]'ta Ø16'ya kanal; iki ucu farklı, boy 60."""
    from geometry.features import cylinder

    govde = cylinder(15, 20).fuse(cylinder(10, 40).moved(oteleme(0, 0, 20)))
    return govde.cut(cylinder(11, 6).cut(cylinder(8, 6)).moved(oteleme(0, 0, 34)))


# `mil()`'in dış profili [(x, z)] (eksen noktası hariç), z = 0 omuz ucunda
MIL_PROFILI = [(10, 60), (10, 40), (8, 40), (8, 34), (10, 34), (10, 20), (15, 20), (15, 0)]
MIL_BOYU = 60.0


def kalin_mil():
    """Ø80 × 40 + Ø60 × 60: takım değiştirme noktası alt sınırların (50, 80) üstünde."""
    from geometry.features import cylinder

    return cylinder(40, 40).fuse(cylinder(30, 60).moved(oteleme(0, 0, 40)))


def ucgen_prizma():
    """Üçgen kesitli, ekseni X olan prizma: 2.5D olduğu tek eksen ±X."""
    import build123d as bd

    from geometry.part import Part

    kose = [(0, 0, 0), (0, 40, 0), (0, 13, 25)]
    yuz = bd.Face(bd.Wire.make_polygon([bd.Vector(*k) for k in kose], close=True))
    return Part(bd.Solid.extrude(yuz, bd.Vector(30, 0, 0)))


# ---------------------------------------------------------------- rijit hareket


def oteleme(x: float, y: float, z: float) -> np.ndarray:
    T = np.eye(4)
    T[:3, 3] = (x, y, z)
    return T


def egik(x: float = 137.0, y: float = -42.5, z: float = 18.25) -> np.ndarray:
    """Hiçbir ekseni hizalı bırakmayan dönme (eksen (1, 2, 3), 50°) ve öteleme."""
    n = np.array([1.0, 2.0, 3.0]) / np.sqrt(14.0)
    a = np.radians(50.0)
    N = np.array([[0, -n[2], n[1]], [n[2], 0, -n[0]], [-n[1], n[0], 0]])
    T = oteleme(x, y, z)
    T[:3, :3] = np.eye(3) + np.sin(a) * N + (1 - np.cos(a)) * N @ N
    return T


def yon_vektoru(yon: str) -> np.ndarray:
    d = np.zeros(3)
    d["xyz".index(yon[1])] = 1.0 if yon[0] == "+" else -1.0
    return d


def yukari_donmeler(yon: str) -> list[np.ndarray]:
    """`yon`'u +Z'ye götüren dört eksen hizalı dönme (det = +1; Z etrafındaki açı SPEC'te serbest)."""
    d = yon_vektoru(yon)
    out = []
    for u in np.vstack([np.eye(3), -np.eye(3)]):
        if abs(u @ d) < 0.5:
            out.append(np.array([u, np.cross(d, u), d]))
    return out


def yonlendir(part, yon: str):
    """Parçayı `yon` yukarı bakacak ve kutu alt köşesi orijinde olacak şekilde taşır."""
    T = np.eye(4)
    T[:3, :3] = yukari_donmeler(yon)[0]
    p = part.moved(T)
    return p.moved(oteleme(*(-p.bbox[0])))


# ---------------------------------------------------------------- STEP metni ve uçlar


def step_bayt(part, klasor: Path) -> bytes:
    yol = klasor / "yazilan.step"
    part.to_step(yol)
    b = yol.read_bytes()
    yol.unlink()
    return b


def sekil_step(sekil, klasor: Path) -> bytes:
    """`Part` olamayan build123d şekli (yüz, iki katı) için STEP."""
    import build123d as bd

    yol = klasor / "yazilan.step"
    assert bd.export_step(sekil, str(yol))
    b = yol.read_bytes()
    yol.unlink()
    return b


def uc_var(istemci) -> None:
    """Yükleme ucu yoksa NotImplementedError ("uygulanmamış", kök conftest.py)."""
    yollar = istemci.get("/api/openapi.json").json()["paths"]
    if "post" not in yollar.get(f"{PLAN}/yukle", {}):
        raise NotImplementedError("SPEC 47d: POST /api/ekran/plan/yukle yok")


def yukle_yanit(istemci, icerik: bytes, dosya: str = "parca.step"):
    uc_var(istemci)
    govde = {"dosya": dosya, "icerik": base64.b64encode(icerik).decode("ascii")}
    return istemci.post(f"{PLAN}/yukle", json=govde)


def yukle(istemci, icerik: bytes, dosya: str = "parca.step") -> dict:
    """Yükler, satırı döner; 200 bekler."""
    r = yukle_yanit(istemci, icerik, dosya)
    assert r.status_code == 200, r.text
    return r.json()


def kur(istemci, ad: str, **alanlar) -> dict:
    """`POST /{ad}/kurulum`; 200 bekler, güncel satırı döner."""
    r = istemci.post(f"{PLAN}/{ad}/kurulum", json=alanlar)
    assert r.status_code == 200, r.text
    return r.json()


def satirlar(istemci) -> list[dict]:
    r = istemci.get(f"{PLAN}/ornekler")
    assert r.status_code == 200
    return r.json()["ornekler"]


def plan_al(istemci, ad: str) -> dict:
    r = istemci.get(f"{PLAN}/{ad}")
    assert r.status_code == 200, r.text
    return r.json()


def indir(istemci, ad: str, program: int = 0, lehce: str | None = None) -> dict:
    r = istemci.get(f"{PLAN}/{ad}/gcode/{program}", params={"lehce": lehce} if lehce else {})
    assert r.status_code == 200, r.text
    J = r.json()
    assert {"dosya", "satirlar", "dogrulandi"} <= set(J)
    return J


# ---------------------------------------------------------------- G-code açıklama satırları

ORNEK_VERI = "(ORNEK TAKIM VE KESME VERISI - KENDI TAKIMINIZLA DENETLEYIN)"
DOGRULANMADI = "(SIMULASYONLA DOGRULANMADI)"


def aciklamasiz(satirlar: list[str], beklenen: set[str]) -> list[str]:
    """Açıklama bloğunun yerini ve içeriğini denetler, onsuz programı döner.

    Blok, varsa `O....` satırının hemen altında, yoksa en başta ve kesintisizdir."""
    o = [i for i, s in enumerate(satirlar) if s[:1] == "O" and s[1:5].isdigit()]
    i = o[0] + 1 if o else 0
    n = len(beklenen)
    assert set(satirlar[i : i + n]) == beklenen, satirlar[: i + n + 2]
    kalan = satirlar[:i] + satirlar[i + n :]
    assert not [s for s in kalan if "ORNEK TAKIM" in s or "SIMULASYONLA" in s or "PLANLANAMAYAN" in s]
    return kalan


# ---------------------------------------------------------------- ağ ölçüleri


def ag_olculeri(istemci, ad: str) -> tuple[np.ndarray, np.ndarray, float, np.ndarray]:
    """`/ag` ağından (alt köşe, üst köşe, hacim, hacim merkezi); diverjans teoremi."""
    r = istemci.get(f"{PLAN}/{ad}/ag")
    assert r.status_code == 200, r.text
    nv, nt = (int(n) for n in np.frombuffer(r.content, dtype="<u4", count=2))
    V = np.frombuffer(r.content, dtype="<f4", count=3 * nv, offset=8).reshape(-1, 3).astype(float)
    T = np.frombuffer(r.content, dtype="<u4", count=3 * nt, offset=8 + 12 * nv).reshape(-1, 3)
    a, b, c = V[T[:, 0]], V[T[:, 1]], V[T[:, 2]]
    v = np.einsum("ij,ij->i", a, np.cross(b, c)) / 6.0
    return V.min(axis=0), V.max(axis=0), float(v.sum()), (v[:, None] * (a + b + c) / 4).sum(axis=0) / v.sum()
