# AT11 — Tezgah bağlantıları: durum

- **2026-12-28 test oturumu:** `tests/tezgah/ekranlar/test_at11_baglantilar.py` (K1–K4). Kırmızılar
  `xfail(strict=True)`; referans testler (bugünkü taşma kısılması, parametresiz Plan programı, 404) yeşil.
- Testlerin sabitlediği arayüz: `IsTanimi.zaman_profili` (None varsayılan), `is_json()["sure_gercekci"]`,
  `GET /api/ekran/freze/{ad}/gcode?sogutma=yok|M8|M7`, Plan `.../gcode/{program}?sogutma=`, plan seçeneği
  `alt_bosluk`, arayüz metinleri "profil zaman verisi yok" ve "Parça altı boşluk".
- Bağımlılık: AT2 (`MillOptions.alt_bosluk`) ve AT3 (soğutma) birleşmeden kod yazılmaz.
- Açık nokta: AT3 soğutmayı `cam.post.post()` için tanımlar; Tezgah'ın Freze ve Plan programları
  `cam.gcode.write` ile yazılır. AT3 `write`'a soğutma eklemezse AT11 kodlayıcısı `tezgah/` dışına çıkamaz.
- 2026-12-28 ek: AT1/AT2 yeni not kodları (`uc_acisi_yok`, `alt_bosluk_kullanildi`) için sunucu `NOT_METNI` ve `plan_yardim.ts` metni testleri; K3 `alt_bosluk_kullanildi` notunu (değer b_tam − 3) da ister. İşaret kaldırılırken `plan_ortak.NOT_KODLARI` bu iki kodla genişletilir.
- Sıradaki: kodlayıcı oturumu (AT2 + AT3 birleşince); sonra test oturumu xfail işaretlerini kaldırır.
- 2026-12-28 kod oturumu: `IsTanimi.zaman_profili` + `is_json()["sure_gercekci"]` (`cycle_time`; örnek iş
  `ornek-fanuc-dik.json`), `kopru.program_satirlari(tanim, sogutma)`, Freze `GET /{ad}/gcode?sogutma=`,
  Plan `.../gcode/{program}?sogutma=` (`_plan_kopru._freze_sogutmali`: `MillPlan.gcode`'un `coolant`'lı eşi;
  `MillPlan.gcode`'a `coolant` eklenince kaldırılmalı, cam/ kapsam dışı), `NOT_METNI` + `plan_yardim.ts`
  iki yeni kod, arayüz: süre satırı, soğutma seçimi (varsayılan M8), "Parça altı boşluk (mm)".
  Yerelde 34 testten 33'ü XPASS. Açık: `test_k2_plan_sogutma_sayisi_is_mili_baslatma_sayisi[M7]` Plan'ın
  varsayılan GRBL programında M7 ister; AT3 GRBL'de M7'yi CamError ile reddeder (→ 422). Test oturumuna soruldu.
  "Tezgâha gönder" soğutmasız programı gönderir (SPEC 63 ucu; AT11 kapsamı indirilen program).
- 2026-12-28 test oturumu (kod 9c45d59 üstünde): xfail işaretleri kaldırıldı. Koordinatör kararı (AT3 onaylı
  metni korunur): Plan M7 sayımı `lehce=fanuc` ile; GRBL + M7 → 422 testi eklendi. `plan_ortak.NOT_KODLARI`
  AT2'nin iki not koduyla, `test_kopru.ANAHTARLAR` `sure_gercekci` ile genişletildi. tests/tezgah: 1540 geçti;
  kalan 18 kırmızı `test_ekran_uclari_analiz.py` ("İkili dizi sürümü"), main 933c397'de de kırmızı.
