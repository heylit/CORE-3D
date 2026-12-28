# DURUM — SPEC 65a serbest-yuzey

Dal: `claude/project-thread-zea9um` (depo heylit/CORE-3D) · Oturum: bulut (kod)

## Nerede kaldı (2026-12-28)
- CORE-3D'de `claude/project-thread-8dzgzc` (iskelet + testler) üzerine test düzeltmesi 9f20714
  (`claude/project-thread-qqxkwb`, ayrı test oturumu) cherry-pick edildi, kod yaması
  (`claude/yarim-is-yamalari:spec-65a-kod.patch`) ayrı commit'te uygulandı, `main` merge edildi.
- SPEC 65a testleri: 73 geçti, 1 atlandı (gmsh yok).

## Sıradaki adım
1. PR'da pytest + kapi yeşilse birleştir.

## Test durumu
| Tarih | Geçen | Kalan | Not |
|---|---|---|---|
| 2026-12-28 | 73 | 0 | CORE-3D, test düzeltmesi 9f20714 + kod; 1 atlandı (gmsh) |
| 2026-10-18 | 68 | 2 | SPEC 65a testleri (ac2dc7b); kalan 2 test `part.bbox()` çağırıyor, `bbox` property (test düzeltmesi bekleniyor) |

## Son oturum
**2026-10-18**
- İskelet (185e0a0), kullanıcı onaylı K5/K6 düzeltmesi (26a8758), testler ayrı oturumdan (ac2dc7b → 4ed4cd5).
- `geometry/serbest.py`: ThruSections (loft), MakePipeShell (sweep), PointsToBSplineSurface; kalınlaştırma
  ofset yüzey + regle yan yüzler + dikiş ile kurulur (MakeThickSolid tek yüzde kabuk / ters hacim veriyor);
  kalınlık ≥ en küçük eğrilik yarıçapı → hata. Yüzeyle kesme `BRepAlgoAPI_Splitter`, taraf yüzey normaline göre.
- Kendini kesen sweep örneklemeyle yakalanır: yol boyunca 4ρ'dan uzak iki nokta 2ρ'dan yakınsa hata
  (ρ = profilin yol başlangıcına en uzak noktası). OCCT bu durumda geçerli katı döndürüyor.
- `agac.py`: Loft / Sweep / BSplineYuzey uygulayıcıları, JSON (yol, iç içe nokta ağı).
- `examples/65_tutamak.json`: blok + yay yollu sweep tutamak (V = 88973 mm³).

## Açık sorular
_(yok)_
