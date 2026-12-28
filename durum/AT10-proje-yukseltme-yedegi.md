# DURUM — SPEC AT10 Eski sürümlü proje kaydedilirken yedek

Dal: `claude/project-thread-dvhamw` · Oturum: bulut (kod)

## Sıradaki adım
Test oturumunun AT10 test commit'i cherry-pick edilecek; sonra CI yeşilse birleştirme.

## Test durumu
| Tarih | Geçen | Kalan | Not |
|---|---|---|---|
| 2026-12-28 | tests/tezgah + tests/fileio: 1663 | 18 | 18 kırmızı `tests/tezgah/ekranlar/test_ekran_uclari_analiz.py` içinde, main'de de aynı (AT10 ile ilgisiz) |

## Son oturum
**2026-12-28**
- `tezgah/ekranlar/kabuk.py` `_yukle`: `Proje(...)` yerine `dataclasses.replace(p, bolumler=..., onbellek={}, uyarilar=...)`;
  `goc` ve `kaynak_yol` taşınıyor.
- Elle deneme (`tests/fileio/goc/deneme-sema1.3dc`, deneme göç kaydıyla): aynı yola kayıtta yedek oluştu, SHA-256 özgünle aynı;
  ikinci kayıtta yeni yedek yok; farklı yola kayıtta yedek yok. Düzeltme olmadan main'de yedek oluşmuyor.

## Açık sorular
- K1 metni `<ad>.yedek` diyor; `fileio.proje._yedekle` gerçek adı `<kök>.sema<D>-<özet8>.3dc.yedek` (B1 §4). Test bu adı aramalı.
- Kurtarma "kurtar" seçeneği (`kurtarma_sec`) projeyi kurtarma dosyasından açar; `kaynak_yol` o dosya olduğundan yedek alınmaz. Kapsam dışı.
