# SPEC AT1: Kılavuz çekme ve havşa planlama

> **Durum: ONAYLANDI** (kullanıcı, 2026-12-28 05:11 UTC, yazılı: "Atölye dalgası AT1–AT11 taslaklarını önerilen kararlarla onaylıyorum."). Kararlar önerilen seçeneklerle kapandı. Kullanıcının yazılı onayı olmadan kesinleşmez.
> Depo: heylit/CORE-3D, main 4dacb13. Paket: `cam/` (yalnız `cam/plan.py`). Test klasörü: `tests/cam/`.
> Dayanır: SPEC 04b (`TapOp` G84, `DwellDrillOp` G82), SPEC 29 (işlem planı). Arayüz değişikliği yok.
> **Sıra:** AT2 ile aynı fonksiyona (`_Plan.holes`) dokunur. AT2 önce birleşir, AT1 PR'dan önce main'i merge eder.

## Sorun (doğrulandı)
`cam/plan.py:512-515`: delik kaydında `csk_d > 0` ise `havsa_takimi_yok`, `thread` doluysa `kilavuz_cevrimi_yok`
ile plan reddediliyor. Takım türleri (`ToolKind.CHAMFER`, `ToolKind.TAP`; `Tool.tip_angle`, `tip_d`, `pitch`,
`lead`) ve op'lar (`DwellDrillOp`, `TapOp`) main'de zaten var; yalnız plan bunları bağlamıyor.

## Kapsam
1. **Havşa:** `csk_d > 0` olan delik için kütüphaneden `CHAMFER` takımı seçilir: `tip_angle == csk_angle`
   (±1e-6), `D ≥ csk_d`, `tip_d < d`. Op: `DwellDrillOp` (G82), bekleme `MillOptions.csk_dwell` (yeni alan,
   varsayılan 0,2 s). Dalma derinliği girişten:
   `h = (csk_d − tip_d) / (2·tan(φ/2))`, `z = z_e − h`.
2. **Kılavuz:** `thread` dolu delik için `TAP` takımı: `pitch == hole.pitch`, `D == thread_d` (±1e-6).
   Op: `TapOp` (G84), `F = S·P` (SPEC 04b). Kılavuz ucunun derinliği (Karar K1):
   kör delikte `z_tap = z_e − (thread_depth + lead·P)`; `thread_depth + lead·P > depth` → `dis_derinligi_yetmiyor`.
   Boydan boya delikte `z_tap = z_e − depth − lead·P` (taşma payı AT2 kuralıyla kısılır).
3. **Sıra:** aynı delikte matkap → havşa → kılavuz. Op sıralaması mevcut kuralla (büyük çap önce) değil, bu
   sırayla; takımlar kendi içinde gruplanır (aynı takımın delikleri tek op).
4. **Hata kodları:** uygun takım yoksa `havsa_takimi_yok` / `kilavuz_takimi_yok` (yeni) planlanmamış listesine
   girer; `kilavuz_cevrimi_yok` artık üretilmez ama `FAIL_CODES`'ta kalır (geri uyum).
5. Sinumerik / Heidenhain post'u G82/G84 yazamaz; bu SPEC onları değiştirmez (AT4 / AT5). Fanuc/Haas profilleriyle
   uçtan uca çalışır.

## Kabul kriterleri ve analitik testler
- **K1** Havşa Ø12, φ = 90°, `tip_d = 0` → `z = z_e − 6,000` (±1e-9). φ = 82°, `tip_d = 2`, Ø10 →
  `h = 4 / tan 41° = 4,6015` (±1e-4).
- **K2** M8 (P = 1,25), kılavuz `lead = 2`, `thread_depth = 12`, `depth = 15` → `z_tap = z_e − 14,5`; F = S·1,25
  (tam eşitlik, `feed_decimals` yuvarlamasıyla).
- **K3** Aynı örnekte `depth = 14` → plan `dis_derinligi_yetmiyor` ile reddeder, op üretilmez.
- **K4** Uygun takım yoksa (`pitch` 1,0 olan kılavuz, delik 1,25) → `kilavuz_takimi_yok`; φ uyuşmayan havşa →
  `havsa_takimi_yok`.
- **K5** Sıra: bir delikte op sırası `delik` < `havsa` < `kilavuz`; aynı takımlı iki delik tek op.
- **K6** `_plan_ornekler.py` örneği (havşalı + M8 delikli blok) Fanuc profiliyle `post` + `read_program`
  gidiş-dönüşünden geçer; simülasyonda (SPEC 05) çarpışma yok.
- **K7** Havşasız/dişsiz parçalarda plan çıktısı değişmez (mevcut testler yeşil).

## Kararlar (kullanıcıya)
- **K1 Kılavuz derinliği** (önerilen): `thread_depth` tam diş boyudur, uç payı `lead·P` eklenir. Alternatif:
  `thread_depth` uç dahil boydur (daha az güvenli, mastar derinliği eksik kalabilir).
- **K2 Havşa bekleme** 0,2 s varsayılan (önerilen) ya da 0.
