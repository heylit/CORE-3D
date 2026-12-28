# DURUM — SPEC AT3 Soğutma komutları (M8 / M9)

Dal: `claude/project-thread-ui7q6s` (bulut oturumunun verdiği dal adı) · Oturum: bulut (kod)

## Sıradaki adım
Test oturumu ("AT3 soğutma M8/M9 testleri") testleri commit'ler; bu dal o commit'i cherry-pick eder, pytest +
kapi yeşilse PR birleşir. AT4 / AT5 / AT11 bu PR'ı bekler.

## Test durumu
| Tarih | Geçen | Kalan | Not |
|---|---|---|---|
| 2026-12-28 | mevcut paket | — | Kod yazıldı; AT3 testleri henüz yok. `coolant=None` ile mevcut altın testler değişmedi (K1) |

## Son oturum
**2026-12-28 — kod**
- `cam/post/blocks.py`: `Coolant(kod)` bloğu ve `sogutma_kodu()` denetimi ("M7"/"M8"/None; GRBL'de M7 → CamError).
- `plan(..., coolant=None)`, `post(..., coolant=None)`: iş mili başlatmasından (duran milde `Spindle(S)`) hemen
  sonra `Coolant(kod)`; her `Spindle(None)` ve `End`'den hemen önce, soğutma açıksa `Coolant(None)`. Aynı takımda
  devir değişimi soğutmayı yinelemez.
- ISO / GRBL / Sinumerik: ayrı satır `M8` / `M7` / `M9`.
- Heidenhain: ayrı blok yazılmaz; `M8` ilk hareket bloğunda `M3`'ten sonra (`... FMAX M3 M8`), `M9` geri çekme
  bloğunda `M5` / `M30`'dan önce (`... FMAX M9 M5`). [Muhtemel] TNC 640 bir blokta birden çok M kabul eder;
  HEIDENHAIN kılavuzu bu oturumda açılmadı, SPEC 48 kuru çalıştırmasında doğrulanmalı.
- Torna: `post_lathe(..., coolant=None)` → `write_lathe(..., coolant=None)` (`cam/gcode/lathe.py`); `M8` iş mili
  satırından sonra ayrı satır, `M9` her `M5`'ten ve program sonundaki `M5 M30`'dan önce.
- Okuyucular: Sinumerik `M_OK` ve Heidenhain bayrakları M7/M8/M9 kabul eder; torna okuyucusuna M7 eklendi
  (M8/M9 zaten vardı); ISO okuyucusu zaten kabul ediyordu. Hiçbiri yola yansımaz.
- AT11 test oturumunun isteğiyle (koordinatör üzerinden): `cam.gcode.write(..., coolant=None)` aynı kuralı uygular
  (Tezgah Freze / Plan programları `write` ile yazılıyor). Plan yoluna geçilmedi: Haas'ta `_Writer` `M6`/`H1`,
  plan `M06`/`H01` yazıyor (önceden var olan fark); soğutma `_Writer`'a doğrudan eklendi. SPEC metni bunu
  söylemiyor; AT3 testleri kapsamaz, AT11 testleri kapsayacak.
- Kapsam dışı: `post5` / torna-freze (`millturn`) soğutma yazmaz.
