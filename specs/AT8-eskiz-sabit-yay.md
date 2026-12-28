# SPEC AT8: Merkezi ve iki ucu sabit yay eskiz çözücüsünü düşürüyor

> **Durum: ONAYLANDI** (kullanıcı, 2026-12-28 05:11 UTC, yazılı: "Atölye dalgası AT1–AT11 taslaklarını önerilen kararlarla onaylıyorum."). Kararlar önerilen seçeneklerle kapandı. Paket: `sketch/solver.py`. Test: `tests/sketch/`. Arayüz değişikliği yok.

## Sorun (doğrulandı, çalıştırılarak)
```python
Sketch(
    points={"c": Point(0, 0, True), "a": Point(10, 0, True), "b": Point(0, 10, True)},
    entities={"y": Arc("c", "a", "b")},
)
```
`solve()` → `IndexError` (`sketch/solver.py:209`, `_redundant`: `np.linalg.svd(J)[0]` boş dizide). Bilinmeyen
yok, Jacobian boş. CLAUDE.md altın kural 5 (sessiz/çirkin hata yok) ihlali.

## Kapsam
1. Bilinmeyen sayısı 0 ya da denklem sayısı 0 iken çözücü SVD'ye girmez.
2. Bilinmeyen yoksa: bütün denklemlerin artığı `≤ tol` → başarılı sonuç, serbestlik derecesi 0;
   değilse `SketchError` (hangi kısıt/öğe tutmuyor, artığı ile).
3. Sabit yayın kendi koşulu (|ca| = |cb|) örtük denklemse aynı kurala girer.

## Kabul kriterleri ve analitik testler
- **K1** Yukarıdaki eskiz (|ca| = |cb| = 10) → başarılı, DOF = 0, noktalar değişmez.
- **K2** `b = (0, 11)` sabit (|ca| = 10 ≠ 11) → `SketchError`, metinde artık 1,0 (±1e-9).
- **K3** Hiç öğesi olmayan, yalnız sabit noktalı eskiz → başarılı, DOF = 0.
- **K4** Mevcut `tests/sketch` testleri değişmez.
