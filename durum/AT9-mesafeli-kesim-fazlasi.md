# AT9 — mesafeli kesim fazlası: durum

- SPEC: atölye dalgası AT9 (onaylı 2026-12-28). Paket `geometry/extrude.py` (`extrude_cut`), testler `tests/geometry/test_extrude_at9.py`.
- Testler (test oturumu): 10 test. K1 için 4 test `xfail(strict=True)`; bugün ΔV = 600 mm³ (OCCT ile çalıştırıldı, beklenen 500).
  K2, K3, K4 ve "depth aşılmaz" koruma testi bugün yeşil, düzeltmeden sonra da yeşil kalmalı.
- Kod: yapılmadı. Kodlayıcı `extrude_cut`'ı düzeltir; test oturumu xfail işaretlerini kodlayıcının ucunda kaldırır, kodlayıcı cherry-pick eder.
