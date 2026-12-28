# DURUM — SPEC AT2 boydan-boya-delik-tasmasi

Dal (test): `claude/project-thread-ympx41` · Oturum: bulut (test, dogrulayici)

## Sıradaki adım
Kod oturumu test commit'ini cherry-pick eder, `MillOptions.alt_bosluk` + `holes()` + bağlama denetimini yazar.
Kod commit'i gelince test oturumu `xfail` işaretlerini kodun ucunda kaldırır; kod oturumu o commit'i alır.

## Test durumu
| Tarih | Geçen | Kalan | Not |
|---|---|---|---|
| 2026-12-28 | 1 | 12 xfail(strict) | `tests/cam/test_at2_alt_bosluk.py`, K1–K5; kod yok |

## Kodlayıcıya notlar
- K1/K2 deliği stok altına indirir; bugün `cam/setups.py` `check_setup` bunu "ham malzemenin altına iniyor"
  diye reddeder (plan `baglama_carpismasi` yazar, delik op'u düşer). Kapsam 5 gereği bu denetim
  `alt_bosluk` kadar aşağıya izin vermeli; testler bunu dolaylı olarak ister.
- K1 "not yok" `delik_tasma_kisildi` için okundu; Kapsam 3 gereği `alt_bosluk_kullanildi` notu beklenir
  (değer = stock.zmin − z_dip).
- Kapsam 5'in "alt_bosluk'tan derin inerse sayar" yarısı için SPEC bir arayüz vermediğinden doğrudan test yok.

## Son oturum
**2026-12-28** — SPEC metni `specs/`'e kondu; testler yazıldı.
