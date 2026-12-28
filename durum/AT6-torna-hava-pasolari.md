# DURUM — SPEC AT6 torna-hava-pasolari

Dal: `claude/project-thread-cwemtu` · Oturum: bulut (test)

## Sıradaki adım
Ayrı bir kodlayıcı oturumu `cam/lathe_ops.py` `rough()`'u düzeltir ve bu dalın test commit'ini cherry-pick eder; test dosyasına dokunmaz. xfail işaretlerini kod geldikten sonra test oturumu kaldırır.

## Test durumu
| Tarih | Geçen | Kalan | Not |
|---|---|---|---|
| 2026-12-28 | 10 | 11 xfail (strict) | Testler yazıldı, kod yok. K2 ve K4 bugün de geçer (düzeltme bunları bozmamalı) |

## Son oturum
**2026-12-28** (test oturumu)
- Onaylı metin `specs/AT6-torna-hava-pasolari.md`'ye kondu.
- `tests/cam/test_at6_hava_pasolari.py` + `tests/cam/data/at6_kaba_onceki.json` (düzeltme öncesi `rough()` çıktısı, main 933c397).
- Sorun yeniden üretildi: SPEC 29 örneğinde `dis_kaba`'da x = 8, 6, 4, 2 pasoları Z61 → Z60.2 havada; kontur alın ofsetini (Z60.2, x −0,8 → 9,2) G1 ile geçiyor. İç kaba örneği (ağızda halka alın, `IC_ON`): 5 hava pasosu.
- Elle düzeltilmiş bir `rough` ile (hava pasoları silinir, kontur hava öneki G0) bütün testler geçti; yani testler tutarlı bir çözüme izin veriyor.

## Testlerin SPEC okuması (kodlayıcı için)
- Kapsam 2 / K4: kontur alın ofseti boyunca (x'te ilerleyen, tamamen z ≥ zmax) G1/G2/G3 yasak. SPEC 20'nin eksenel giriş G1'i (G0 F → G1 C0) serbest; mevcut `test_k10_rough_kontur_pasosu_tip_path_ile_birebir[yay]` havadaki bu G1'i istiyor. Ama giriş G1'i tek başına havada bir koşu olarak kalırsa K1 düşer: giriş, havada olmayan ilk kontur hareketine bitişik olmalı.
- K3: "geri çekme" = 45° geri çekilme hareketinin yol boyu √2·e; süre farkı boyuna pasolar üzerinden (SPEC 22 `lathe_move_time`, sabit devir). Ayrıca simülasyon toplam süresi `t1 < t0 − Δt` olmalı.
- K1 gerçek pasolar: kalan boyuna pasolar öncekiyle hareket hareket aynı (yalnız hava pasoları düşer).
- K5: iç kabada hem ön yüzün önünde hem delik içinde (x_P ≤ d/2) kalan paso yok.

## Açık sorular
_(yok)_
