# AT9 — mesafeli kesim fazlası: durum

- SPEC: atölye dalgası AT9 (onaylı 2026-12-28). Paket `geometry/extrude.py` (`extrude_cut`), testler `tests/geometry/test_extrude_at9.py`.
- Testler (test oturumu): 10 test. K1 için 4 test `xfail(strict=True)`; bugün ΔV = 600 mm³ (OCCT ile çalıştırıldı, beklenen 500).
  K2, K3, K4 ve "depth aşılmaz" koruma testi bugün yeşil, düzeltmeden sonra da yeşil kalmalı.
- Kod: yapılmadı. Kodlayıcı `extrude_cut`'ı düzeltir; test oturumu xfail işaretlerini kodlayıcının ucunda kaldırır, kodlayıcı cherry-pick eder.
- Kod (kodlayıcı oturumu, 2026-12-28): `extrude_cut` mesafeli kesimde önce düzlemin üstündeki PAY şeridinin parçayla
  kesişimine bakar (`_ustte_malzeme`); malzeme varsa kesici tam `[düzlem, düzlem − depth·n]`, yoksa üstten PAY taşar.
  OCCT ile ölçüldü: z=10 → ΔV 500, z=20 → ΔV 500 / 11 yüz, z=30 → GeometryError. `depth=None` değişmedi.
- Test sorunu (kullanıcıya/test oturumuna bildirildi, testlere dokunulmadı): `test_k1_ters_normal_govde_ici` normal −Z ile
  `kare()` (u,v 15..25) kullanıyor; ydir = n × xdir = −Y olduğundan kare y ∈ [−25, −15]'e, yani bloğun dışına düşüyor
  ve kesim GeometryError veriyor. Kare `kare(15, −25)` olursa kod ΔV 500 ve beklenen kalanları veriyor.
