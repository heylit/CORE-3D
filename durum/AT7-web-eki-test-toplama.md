# DURUM — SPEC AT7 [web] eki yokken test toplama hatası

Dal: `claude/project-thread-ba9007` · Oturum: bulut (yalnız test oturumu; kod tarafı yok)

## Sıradaki adım
PR CI'da (pytest + kapı) yeşil olunca birleşir. SPEC kapanır.

## Test durumu
| Tarih | Geçen | Kalan | Not |
|---|---|---|---|
| 2026-12-28 | `.[dev]`: `pytest --co` 10.827 test, 0 hata (önce 2 hata) | 0 | K1 |
| 2026-12-28 | `.[dev,web]`: iki dosya önce 13, sonra 13 test; 13 geçti | 0 | K2 |

## Son oturum
**2026-12-28 — AT7**
- `tests/tezgah/test_depo_kaydedici.py`, `tests/tezgah/test_torna_kayit_25.py`: modül başında,
  `tezgah.ekranlar` importundan önce `pytest.importorskip("fastapi", ...)`.
- Hata `main` 933c397 üzerinde `pip install -e ".[dev]"` ile yeniden üretildi (2 toplama hatası).
