# DURUM — SPEC AT5 Heidenhain delik çevrimleri (kod)

Dal: `claude/project-thread-rx5rk3` · Oturum: bulut (kodlayıcı). Test dalı `claude/project-thread-wwp91m`.

## Sıradaki adım
Test oturumu xfail işaretlerini kod ucunda kaldırır; kodlayıcı o commit'i cherry-pick eder, CI yeşilse PR birleşir.

## Test durumu
| Tarih | Geçen | Kalan | Not |
|---|---|---|---|
| 2026-12-28 | AT5 44/44 (`--runxfail`) | 0 | 37 xfail testi XPASS(strict). cam + reference + uçtan uca + tezgah: kalan hatalar yalnız tezgah analiz ekranları (libGLU / gmsh), main'de de aynı |

## Son oturum
**2026-12-28 — kod**
- `post(..., cycles=False)`; Heidenhain'de `True` → `HEIDENHAIN_CEVRIM` (canned_cycles, rigid_tap "g84"). ISO çevrimli dillerde etkisiz, çevrimsiz dillerde CamError.
- `format_heidenhain`: G81/G82 → `CYCL DEF 200 DRILLING`, G83 → `203 UNIVERSAL DRILLING`, G84 → `207 RIGID TAPPING`; Q satırları `~` devam satırı, yorumlu; her delik `L X Y R0 FMAX M99`. Q sırası TNC 640 "Cycle Programming" (892905-20) örnek bloklarıyla doğrulandı. Eşleme: Q203 = R, Q200 = 0, Q201 = dip − R, Q204 = G98'de başlangıç Z − R, G99'da 0; Q239 = F / S. Çevrimden sonra ilk kesme F'yi yeniden yazar (Q206 modal değil); M5/M30 M99 bloğuna değil ayrı `L Z` bloğuna.
- `read_heidenhain`: genel `~` devam satırları; 200/203/207 Q kümeleri (bilinmeyen / eksik Q, Q201 ≥ 0, Q395 ≠ 0, 203'te Q212/Q213 ≠ 0 → CamError); `M99` çevrimi kanonik harekete açar (dalmalar Q203'ten Q202 adımla).

## Açık sorular
- AT4 de `post()`'a `cycles` ekleyecek: ikinci birleşen PR `cam/post/__init__.py`'deki çakışmayı çözer.
