# AT11 — Tezgah bağlantıları: durum

- **2026-12-28 test oturumu:** `tests/tezgah/ekranlar/test_at11_baglantilar.py` (K1–K4). Kırmızılar
  `xfail(strict=True)`; referans testler (bugünkü taşma kısılması, parametresiz Plan programı, 404) yeşil.
- Testlerin sabitlediği arayüz: `IsTanimi.zaman_profili` (None varsayılan), `is_json()["sure_gercekci"]`,
  `GET /api/ekran/freze/{ad}/gcode?sogutma=yok|M8|M7`, Plan `.../gcode/{program}?sogutma=`, plan seçeneği
  `alt_bosluk`, arayüz metinleri "profil zaman verisi yok" ve "Parça altı boşluk".
- Bağımlılık: AT2 (`MillOptions.alt_bosluk`) ve AT3 (soğutma) birleşmeden kod yazılmaz.
- Açık nokta: AT3 soğutmayı `cam.post.post()` için tanımlar; Tezgah'ın Freze ve Plan programları
  `cam.gcode.write` ile yazılır. AT3 `write`'a soğutma eklemezse AT11 kodlayıcısı `tezgah/` dışına çıkamaz.
- Sıradaki: kodlayıcı oturumu (AT2 + AT3 birleşince); sonra test oturumu xfail işaretlerini kaldırır.
