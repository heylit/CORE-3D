"""
SPEC 47a — Plan ekranının köprüsü: SPEC 29 planı → `Plan` JSON, özellik eşlemesi, plan farkı, kontroller.

Saf fonksiyonlar; FastAPI'siz test edilir. Ön yüz hesap yapmaz: buradaki her sayı SPEC 27 / 29 / 05 / 22
fonksiyonlarının çıktısıdır. Şema SPEC 47 "Ekran 1: Plan / Veri modeli".

SPEC 29 modülleri işlev içinde import edilir: SPEC 29'suz kurulumda saf parçalar (fark, kontroller, ağ
ikilisi) yine çalışır; ekran o durumda `hazir()` ile kapalıdır.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import math
import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

import numpy as np

from cam.model import CamError, CylinderStock, Stock, ToolLibrary

if TYPE_CHECKING:
    from cam.plan import MillPlan
    from cam.plan_turn import TurnPlan
    from cam.plan_verify import PlanCheck
    from cam.profile import Profile
    from tezgah.ekranlar._plan_ornekler import PlanGirdisi

SEMA = 1

# SPEC 47 K5: doğrulama ızgarası [mm]
HUCRE_FREZE = 0.5
HUCRE_TORNA = 0.25

# Torna G-code'unun kurulum bilgisi (SPEC 47 K2; SPEC 21 / 30 kuralı: zorunlu)
TORNA_SPINDLE = "M3"
TORNA_TAKIM_DEGISTIRME = (50.0, 80.0)

# İndirilen G-code'un açıklama satırları (ASCII; GRBL satır sınırı 80)
ORNEK_TAKIM_NOTU = "ORNEK TAKIM VE KESME VERISI - KENDI TAKIMINIZLA DENETLEYIN"
DOGRULANMADI_NOTU = "SIMULASYONLA DOGRULANMADI"

# Çakma hacmi sayısal gürültü sınırı [mm³] (SPEC 29 K12: gouge_volume ≤ 1e-9)
CAKMA_TOL = 1e-9

# Parça ağının kiriş sapması [mm]
AG_TOL = 0.05

# SPEC 29 §1 gerekçe ve not kodlarının düz Türkçesi (ön yüz yalnız bunu gösterir).
GEREKCE_METNI: dict[str, str] = {
    "kesme_verisi_yok": "Bu türde, bu malzeme için kesme verisi olan takım yok",
    "takim_yok": "Uygun tür, çap ya da genişlikte takım yok",
    "takim_sigmiyor": "Aday takımların hiçbiri bölgeye sığmıyor",
    "kesici_boy_yetmez": "Sığan takımların kesici boyu derinliğe yetmiyor",
    "ustten_erisilemez": "Delik ekseni −Z değil: üstten erişilemez",
    "havsa_takimi_yok": "Havşa takımı yok: delik açılır, havşa açılmaz",
    "kilavuz_cevrimi_yok": "Kılavuz çevrimi (G84) yok: yalnız kılavuz matkabı deliği açılır",
    "kilavuz_takimi_yok": "Bu diş için uygun kılavuz yok: yalnız kılavuz matkabı deliği açılır",
    "dis_derinligi_yetmiyor": "Delik, diş boyu ve kılavuz giriş payı için yeterince derin değil",
    "baglama_carpismasi": "İşlem bağlama elemanına çarpıyor",
    "on_delik_yok": "Ham malzeme dolu: iç profil için ön delik yok",
    "genel_girinti": "Profilli kanal işlemi yok",
}
NOT_METNI: dict[str, str] = {
    "kose_artigi": "Köşede kalan malzeme",
    "yan_paso_kisildi": "Yan paso kısıldı",
    "delik_tasma_kisildi": "Delik taşması kısıldı",
    "ikinci_baglama": "Alt yüz için ikinci bağlama",
    "uc_acisi_yok": "Matkabın uç açısı bilinmiyor: taşma uç konisi olmadan hesaplandı",
    "alt_bosluk_kullanildi": "Delik, parça altındaki boşluğa iner (stok tabanının altına)",
}

_GRUP = re.compile(r"^([a-z_]+)\[(\d+(?:,\d+)*)\]$")


# ---------------------------------------------------------------- özellikler


def _torna_mu(plan: MillPlan | TurnPlan) -> bool:
    return not hasattr(plan, "features")


def _spec27_adresleri(plan: MillPlan | TurnPlan) -> list[str]:
    """SPEC 29 §1 adresleri: freze faces, opens, pockets, holes; torna alin, dis, ic, grooves, recesses."""
    if not _torna_mu(plan):
        f = plan.features
        return [
            *(f"faces[{i}]" for i in range(len(f.faces))),
            *(f"opens[{i}]" for i in range(len(f.opens))),
            *(f"pockets[{i}]" for i in range(len(f.pockets))),
            *(f"holes[{i}]" for i in range(len(f.holes))),
        ]
    tf = plan.outer
    out = ["alin"] if tf.z_face is not None else []
    out.append("dis")
    if plan.inner is not None:
        out.append("ic")
    out += [f"grooves[{i}]" for i in range(len(tf.grooves))]
    out += [f"recesses[{i}]" for i in range(len(tf.recesses))]
    return out


def ozellik_adresleri(plan: MillPlan | TurnPlan) -> list[str]:
    """SPEC 27 sonucundaki her özelliğin adresi, SPEC 29 §1 sırasıyla ("faces[0]", "holes[3]", ...).

    SPEC 27 kaydında olmayıp plandan gelen adresler (ör. ikinci bağlamanın "alt_yuz"'ü) ilk görüldükleri
    sırayla sona eklenir: işlem ya da gerekçe taşıyan hiçbir adres listeden düşmez.
    """
    out = _spec27_adresleri(plan)
    gorulen = set(out)
    for a in [x for op in plan.ops for x in grup_ac(op.feature)] + [u.feature for u in plan.unplanned]:
        if a not in gorulen:
            gorulen.add(a)
            out.append(a)
    return out


def grup_ac(feature: str) -> list[str]:
    """İşlemin `feature` alanını tek adreslere açar: "holes[1,4]" → ["holes[1]", "holes[4]"]."""
    m = _GRUP.match(feature)
    if m is None:
        return [feature]
    return [f"{m.group(1)}[{i}]" for i in m.group(2).split(",")]


def _tur(adres: str) -> str:
    return adres.split("[")[0]


def _profil_noktalari(p: Profile, n_yay: int = 16) -> list[list[float]]:
    """Profilin köşe noktaları; yaylar `n_yay` parçaya bölünür (yalnız çizim için)."""
    pts: list[list[float]] = []
    for s in p.segments:
        n = n_yay if hasattr(s, "center") else 1
        ts = range(n + 1) if not pts else range(1, n + 1)
        pts += [[float(v) for v in s.point(k / n)[:2]] for k in ts]
    return pts


def _freze_geometrisi(plan: MillPlan, adres: str) -> dict:
    """Özellik kaydının kendi geometrisi (SPEC 47 `geometri`)."""
    f = plan.features
    m = _GRUP.match(adres)
    if m is None:
        return {}
    tur, i = m.group(1), int(m.group(2))
    if tur == "faces":
        ff = f.faces[i]
        return {"z_ust": ff.z + ff.depth, "z_alt": ff.z, "dis": _profil_noktalari(ff.boundary), "adalar": []}
    if tur == "opens":
        o = f.opens[i]
        adalar = [_profil_noktalari(a) for a in o.islands]
        return {"z_ust": o.z_top, "z_alt": o.z_bottom, "dis": _profil_noktalari(o.boundary), "adalar": adalar}
    if tur == "pockets":
        c = f.pockets[i]
        adalar = [_profil_noktalari(a) for a in c.region.holes]
        return {
            "z_ust": c.z_top,
            "z_alt": c.z_bottom,
            "dis": _profil_noktalari(c.region.outer),
            "adalar": adalar,
        }
    if tur == "holes":
        h = f.holes[i].hole
        return {
            "merkez": [float(v) for v in h.origin],
            "eksen": [float(v) for v in h.axis],
            "D": float(h.d),
            "derinlik": float(h.depth),
        }
    return {}


def _zx(p: Profile) -> list[list[float]]:
    """Torna profili (u, v) = (z, x) → [[x, z]]."""
    return [[x, z] for z, x in _profil_noktalari(p)]


def _torna_geometrisi(plan: TurnPlan, adres: str) -> dict:
    tf = plan.outer
    if adres == "alin":
        R = plan.setup.stock.D / 2 if isinstance(plan.setup.stock, CylinderStock) else 0.0
        return {"profil": [[0.0, tf.z_face], [float(R), tf.z_face]]}
    if adres == "dis":
        return {"profil": _zx(tf.finish)}
    if adres == "ic" and plan.inner is not None:
        return {"profil": _zx(plan.inner.finish)}
    m = _GRUP.match(adres)
    if m is None:
        return {}
    tur, i = m.group(1), int(m.group(2))
    if tur == "grooves" and i < len(tf.grooves):
        g = tf.grooves[i]
        return {
            "profil": [
                [g.x_top, g.z_left],
                [g.x_bottom, g.z_left],
                [g.x_bottom, g.z_right],
                [g.x_top, g.z_right],
            ]
        }
    if tur == "recesses" and i < len(tf.recesses):
        return {"profil": _zx(tf.recesses[i].profile)}
    return {}


def ozellik_eslemesi(plan: MillPlan | TurnPlan) -> list[dict]:
    """`Ozellik` kayıtları: her adres tam bir kez, `planlandi` (işlem adlarıyla) ya da `planlanamadi`.

    Gerekçesi olan adres `planlanamadi`dır (kod: ilk gerekçe); işlem taşıyorsa (ör. havşasız delik) adları
    yine listelenir. Ne işlemi ne gerekçesi olan adres `planlandi` ve işlemsiz kalır: `sessiz_atlama` onu
    `hata` sayar (SPEC 29'a aykırılık gizlenmez).
    """
    tasiyan: dict[str, list[str]] = {}
    for op in plan.ops:
        for a in grup_ac(op.feature):
            tasiyan.setdefault(a, []).append(op.name)
    kod: dict[str, str] = {}
    for u in plan.unplanned:
        kod.setdefault(u.feature, u.code)
    geo = _torna_geometrisi if _torna_mu(plan) else _freze_geometrisi
    out = []
    for a in ozellik_adresleri(plan):
        oz: dict[str, Any] = {"adres": a, "tur": _tur(a), "islemler": tasiyan.get(a, [])}
        if a in kod:
            oz.update(durum="planlanamadi", kod=kod[a])
        else:
            oz["durum"] = "planlandi"
        oz["geometri"] = geo(plan, a)
        out.append(oz)
    return out


# ---------------------------------------------------------------- süre


def _yol_suresi(tp, torna: bool) -> float:
    from cam.sim import Machine, lathe_move_time, move_time

    makine = Machine()
    t, p = 0.0, tp.start
    for m in tp.moves:
        if torna:
            t += lathe_move_time(p, m.end, m, tp, makine)
        else:
            t += move_time(p, m.end, m, tp.plane, makine)
        p = m.end
    return float(t)


def islem_sureleri(plan: MillPlan | TurnPlan) -> list[float]:
    """İşlem başına süre [s]: freze SPEC 05 süre tahmini, torna SPEC 22 süre fonksiyonu.

    Delik işlemi kanonik açılımıyla (`DrillOp.to_toolpath(GRBL)`, SPEC 24 köprüsüyle aynı). Takım değişimi
    süresi yok (SPEC 05 kuralı).
    """
    from cam.gcode import GRBL, DrillOp

    torna = _torna_mu(plan)
    out = []
    for op in plan.ops:
        tp = op.op.to_toolpath(GRBL) if isinstance(op.op, DrillOp) else op.op
        out.append(_yol_suresi(tp, torna))
    return out


# ---------------------------------------------------------------- Plan sözlüğü


def _stok(s: Stock | CylinderStock) -> dict:
    if isinstance(s, Stock):
        return {"x0": s.xmin, "x1": s.xmax, "y0": s.ymin, "y1": s.ymax, "z0": s.zmin, "z1": s.zmax}
    return s.to_dict()


def _baglama(i: int, s) -> dict:
    return {"i": i, "wcs": s.wcs.code, "stok": _stok(s.stock), "fiksturler": [_stok(f) for f in s.fixtures]}


def _takim(t, acik: bool) -> dict:
    D = getattr(t, "D", None)
    return {
        "id": t.id,
        "ad": t.name,
        "tur": getattr(t.kind, "value", str(t.kind)),
        "D": None if D is None else float(D),
        "acik": acik,
    }


def _secenek_alanlari(torna: bool) -> list[dataclasses.Field]:
    if torna:
        from cam.plan_turn import TurnOptions as Opt
    else:
        from cam.plan import MillOptions as Opt
    return list(dataclasses.fields(Opt))


def _secenek_tumu(torna: bool, secenekler: dict[str, Any] | None) -> dict[str, Any]:
    """Seçeneklerin hepsi: verilen değer, yoksa dataclass varsayılanı (zorunlu ve verilmemiş → None)."""
    s = secenekler or {}
    out = {}
    for f in _secenek_alanlari(torna):
        if f.name in s:
            out[f.name] = s[f.name]
        elif f.default is not dataclasses.MISSING:
            out[f.name] = f.default
        else:
            out[f.name] = None
    return out


def _takim_degisimi(plan: MillPlan | TurnPlan) -> int:
    if hasattr(plan, "tool_changes"):
        return int(plan.tool_changes())
    ids = [op.tool_id for op in plan.ops]
    return sum(1 for i, t in enumerate(ids) if i == 0 or t != ids[i - 1])


def _gcode(
    plan: MillPlan | TurnPlan,
    lib: ToolLibrary,
    takim_degistirme: tuple[float, float] | None = None,
    lehce: str | None = None,
    sogutma: str | None = None,
) -> list[list[str]]:
    """Program başına satırlar. `lehce` None → freze "grbl", torna "fanuc"; desteklenmeyen → CamError.

    `sogutma` (AT11) "M8" / "M7" → freze programları AT3 soğutma satırlarıyla; None → `MillPlan.gcode` aynen.
    Torna programında soğutma seçimi yok → CamError.
    """
    from cam.gcode import FANUC, GRBL

    torna = _torna_mu(plan)
    lehceler = {"fanuc": None} if torna else {"grbl": GRBL, "fanuc": FANUC}
    lehce = lehce or next(iter(lehceler))
    if lehce not in lehceler:
        raise CamError(f"G-code lehçesi {lehce!r} bu planda yok (geçerli: {', '.join(lehceler)})")
    if torna:
        if sogutma is not None:
            raise CamError("Torna programında soğutma seçimi yok (AT11 yalnız freze)")
        tc = takim_degistirme or TORNA_TAKIM_DEGISTIRME
        return [plan.gcode(spindle=TORNA_SPINDLE, tool_change=tc).splitlines()]
    if sogutma is None:
        return [p.splitlines() for p in plan.gcode(lib, lehceler[lehce], program_no=1)]
    return [p.splitlines() for p in _freze_sogutmali(plan, lib, lehceler[lehce], sogutma)]


def _freze_sogutmali(plan: MillPlan, lib: ToolLibrary, dialect, sogutma: str) -> list[str]:
    """`MillPlan.gcode` (program_no = 1) ile aynı programlar, `write(coolant=sogutma)` ile (AT3 kuralı)."""
    from cam.gcode import GRBL, write
    from cam.tool_length import length_offsets

    out = []
    for i, setup in enumerate(plan.setups):
        ops = plan.ops_for(i)
        if not ops:
            continue
        ids = list(dict.fromkeys(o.tool_id for o in plan.ops if o.setup == i))
        lo = length_offsets(lib, ids, ref_id=ids[0]) if dialect.name == GRBL.name else None
        alt = plan.alt_bosluk if i == 0 else 0.0
        P = write(
            ops, dialect, program_no=1 + i, setup=setup, length_offsets=lo, alt_bosluk=alt, coolant=sogutma
        )
        out.append(P)
    return out


def _notlu(satirlar: list[str], notlar: list[str]) -> list[str]:
    """Açıklama satırları program numarasının (`O....`) altına; numara yoksa başa."""
    i = next((k + 1 for k, s in enumerate(satirlar[:3]) if re.fullmatch(r"O\d+.*", s)), 0)
    return [*satirlar[:i], *(f"({n})" for n in notlar), *satirlar[i:]]


def plan_json(
    ad: str,
    plan: MillPlan | TurnPlan,
    lib: ToolLibrary,
    kapali: frozenset[int] = frozenset(),
    secenekler: dict[str, Any] | None = None,
    dogrulama: PlanCheck | None = None,
    takim_degistirme: tuple[float, float] | None = None,
) -> dict:
    """`Plan` sözlüğü (SPEC 47 şeması; `islemler` = `summary()` + süre, `gcode` bağlama başına).

    `lib`: örneğin tam kütüphanesi (kapatılanlar dahil); `kapali` takımlar `acik = False` listelenir. G-code
    takım boyları için tam kütüphane kullanılır (kapalı takım planda zaten yoktur).
    """
    torna = _torna_mu(plan)
    setups = (plan.setup,) if torna else plan.setups
    sure = islem_sureleri(plan)
    P = {
        "sema": SEMA,
        "ad": ad,
        "tur": "torna" if torna else "freze",
        "malzeme": plan.material,
        "baglamalar": [_baglama(i, s) for i, s in enumerate(setups)],
        "ozellikler": ozellik_eslemesi(plan),
        "islemler": [{**satir, "sure": t} for satir, t in zip(plan.summary(), sure, strict=True)],
        "planlanamayan": [
            {"adres": u.feature, "kod": u.code, "detay": u.detail, "metin": GEREKCE_METNI[u.code]}
            for u in plan.unplanned
        ],
        "notlar": [
            {
                "adres": n.feature,
                "kod": n.code,
                "deger": n.value,
                "detay": n.detail,
                "metin": NOT_METNI[n.code],
            }
            for n in plan.notes
        ],
        "takim_degisimi": _takim_degisimi(plan),
        "takimlar": [_takim(t, t.id not in kapali) for t in lib.tools],
        "secenekler": _secenek_tumu(torna, secenekler),
        "dogrulama": None if dogrulama is None else dogrulama_sozlugu(dogrulama),
        "gcode": _gcode(plan, lib, takim_degistirme),
    }
    P["kontroller"] = kontroller(P)
    return P


# ---------------------------------------------------------------- fark


def _ciftler(P: dict) -> dict[tuple[str, str], list[dict]]:
    out: dict[tuple[str, str], list[dict]] = {}
    for s in P["islemler"]:
        out.setdefault((s["feature"], s["kind"]), []).append(s)
    return out


def plan_farki(eski: dict, yeni: dict) -> dict:
    """İki `Plan` sözlüğünün `Fark`'ı; işlemler `(feature, kind)` çiftiyle eşlenir (ad sıra numarası içerir).

    eklenen / cikan       : yalnız bir planda olan çiftlerin işlem adları
    takimi_degisen        : iki planda da olan çiftte farklı `tool_id` (çiftin ilk işlemine göre)
    yeni_planlanamayan    : yeni planda olup eskide olmayan (adres, kod) gerekçeleri
    kurtulan              : eskide gerekçesi olup yenide hiç gerekçesi olmayan adresler
    sure_farki            : Σ yeni süre − Σ eski süre [s]
    takim_degisimi_farki  : yeni − eski takım değişimi
    """
    E, Y = _ciftler(eski), _ciftler(yeni)
    eklenen = [s["name"] for c, ss in Y.items() if c not in E for s in ss]
    cikan = [s["name"] for c, ss in E.items() if c not in Y for s in ss]
    takimi_degisen = [
        {"adres": c[0], "once": E[c][0]["tool_id"], "sonra": Y[c][0]["tool_id"]}
        for c in E
        if c in Y and E[c][0]["tool_id"] != Y[c][0]["tool_id"]
    ]
    e_kod = {(p["adres"], p["kod"]) for p in eski["planlanamayan"]}
    yeni_pl = []
    for p in yeni["planlanamayan"]:
        c = (p["adres"], p["kod"])
        if c not in e_kod and {"adres": c[0], "kod": c[1]} not in yeni_pl:
            yeni_pl.append({"adres": c[0], "kod": c[1]})
    y_adres = {p["adres"] for p in yeni["planlanamayan"]}
    kurtulan = list(dict.fromkeys(p["adres"] for p in eski["planlanamayan"] if p["adres"] not in y_adres))
    return {
        "eklenen": eklenen,
        "cikan": cikan,
        "takimi_degisen": takimi_degisen,
        "yeni_planlanamayan": yeni_pl,
        "kurtulan": kurtulan,
        "sure_farki": sum(s["sure"] for s in yeni["islemler"]) - sum(s["sure"] for s in eski["islemler"]),
        "takim_degisimi_farki": int(yeni["takim_degisimi"]) - int(eski["takim_degisimi"]),
    }


# ---------------------------------------------------------------- doğrulama ve kontroller


def _carpisma(c) -> dict:
    d = dataclasses.asdict(c) if dataclasses.is_dataclass(c) else dict(c)
    return json.loads(json.dumps(d, default=float))


def dogrulama_sozlugu(check: PlanCheck) -> dict:
    """`PlanCheck` → JSON sözlüğü (çarpışmalar dahil)."""
    return {
        "ok": bool(check.ok),
        "collisions": [_carpisma(c) for c in check.collisions],
        "removed_volume": float(check.removed_volume),
        "rest_volume": float(check.rest_volume),
        "gouge_volume": float(check.gouge_volume),
        "expected_rest": float(check.expected_rest),
        "total_time": float(check.total_time),
    }


def _kontrol(kimlik, baslik, deger, birim, durum, aciklama, spec) -> dict:
    return {
        "kimlik": kimlik,
        "baslik": baslik,
        "deger": deger,
        "birim": birim,
        "durum": durum,
        "aciklama": aciklama,
        "spec": spec,
    }


def _cevre(noktalar: list) -> float:
    if len(noktalar) < 2:
        return 0.0
    p = np.asarray(noktalar, dtype=float)
    return float(np.linalg.norm(np.diff(np.vstack([p, p[:1]]), axis=0), axis=1).sum())


def izgara_siniri(P: dict) -> float:
    """SPEC 29 §7 ızgara hata sınırı Σ P·Δ·H [mm³], `ozellikler` geometrisinden.

    Freze: alan özelliklerinde (dış + ada çevreleri)·(z_ust − z_alt), deliklerde π·D·derinlik; Δ = 0.5.
    Torna: profil yüzeyi Σ 2π·x̄·ℓ (dönel yüzey alanı); Δ = 0.25.
    """
    torna = P["tur"] == "torna"
    D = HUCRE_TORNA if torna else HUCRE_FREZE
    S = 0.0
    for oz in P["ozellikler"]:
        g = oz.get("geometri") or {}
        if "profil" in g:
            p = np.asarray(g["profil"], dtype=float)
            if len(p) >= 2:
                ell = np.linalg.norm(np.diff(p, axis=0), axis=1)
                S += float((2 * math.pi * 0.5 * (p[1:, 0] + p[:-1, 0]) * ell).sum()) * D
        elif "dis" in g:
            H = g["z_ust"] - g["z_alt"]
            S += (_cevre(g["dis"]) + sum(_cevre(a) for a in g["adalar"])) * D * H
        elif "D" in g:
            S += math.pi * g["D"] * D * g["derinlik"]
    return S


def _sessiz_atlama(P: dict) -> dict:
    adresler = [oz["adres"] for oz in P["ozellikler"]]
    kodlar = {p["adres"]: p["kod"] for p in P["planlanamayan"]}
    gerekli = {a for s in P["islemler"] for a in grup_ac(s["feature"])} | set(kodlar)
    sorun = sorted(gerekli - set(adresler))
    sorun += sorted({a for a in adresler if adresler.count(a) > 1})
    for oz in P["ozellikler"]:
        if oz["durum"] == "planlandi" and not oz["islemler"]:
            sorun.append(oz["adres"])
        elif oz["durum"] == "planlanamadi" and oz["adres"] not in kodlar:
            sorun.append(oz["adres"])
    if sorun:
        aciklama = "Ne planlanan ne planlanamayan (ya da eşlemesi bozuk) özellik: " + ", ".join(sorun)
        return _kontrol("sessiz_atlama", "Sessiz atlama", len(sorun), "adet", "hata", aciklama, "SPEC 29")
    aciklama = f"{len(adresler)} özelliğin her biri planlandı ya da gerekçesiyle planlanamadı"
    return _kontrol("sessiz_atlama", "Sessiz atlama", 0, "adet", "tamam", aciklama, "SPEC 29")


def kontroller(plan_sozluk: dict) -> list[dict]:
    """SPEC 47 Plan kontrolleri; doğrulama yoksa doğrulama kontrolleri listede yoktur (sahte "tamam" yok)."""
    P = plan_sozluk
    out = [_sessiz_atlama(P)]
    n = len(P["planlanamayan"])
    if n:
        aciklama = ", ".join(f"{p['adres']}: {p['metin']}" for p in P["planlanamayan"])
        out.append(_kontrol("planlanamayan", "Planlanamayan", n, "adet", "uyari", aciklama, "SPEC 29"))
    else:
        out.append(
            _kontrol("planlanamayan", "Planlanamayan", 0, "adet", "tamam", "Hepsi planlandı", "SPEC 29")
        )
    d = P.get("dogrulama")
    if d is not None:
        c = len(d["collisions"])
        out.append(
            _kontrol(
                "dogrulama_carpma",
                "Simülasyon: çarpışma",
                c,
                "adet",
                "hata" if c > 0 else "tamam",
                f"{c} çarpışma kaydı" if c else "Çarpışma yok",
                "SPEC 29",
            )
        )
        g = d["gouge_volume"]
        out.append(
            _kontrol(
                "dogrulama_cakma",
                "Simülasyon: çakma",
                g,
                "mm³",
                "hata" if g > CAKMA_TOL else "tamam",
                f"Parçaya {g:.3f} mm³ çakma" if g > CAKMA_TOL else "Çakma yok",
                "SPEC 29",
            )
        )
        fark = d["rest_volume"] - d["expected_rest"]
        sinir = izgara_siniri(P)
        icinde = abs(fark) <= sinir
        aciklama = f"Kalan − beklenen = {fark:.3f} mm³; ızgara sınırı {sinir:.3f} mm³"
        if not icinde and P["planlanamayan"]:
            aciklama += f" (planlanamayan {len(P['planlanamayan'])} özellik kalan malzemeye girer)"
        out.append(
            _kontrol(
                "kalan_malzeme",
                "Kalan malzeme",
                fark,
                "mm³",
                "tamam" if icinde else "uyari",
                aciklama,
                "SPEC 29",
            )
        )
    t = int(P["takim_degisimi"])
    out.append(
        _kontrol("takim_degisimi", "Takım değişimi", t, "adet", "tamam", f"{t} takım değişimi", "SPEC 29")
    )
    return out


# ---------------------------------------------------------------- kütüphane ve ağ


def kutuphane_suz(lib: ToolLibrary, kapali: frozenset[int]) -> ToolLibrary:
    """`kapali` kimlikli takımlar çıkarılmış yeni kütüphane; `lib` değişmez. Bilinmeyen kimlik → CamError."""
    ids = {t.id for t in lib.tools}
    bilinmeyen = sorted(set(kapali) - ids)
    if bilinmeyen:
        raise CamError(f"Kütüphanede olmayan takım kimliği: {bilinmeyen}")
    return ToolLibrary([t for t in lib.tools if t.id not in kapali])


def ag_ikili(V, T) -> bytes:
    """Parça ağı (SPEC 25 biçimi): başlık `uint32` nv, nt; `float32[nv·3]`, `uint32[nt·3]`."""
    V = np.asarray(V, dtype="<f4").reshape(-1, 3)
    T = np.asarray(T).reshape(-1, 3)
    if len(T) and (T.min() < 0 or T.max() >= len(V)):
        raise CamError("Parça ağı: üçgen indisi köşe sayısının dışında")
    baslik = np.array([len(V), len(T)], dtype="<u4")
    return baslik.tobytes() + V.tobytes() + T.astype("<u4").tobytes()


def ag_coz(veri: bytes) -> tuple[np.ndarray, np.ndarray]:
    """`ag_ikili`'nin tersi: (V (nv, 3) float32, T (nt, 3) uint32)."""
    nv, nt = (int(x) for x in np.frombuffer(veri, dtype="<u4", count=2))
    V = np.frombuffer(veri, dtype="<f4", count=3 * nv, offset=8).reshape(nv, 3).astype(np.float32)
    T = np.frombuffer(veri, dtype="<u4", count=3 * nt, offset=8 + 12 * nv).reshape(nt, 3).astype(np.uint32)
    return V, T


def _ters_cevir(V: np.ndarray, T: np.ndarray, stok: Stock) -> tuple[np.ndarray, np.ndarray]:
    """SPEC 29 §5 bağlama 2: stok merkezinden geçen X'e paralel eksen etrafında 180°."""
    yc, zc = (stok.ymin + stok.ymax) / 2, (stok.zmin + stok.zmax) / 2
    W = np.column_stack([V[:, 0], 2 * yc - V[:, 1], 2 * zc - V[:, 2]])
    return W, T  # 180° dönme: yön korunur, üçgen sırası aynı


# ---------------------------------------------------------------- oturum


def _parametreler(op, lib: ToolLibrary) -> dict[str, float]:
    p = {"D": float(lib.get(op.tool_id).D), "F": float(op.spindle.F), "rpm": float(op.spindle.n)}
    if op.a_p is not None:
        p["a_p"] = float(op.a_p)
    if op.stepover is not None:
        p["stepover"] = float(op.stepover)
    return p


def _parmak_izi(*parca) -> str:
    return hashlib.sha256(json.dumps(parca, sort_keys=True, default=str).encode()).hexdigest()


@dataclass
class PlanOturumu:
    """Bir örneğin sunucudaki durumu: girdi, kapalı takımlar, seçenekler, önbellekli plan ve doğrulama.

    `secenekler`: örnek seçeneklerinin üstüne yazılan değerler ("Ne olurdu?"). Plan ve doğrulama, girdinin
    parmak izine (kapalı takımlar + seçenekler) göre bellekte tutulur.
    """

    girdi: PlanGirdisi
    kapali: frozenset[int] = frozenset()
    secenekler: dict[str, Any] = field(default_factory=dict)
    _planlar: dict[str, Any] = field(default_factory=dict, init=False, repr=False)
    _dogrulamalar: dict[str, Any] = field(default_factory=dict, init=False, repr=False)
    _profil: Any = field(default=None, init=False, repr=False)

    # ---- yardımcılar

    def _etkin(self, secenekler: dict[str, Any] | None = None) -> dict[str, Any]:
        s = self.secenekler if secenekler is None else secenekler
        return {**self.girdi.secenekler, **s}

    def _iz(self, kapali: frozenset[int], secenekler: dict[str, Any]) -> str:
        return _parmak_izi(self.girdi.ad, sorted(kapali), self._etkin(secenekler))

    def _planla(self, kapali: frozenset[int], secenekler: dict[str, Any]):
        iz = self._iz(kapali, secenekler)
        if iz in self._planlar:
            return self._planlar[iz]
        g = self.girdi
        lib = kutuphane_suz(g.lib, kapali)
        s = self._etkin(secenekler)
        if g.tur == "torna":
            from cam.plan_turn import TurnOptions, plan_turn

            if self._profil is None:
                from cam.turn_profile import turn_profile

                self._profil = turn_profile(g.part)
            tp = self._profil
            plan = plan_turn(
                tp.outer, g.stok, lib, g.malzeme, _secenek_nesnesi(TurnOptions, s), inner=tp.inner
            )
        else:
            from cam.plan import MillOptions, plan_mill, plan_mill_features

            opt = _secenek_nesnesi(MillOptions, s)
            if g.part is None:
                plan = plan_mill_features(g.features, g.part_zmin, g.stok, lib, g.malzeme, options=opt)
            else:
                plan = plan_mill(g.part, g.stok, lib, g.malzeme, options=opt)
        self._planlar[iz] = plan
        return plan

    def _json(self, plan, dogrulama=None) -> dict:
        g = self.girdi
        return plan_json(g.ad, plan, g.lib, self.kapali, self._etkin(), dogrulama, g.takim_degistirme)

    # ---- arayüz

    def plan(self) -> MillPlan | TurnPlan:
        """Güncel girdiyle plan (önbellekli; aynı girdi yeniden hesaplanmaz)."""
        return self._planla(self.kapali, self.secenekler)

    def json(self) -> dict:
        """Güncel `Plan` sözlüğü; bu girdi için doğrulama yapılmışsa `dogrulama` dolu."""
        return self._json(self.plan(), self._dogrulamalar.get(self._iz(self.kapali, self.secenekler)))

    def ne_olurdu(
        self,
        takim_kapat: list[int] = (),
        takim_ac: list[int] = (),
        secenek: dict[str, Any] | None = None,
    ) -> dict:
        """Durumu değiştirir, yeniden planlar: `{"plan": Plan, "fark": Fark}`. Hata → durum değişmez."""
        kutuphane_suz(self.girdi.lib, frozenset(takim_ac))  # bilinmeyen kimlik → CamError
        kapali = (self.kapali | frozenset(takim_kapat)) - frozenset(takim_ac)
        secenekler = {**self.secenekler, **(secenek or {})}
        eski = self.json()
        self._planla(kapali, secenekler)  # hata → CamError, durum değişmedi
        self.kapali, self.secenekler = kapali, secenekler
        yeni = self.json()
        return {"plan": yeni, "fark": plan_farki(eski, yeni)}

    def dogrula(self) -> dict:
        """`verify_mill` / `verify_turn` (parmak izine göre önbellekli); dönen `Plan`'da `dogrulama` dolu."""
        import cam.plan_verify as pv

        plan = self.plan()
        iz = self._iz(self.kapali, self.secenekler)
        if iz not in self._dogrulamalar:
            if self.girdi.tur == "torna":
                self._dogrulamalar[iz] = pv.verify_turn(plan, cell=HUCRE_TORNA)
            else:
                if self.girdi.part is None:
                    raise CamError(f"'{self.girdi.ad}': parça yok (özellik kaydından plan); doğrulanamaz")
                self._dogrulamalar[iz] = pv.verify_mill(plan, self.girdi.part, cell=HUCRE_FREZE)
        return self._json(plan, self._dogrulamalar[iz])

    def gcode(self, program: int, lehce: str | None = None, sogutma: str | None = None) -> dict:
        """İndirilecek program: `{dosya, satirlar, dogrulandi}`. Takımların örnek olduğu metinde yazar.
        `sogutma` "M8" / "M7" → soğutma satırlarıyla (AT11); None → soğutmasız."""
        programlar = _gcode(self.plan(), self.girdi.lib, self.girdi.takim_degistirme, lehce, sogutma)
        if not 0 <= program < len(programlar):
            raise CamError(f"'{self.girdi.ad}' planında {program + 1} numaralı program yok")
        d = self._dogrulamalar.get(self._iz(self.kapali, self.secenekler))
        tamam = d is not None and bool(d.ok)
        notlar = [ORNEK_TAKIM_NOTU] + ([] if tamam else [DOGRULANMADI_NOTU])
        if n := len({u.feature for u in self.plan().unplanned}):
            notlar.append(f"PLANLANAMAYAN OZELLIK SAYISI: {n}")
        return {
            "dosya": f"{self.girdi.ad}-{program + 1}{'' if tamam else '-dogrulanmadi'}.nc",
            "satirlar": _notlu(programlar[program], notlar),
            "dogrulandi": tamam,
        }

    def isler(self, bag: int) -> tuple[str, Any]:
        """Bağlama `bag`'ın iş adı ve SPEC 24 `IsTanimi`'si (torna: `TornaIsi`); bilinmeyen → CamError."""
        g, plan = self.girdi, self.plan()
        torna = g.tur == "torna"
        n = 1 if torna else len(plan.setups)
        if isinstance(bag, bool) or not isinstance(bag, int) or not 0 <= bag < n:
            raise CamError(f"'{g.ad}' planında bağlama {bag!r} yok (0..{n - 1})")
        ad = f"{g.ad}-{bag + 1}"
        ops = [op for op in plan.ops if torna or op.setup == bag]
        if torna:
            from tezgah import torna as tz

            islemler = [
                tz.TornaIslem(anahtar=op.kind, ad=op.name, op=op.op, parametreler=_torna_parametreleri(op))
                for op in ops
            ]
            tanim = tz.TornaIsi(
                ad=ad,
                kurulum=plan.setup,
                malzeme=g.malzeme,
                islemler=islemler,
                spindle=TORNA_SPINDLE,
                tool_change=g.takim_degistirme or TORNA_TAKIM_DEGISTIRME,
                parca=g.part,
            )
            return ad, tanim
        from tezgah import kopru

        islemler = [
            kopru.Islem(anahtar=op.kind, ad=op.name, op=op.op, parametreler=_parametreler(op, g.lib))
            for op in ops
        ]
        ag = None
        if g.part is not None:
            V, T = g.part.mesh(AG_TOL)
            if bag == 1:
                V, T = _ters_cevir(np.asarray(V, dtype=float), np.asarray(T), plan.setups[0].stock)
            ag = (np.asarray(V, dtype=float), np.asarray(T))
        tanim = kopru.IsTanimi(
            ad=ad,
            kurulum=plan.setups[bag],
            malzeme=g.malzeme,
            islemler=islemler,
            parca_ag=ag,
            boy_ofsetleri=_boy_ofsetleri(ops, g.lib, kopru.IsTanimi.dialect),
            notlar=(ORNEK_TAKIM_NOTU,),
        )
        return ad, tanim


def _boy_ofsetleri(ops, lib: ToolLibrary, dialect) -> dict[int, float] | None:
    """Plan'ın kendi programındaki (`MillPlan.gcode`) GRBL boy farkları: ΔL_n = L_n − L_ilk.

    Referans bağlamanın ilk takımıdır (Z sıfırı onunla alınır). GRBL dışı lehçede None: boy telafisi
    tezgâhın takım tablosundadır. Freze'ye aktarılan iş böylece iş sıfırı (G54 …) ve takım başına
    `G43.1` ile yazılır; Plan'dan inen programla aynı satırları taşır.
    """
    from cam.gcode import GRBL
    from cam.tool_length import length_offsets

    if dialect.name != GRBL.name:
        return None
    ids = list(dict.fromkeys(op.tool_id for op in ops))
    return length_offsets(lib, ids, ref_id=ids[0])


def _torna_parametreleri(op) -> dict[str, float]:
    sf = op.spindle
    p = {} if sf is None else {"F": float(sf.F), "rpm": float(sf.n)}
    if op.a_p is not None:
        p["a_p"] = float(op.a_p)
    return p


def _secenek_nesnesi(Opt, s: dict[str, Any]):
    """Seçenek dataclass'ı; bilinmeyen alan → CamError (çekirdeğin kendi doğrulaması dataclass'ta)."""
    adlar = {f.name for f in dataclasses.fields(Opt)}
    bilinmeyen = sorted(set(s) - adlar)
    if bilinmeyen:
        raise CamError(f"Bilinmeyen plan seçeneği: {bilinmeyen} (geçerli: {sorted(adlar)})")
    return Opt(**s)
