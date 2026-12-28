# DURUM — SPEC AT2 boydan-boya-delik-tasmasi

Dal (test): `claude/project-thread-ympx41` · Dal (kod, PR): `claude/project-thread-8xe45z` · Oturum: bulut

## Sıradaki adım
Kod yazıldı (12 xfail testi XPASS). Test oturumu `xfail` işaretlerini kod dalının ucunda kaldırır; kod oturumu
o commit'i cherry-pick eder, PR CI'da yeşil olunca birleşir.

## Test durumu
| Tarih | Geçen | Kalan | Not |
|---|---|---|---|
| 2026-12-28 | 1 | 12 xfail(strict) | `tests/cam/test_at2_alt_bosluk.py`, K1–K5; kod yok |
| 2026-12-28 | 13 | 0 (12 XPASS strict) | kod commit'inden sonra; işaret kaldırılınca yeşil |

## Kodlayıcıya notlar
- K1/K2 deliği stok altına indirir; bugün `cam/setups.py` `check_setup` bunu "ham malzemenin altına iniyor"
  diye reddeder (plan `baglama_carpismasi` yazar, delik op'u düşer). Kapsam 5 gereği bu denetim
  `alt_bosluk` kadar aşağıya izin vermeli; testler bunu dolaylı olarak ister.
- K1 "not yok" `delik_tasma_kisildi` için okundu; Kapsam 3 gereği `alt_bosluk_kullanildi` notu beklenir
  (değer = stock.zmin − z_dip).
- Kapsam 5'in "alt_bosluk'tan derin inerse sayar" yarısı için SPEC bir arayüz vermediğinden doğrudan test yok.

## Son oturum
**2026-12-28** — SPEC metni `specs/`'e kondu; testler yazıldı.

**2026-12-28 (kod)**
- `MillOptions.alt_bosluk` (≥ 0, sonlu; yoksa `CamError`), `holes()`: `b = min(b_tam, z_e − depth − (zmin − alt_bosluk))`,
  `alt_bosluk_kullanildi` notu (değer = stock.zmin − z_dip). `alt_bosluk = 0` iken not metni dahil çıktı aynı.
- `check_setup(..., *, alt_bosluk=0.0)` ve `write(..., alt_bosluk=0.0)`: stok altı sınırı `zmin − alt_bosluk`.
  `MillPlan.alt_bosluk` alanı; `MillPlan.gcode` bağlama 1'de bunu geçirir (bağlama 2'de 0).
- Kapsam 5: `verify_mill` dexel simülasyonu stok dışını zaten boş sayar; buna ek olarak `zmin − alt_bosluk`'tan
  derine inen `DrillOp` için `Collision("tabla_carpma", ...)` döner (`plan_verify._tabla`). Doğrudan testi yok.

## Açık sorular
- `write(ops, setup=...)`'ı plan dışında çağıran yerler (Tezgah) `alt_bosluk` geçmezse taşan delik
  "ham malzemenin altına iniyor" hatası verir. Güvenli taraf; bağlantı AT11'in işi.
