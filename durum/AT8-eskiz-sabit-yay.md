# Durum — SPEC AT8: sabit yay eskiz çözücüsü

- 2026-12-28 test oturumu: `tests/sketch/test_at8_sabit_yay.py` yazıldı (14 test).
  - `xfail(strict=True)`: K1 ×4 (`IndexError`, bilinmeyensiz eskizde boş SVD), K2 "metin yayı adlandırır" ×1.
  - Bugün geçen korumalar: K1 `dof()` = 0, K2 `SketchError` + metinde artık 1, K2 tutmayan sabit kısıt,
    K3 (yalnız sabit nokta, boş eskiz), Kapsam 1 (denklemsiz serbest nokta → DOF 2).
- Kodlayıcı: `sketch/solver.py`; test dosyasına dokunmaz. Kod yeşil olunca test oturumu xfail işaretlerini kaldırır,
  kodlayıcı o commit'i cherry-pick eder.
- 2026-12-28 kod oturumu: `sketch/solver.py` — `_redundant` boş Jacobian'da (bilinmeyen ya da denklem yok)
  SVD'ye girmez; `_conflict` tutmayan yay iç koşulunu (`|ca| = |cb|`) yay kimliğiyle metne yazar.
  Yerelde 5 xfail işaretli test XPASS; `tests/sketch` geri kalanı yeşil. İşaret kaldırma test oturumunda.
