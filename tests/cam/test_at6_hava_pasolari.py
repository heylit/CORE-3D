"""SPEC AT6 — torna kabasında havada paso (`cam.lathe_ops.rough`). OCCT gerektirmez.

Testler SPEC AT6 metninden, SPEC 20/22/29'un sabit imzalarından ve `tests/cam/data/at6_kaba_onceki.json`
anlık görüntüsünden yazıldı. Anlık görüntü, düzeltmeden önceki `rough()` çıktısıdır (CORE-3D main 933c397,
`python -m tests.cam.test_at6_hava_pasolari` ile üretildi); K2/K3/K4 "düzeltmeden önceki ile aynı"
karşılaştırmasının referansıdır.

Koordinat: hareket uçları (x, y, z), x yarıçap; takım ucu P (SPEC 20 tablosu). Dış takımda (uç 3) P burnun en
küçük z'si ve en küçük x'idir; iç takımda (uç 2) en küçük z'si ve en büyük x'idir. Bu yüzden bir noktada
z_P ≥ zmax ise burun ön yüze değmez; iç takımda x_P ≤ d/2 ise burun deliğin içindedir (havada).

Paso: iki G0 arasındaki ardışık G1/G2/G3 hareketleri (başlangıç noktası, önceki G0'ın ucu). Son koşu kontur
pasosudur (SPEC 20: n − 1 boyuna paso + kontur). Yaylarda en küçük z için çemberin en alt noktası (c_z − R)
kullanılır: "tamamen havada" kararı bu yüzden yay için temkinlidir (hiçbir zaman yanlış "hava" demez).

Yorum (SPEC metni sabit, testler bu okumayla yazıldı):
- K1 / Kapsam 1: bütün noktaları z ≥ zmax − tol olan paso yok (kesme boyu ≤ tol).
- Kapsam 2: kontur pasosunda tamamen z ≥ zmax − tol olan ve x'te ilerleyen (|Δx| > tol) kesme hareketi yok
  (alın ofseti boyunca havada ilerleme G0 olur). SPEC 20'nin eksenel giriş hareketi (G0 F → G1 C0) K4 gereği
  serbesttir: mevcut `test_k10_rough_kontur_pasosu_tip_path_ile_birebir[yay]` havadaki bu G1'i ister.
- K3: "geri çekme" = 45° geri çekilme hareketinin yol boyu √2·e. Süre farkı boyuna pasolar üzerinden ölçülür
  (kontur girişi K4 gereği serbest olduğundan kontur süresi K3'e katılmaz); süre modeli SPEC 22
  `lathe_move_time` (ivme yok, sabit devir).
"""

from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
import pytest

from cam.lathe_ops import TurnCut, rough
from cam.model import MoveType, Toolpath
from cam.sim import Machine, lathe_move_time, simulate_lathe
from cam.turn_features import turn_features
from tests.cam import test_lathe_ops as s20
from tests.cam.plan_ek_a import MALZEME, cizgi, torna_lib
from tests.cam.test_plan_turn import BORU, K10, STOK, alinmis, tplan, uzat

TOL = 1e-6
DK_TOL = 1e-6 * 60.0  # ±1e-6 dk, saniye cinsinden
ZF = 60.0  # alın sonrası stok ön yüzü (SPEC 29 örneği: 62 → 60)
DELTA = 0.2
RPM = 3000.0
ONCEKI = Path(__file__).parent / "data" / "at6_kaba_onceki.json"
YAY = (MoveType.ARC_CW, MoveType.ARC_CCW)

# K5: iç profil ön yüzle başlar (ağızda halka alın x 12 → 7), Ø14 × 20 delik, omuz, boru iç çapı Ø10.
IC_ON = [(60, 12), (60, 7), (40, 7), (40, 5)]


def sabit_kesme(T) -> TurnCut:
    """Ek A kesme verisi, sabit devir (css yok): K3 süresi analitik L/(f·n) olur."""
    cd = T.cutting[MALZEME]
    return TurnCut(feed=cd.fn, rpm=RPM, css=None, a_p=cd.ap, clearance=1.0)


def dis_kaba() -> Toolpath:
    lib = torna_lib()
    T21 = lib.get(21)
    tf = turn_features(cizgi(*K10), STOK, "dis")
    return rough(
        uzat(tf.rough, STOK.D / 2), alinmis(STOK, ZF), T21, sabit_kesme(T21), allowance=DELTA, side="dis"
    )


def ic_kaba() -> Toolpath:
    T24 = torna_lib().get(24)
    return rough(cizgi(*IC_ON), alinmis(BORU, ZF), T24, sabit_kesme(T24), allowance=DELTA, side="ic")


def plan_dis_kaba() -> Toolpath:
    (o,) = [o for o in tplan().ops if o.kind == "dis_kaba"]
    return o.op


def senaryolar() -> dict:
    """Anlık görüntüdeki yollar: AT6 örnekleri + SPEC 20 (alın yok, zmax = 0) kaba örnekleri."""
    c = s20.cut
    dis, ic = s20.ttool(), s20.ttool(kind=s20.BORE, tip=2, r=0.4)
    return {
        "plan_dis_kaba": plan_dis_kaba,
        "dis": dis_kaba,
        "ic": ic_kaba,
        "s20_omuz": lambda: rough(s20.p_shoulder(), s20.STOCK, dis, c(a_p=3.0), allowance=s20.DELTA),
        "s20_koni": lambda: rough(s20.p_cone(), s20.STOCK, dis, c(a_p=3.0), allowance=s20.DELTA),
        "s20_yay": lambda: rough(s20.p_arc(), s20.STOCK, dis, c(a_p=3.0), allowance=s20.DELTA),
        "s20_sifir_pay": lambda: rough(s20.p_cone(), s20.STOCK, dis, c(a_p=2.0)),
        "s20_ic": lambda: rough(s20.p_bore(), s20.TUBE, ic, c(a_p=2.0), allowance=s20.DELTA, side="ic"),
        "s20_kisa_duvar": lambda: rough(
            s20.short_wall_profile(), s20.STOCK32, dis, c(a_p=2.0), allowance=s20.DELTA
        ),
    }


def onceki(ad: str) -> Toolpath:
    return Toolpath.from_dict(json.loads(ONCEKI.read_text(encoding="utf-8"))[ad])


# ---------------------------------------------------------------- yardımcılar


def kosular(tp: Toolpath) -> list[list[tuple[np.ndarray, object]]]:
    """G0'larla ayrılmış kesme koşuları: [(başlangıç noktası, hareket), ...]."""
    p = np.asarray(tp.start, dtype=float)
    out: list[list] = []
    cur: list = []
    for m in tp.moves:
        q = np.asarray(m.end, dtype=float)
        if m.type is MoveType.RAPID:
            if cur:
                out.append(cur)
                cur = []
        else:
            cur.append((p, m))
        p = q
    if cur:
        out.append(cur)
    return out


def z_min(p0: np.ndarray, m) -> float:
    z = min(float(p0[2]), float(m.end[2]))
    if m.type in YAY:
        cx, cz = float(m.center[0]), float(m.center[1])
        R = math.hypot(float(m.end[0]) - cx, float(m.end[2]) - cz)
        z = min(z, cz - R)  # temkinli: çemberin en alt noktası
    return z


def x_max(p0: np.ndarray, m) -> float:
    x = max(float(p0[0]), float(m.end[0]))
    if m.type in YAY:
        cx, cz = float(m.center[0]), float(m.center[1])
        x = max(x, cx + math.hypot(float(m.end[0]) - cx, float(m.end[2]) - cz))
    return x


def onde_havada(kosu, zmax: float) -> bool:
    """Koşunun bütün noktaları ön yüzün önünde (z ≥ zmax − tol)."""
    return all(z_min(p0, m) >= zmax - TOL for p0, m in kosu)


def delikte_havada(kosu, r_ic: float) -> bool:
    """İç takım: koşunun bütün noktaları delik içinde (x_P ≤ d/2 + tol)."""
    return all(x_max(p0, m) <= r_ic + TOL for p0, m in kosu)


def hareket(m) -> tuple:
    """Karşılaştırma için hareketin değerleri."""
    c = None if m.center is None else tuple(float(v) for v in m.center)
    return (m.type.value, tuple(float(v) for v in m.end), m.feed, c)


def kosu_verisi(kosu) -> list:
    return [(tuple(float(v) for v in p0), hareket(m)) for p0, m in kosu]


def besleme_suresi(kosu_listesi, tp: Toolpath) -> float:
    """SPEC 22 süre modeliyle kesme hareketlerinin süresi [s]."""
    mak = Machine()
    return sum(lathe_move_time(p0, m.end, m, tp, mak) for kosu in kosu_listesi for p0, m in kosu)


def hava_pasolari_once(ad: str, zmax: float = ZF) -> tuple[list, list]:
    """Öncesi: (havadaki boyuna pasolar, gerçek boyuna pasolar); kontur (son koşu) hariç."""
    tp = onceki(ad)
    boyuna = kosular(tp)[:-1]
    return [k for k in boyuna if onde_havada(k, zmax)], [k for k in boyuna if not onde_havada(k, zmax)]


# ---------------------------------------------------------------- anlık görüntünün kendisi (öncesi)


def test_anlik_goruntu_sorunu_gosteriyor():
    """Öncesi: SPEC'teki örnek gerçekten havada paso içeriyordu (x = 8, 6, 4, 2; kontur x = −0,8)."""
    hava, gercek = hava_pasolari_once("plan_dis_kaba")
    assert [k[0][0][0] for k in hava] == pytest.approx([8.0, 6.0, 4.0, 2.0])
    assert [k[0][0][0] for k in gercek] == pytest.approx([14.0, 12.0, 10.0])
    for k in hava:  # G0 X Z61 → G1 Z60.2 → G1 45° geri çekilme
        assert k[0][0][2] == pytest.approx(ZF + 1.0)
        assert float(k[0][1].end[2]) == pytest.approx(ZF + DELTA)
    kontur = kosular(onceki("plan_dis_kaba"))[-1]
    assert float(kontur[0][0][0]) == pytest.approx(-0.8)
    hava_ic, _ = hava_pasolari_once("ic")
    assert len(hava_ic) == 5


# ---------------------------------------------------------------- K1


@pytest.mark.xfail(strict=True, reason="AT6 uygulanmadı: rough() havada paso üretiyor")
@pytest.mark.parametrize("uret", [plan_dis_kaba, dis_kaba], ids=["plan_turn", "rough"])
def test_k1_dis_kabada_on_yuzun_onunde_paso_yok(uret):
    tp = uret()
    havada = [k for k in kosular(tp) if onde_havada(k, ZF)]
    assert havada == [], f"{len(havada)} paso tamamen z ≥ {ZF}'ta"


@pytest.mark.xfail(strict=True, reason="AT6 uygulanmadı: kontur alın ofsetini G1 ile geçiyor")
@pytest.mark.parametrize("uret", [plan_dis_kaba, dis_kaba, ic_kaba], ids=["plan_turn", "rough", "ic"])
def test_kapsam2_kontur_havadaki_alin_ofsetini_g0_ile_gecer(uret):
    tp = uret()
    kontur = kosular(tp)[-1]
    havada = [
        hareket(m)
        for p0, m in kontur
        if z_min(p0, m) >= ZF - TOL and abs(float(m.end[0]) - float(p0[0])) > TOL
    ]
    assert havada == []


@pytest.mark.xfail(strict=True, reason="AT6 uygulanmadı: gerçek pasolar dışında hava pasoları da var")
@pytest.mark.parametrize("ad,uret", [("plan_dis_kaba", plan_dis_kaba), ("dis", dis_kaba), ("ic", ic_kaba)])
def test_k1_gercek_pasolar_aynen_kalir(ad, uret):
    """Yalnız havadaki pasolar düşer: kalan boyuna pasolar öncekilerle sırası ve hareketleriyle aynı."""
    _, gercek = hava_pasolari_once(ad)
    boyuna = kosular(uret())[:-1]  # son koşu kontur
    assert [kosu_verisi(k) for k in boyuna] == [kosu_verisi(k) for k in gercek]


# ---------------------------------------------------------------- K2


@pytest.mark.parametrize(
    "ad,uret,stok",
    [
        ("plan_dis_kaba", plan_dis_kaba, alinmis(STOK, ZF)),
        ("dis", dis_kaba, alinmis(STOK, ZF)),
        ("ic", ic_kaba, alinmis(BORU, ZF)),
    ],
)
def test_k2_kaldirilan_hacim_degismez(ad, uret, stok):
    V0 = simulate_lathe([onceki(ad)], stok, cell=0.25).removed_volume
    V1 = simulate_lathe([uret()], stok, cell=0.25).removed_volume
    assert V0 > 0
    assert V1 == pytest.approx(V0, rel=1e-9, abs=1e-6)


# ---------------------------------------------------------------- K3


@pytest.mark.xfail(strict=True, reason="AT6 uygulanmadı: süre farkı yok")
@pytest.mark.parametrize("ad,uret,T", [("dis", dis_kaba, 21), ("ic", ic_kaba, 24)])
def test_k3_sure_farki_analitik(ad, uret, T):
    cd = torna_lib().get(T).cutting[MALZEME]
    f, e = cd.fn, TurnCut(feed=1.0, rpm=1.0).retract
    hava, _ = hava_pasolari_once(ad)
    assert hava
    # Δt = Σ [(z_başlangıç − z_bitiş) + √2·e] / (f·n), dakika → saniye
    dt = 0.0
    for k in hava:
        (p0, kes), (_, geri) = k  # boyuna kesme + 45° geri çekilme
        assert geri.end[2] - kes.end[2] == pytest.approx(e) and abs(
            geri.end[0] - kes.end[0]
        ) == pytest.approx(e)
        dt += ((float(p0[2]) - float(kes.end[2])) + math.sqrt(2.0) * e) / (f * RPM) * 60.0
    eski_tp, yeni_tp = onceki(ad), uret()
    eski = kosular(eski_tp)[:-1]
    yeni = kosular(yeni_tp)[:-1]
    fark = besleme_suresi(eski, eski_tp) - besleme_suresi(yeni, yeni_tp)
    assert fark == pytest.approx(dt, abs=DK_TOL)
    # simülasyonun toplam süresi de kısalır (hızlı hareketler dahil)
    stok = alinmis(STOK if ad == "dis" else BORU, ZF)
    t0 = simulate_lathe([eski_tp], stok, cell=0.25).total_time
    t1 = simulate_lathe([yeni_tp], stok, cell=0.25).total_time
    assert t1 < t0 - dt + DK_TOL


# ---------------------------------------------------------------- K4


@pytest.mark.parametrize(
    "ad", ["s20_omuz", "s20_koni", "s20_yay", "s20_sifir_pay", "s20_ic", "s20_kisa_duvar"]
)
def test_k4_alin_olmayan_spec20_yollari_degismez(ad):
    assert senaryolar()[ad]().to_dict() == onceki(ad).to_dict()


# ---------------------------------------------------------------- K5


@pytest.mark.xfail(strict=True, reason="AT6 uygulanmadı: iç kabada ön yüzün önünde paso var")
def test_k5_ic_kabada_havada_paso_yok():
    tp = ic_kaba()
    boyuna = kosular(tp)
    assert [k for k in boyuna if onde_havada(k, ZF)] == []
    assert [k for k in boyuna if delikte_havada(k, BORU.d / 2)] == []


if __name__ == "__main__":  # anlık görüntüyü yeniden üretir (yalnız düzeltmeden ÖNCEKİ kodla çalıştırılır)
    veri = {ad: uret().to_dict() for ad, uret in senaryolar().items()}
    ONCEKI.write_text(json.dumps(veri, indent=1), encoding="utf-8")
