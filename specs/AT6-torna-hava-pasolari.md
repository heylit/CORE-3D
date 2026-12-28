# SPEC AT6: Torna kabasında havada paso

> **Durum: ONAYLANDI** (kullanıcı, 2026-12-28 05:11 UTC, yazılı: "Atölye dalgası AT1–AT11 taslaklarını önerilen kararlarla onaylıyorum."). Kararlar önerilen seçeneklerle kapandı. Paket: `cam/lathe_ops.py` (`rough`). Test: `tests/cam/`. Arayüz değişikliği yok.

## Sorun (doğrulandı, çalıştırılarak)
`tests/cam/test_plan_turn.py` örneği (K10 profili, stok Ø32 × [−10, 62], alın 62 → 60) `plan_turn` ile:
`dis_kaba` op'unun 22 kesme hareketinden 11'i tamamen z > 60'ta. Örnek: `G0 X8 Z61 → G1 Z60.2 → G1 X8.5 Z60.7`;
alın alınmış stokun üstü z = 60 olduğu için bu pasolar hiç talaş kaldırmıyor (x = 10, 8, 6, 4, 2, −0,8 yarıçaplarında).
Neden: kaba profil finiş payı (δ = 0,2) kadar ötelenince ön yüz 60,2'ye çıkıyor; `rough()` pasoyu stok içindeki boyuna
bakmadan üretiyor.

## Kapsam
1. `rough()`: bir pasonun stok içindeki kesme boyu `≤ tol` (1e-6 mm) ise paso (yaklaşma, kesme, geri çekilme) üretilmez.
2. Kontur pasosu (δ paylı son paso) aynı kuralla kırpılır: tamamen stok dışındaki parçaları G0 ile geçilir.
3. Kaldırılan malzeme değişmez; yalnız süre kısalır.

## Kabul kriterleri ve analitik testler
- **K1** Yukarıdaki örnekte `dis_kaba`'da `min z ≥ 60` olan G1 pasosu yok.
- **K2** Kaldırılan hacim (SPEC 22 torna simülasyonu, ızgara sınırı içinde) düzeltmeden önceki ile aynı.
- **K3** Süre farkı analitik: kaldırılan her hava pasosu için `Δt = (z_başlangıç − z_bitiş)/(f·n) + geri çekme/f·n`;
  toplam fark simülasyon süresi farkına eşit (±1e-6 dk).
- **K4** Alın işlemi olmayan stokla (`zmax = 60`) çağrılan mevcut SPEC 20 `rough` testleri değişmez.
- **K5** İç kaba (`side="ic"`) için K1 karşılığı: boru stokta iç çapın içinde kalan paso yok.
