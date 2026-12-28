# DURUM — SPEC AT6 torna-hava-pasolari

Dal: test `claude/project-thread-cwemtu`, kod `claude/project-thread-rx5rk3` · Oturum: bulut

## Sıradaki adım
Kod dalda (`claude/project-thread-rx5rk3`). Test oturumu xfail işaretlerini kodun ucunda kaldırır; kodlayıcı o commit'i cherry-pick eder, CI yeşil olunca PR birleşir.

## Test durumu
| Tarih | Geçen | Kalan | Not |
|---|---|---|---|
| 2026-12-28 | 10 | 11 xfail (strict) | Testler yazıldı, kod yok. K2 ve K4 bugün de geçer (düzeltme bunları bozmamalı) |
| 2026-12-28 | 21 (`--runxfail`) | 0 | Kod geldi: 11 xfail testi XPASS(strict); cam + uçtan uca 6298 geçti. Ortam kaynaklı (libGLU / gmsh, hız eşiği) hatalar main'de de var |

## Son oturum
**2026-12-28** (test oturumu)
- Onaylı metin `specs/AT6-torna-hava-pasolari.md`'ye kondu.
- `tests/cam/test_at6_hava_pasolari.py` + `tests/cam/data/at6_kaba_onceki.json` (düzeltme öncesi `rough()` çıktısı, main 933c397).
- Sorun yeniden üretildi: SPEC 29 örneğinde `dis_kaba`'da x = 8, 6, 4, 2 pasoları Z61 → Z60.2 havada; kontur alın ofsetini (Z60.2, x −0,8 → 9,2) G1 ile geçiyor. İç kaba örneği (ağızda halka alın, `IC_ON`): 5 hava pasosu.
- Elle düzeltilmiş bir `rough` ile (hava pasoları silinir, kontur hava öneki G0) bütün testler geçti; yani testler tutarlı bir çözüme izin veriyor.

**2026-12-28** (kod oturumu)
- `_rough_frame`: stok içindeki kesme boyu `min(C_f, zmax + r) − z_end ≤ 1e-6` olan boyuna paso (yaklaşma, kesme, 45° geri çekilme) üretilmiyor.
- `_contour`: burun merkezi tamamen `z ≥ zmax + r` veya `x ≥ X_s + r` yarı düzleminde kalan sınır parçaları G0, eksen eksen (önce X, sonra Z; torna yazıcısı çapraz G0 kabul etmez). İlk parça havadaysa eksenel giriş de G0. Çıkış tamamen stok dışındaysa G0.
- SPEC 29 örneği: `dis_kaba` 38 → 22 hareket.

## Testlerin SPEC okuması (kodlayıcı için)
- Kapsam 2 / K4: kontur alın ofseti boyunca (x'te ilerleyen, tamamen z ≥ zmax) G1/G2/G3 yasak. SPEC 20'nin eksenel giriş G1'i (G0 F → G1 C0) serbest; mevcut `test_k10_rough_kontur_pasosu_tip_path_ile_birebir[yay]` havadaki bu G1'i istiyor. Ama giriş G1'i tek başına havada bir koşu olarak kalırsa K1 düşer: giriş, havada olmayan ilk kontur hareketine bitişik olmalı.
- K3: "geri çekme" = 45° geri çekilme hareketinin yol boyu √2·e; süre farkı boyuna pasolar üzerinden (SPEC 22 `lathe_move_time`, sabit devir). Ayrıca simülasyon toplam süresi `t1 < t0 − Δt` olmalı.
- K1 gerçek pasolar: kalan boyuna pasolar öncekiyle hareket hareket aynı (yalnız hava pasoları düşer).
- K5: iç kabada hem ön yüzün önünde hem delik içinde (x_P ≤ d/2) kalan paso yok.

## Açık sorular
_(yok)_
