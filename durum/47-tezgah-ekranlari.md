# DURUM — SPEC 47 tezgah-ekranlari

Dal: `claude/spec-47-tezgah-ekranlari-59jujx` · Oturum: bulut

## Sıradaki adım
47a (Plan), 47b (Çok eksen), 47c (Analiz) kodu tamam. Açık: K24 / K25 Plan Playwright testi (`e2e_47.spec.ts`) yok;
bağımsız test oturumu yazmalı. `data-testid`: `plan-ornek`, `plan-ozellik` (`data-adres`, `data-durum`), `plan-fark`,
`fark-rozeti`, `plan-dogrula`, `plan-ac` (`data-bag`), `plan-gcode`, `torna-is-secici`; kanca `window.__tezgah.plan`.

## Test durumu
| Tarih | Geçen | Kalan | Not |
|---|---|---|---|
| 2026-10-18 | — | — | Yalnız SPEC metni; kod ve test yok |
| 2026-10-18 | 87 / 89 (47a, + vitest 11/11) | 2 | `test_plan_ac_torna` (SPEC 25 yok), `test_plan_ag` (test hatası) |

## Son oturum
**2026-10-18**
- SPEC 47 taslağı yazıldı: Plan (SPEC 29), Çok eksen (41–44), Analiz (11–13) ekranları; A3 ekran kaydından
  beklenen arayüz SPEC'te "Ekran kaydı (A3) beklentisi" bölümünde.
- Arayüz (`*/model.py`) değişikliği gerekmiyor; paylaşılan Tezgah dosyalarına dokunulmuyor.

- SPEC metni PR #74 ile `main`'e birleşti (6b043ca).
- 47a iskeleti: `tezgah/ekranlar/plan.py`, `plan_kopru.py`, `plan_ornekler.py`, `tezgah/arayuz/src/ekranlar/plan_yardim.ts`.
  `plan.ts` (EkranModulu) A3'ün `tip.ts`'i gelince kod commit'inde eklenir (tsc kırılmasın diye).

- 47a kodu: köprü (`_plan_kopru.py`), örnekler (`_plan_ornekler.py`), uçlar (`plan.py`), ön yüz (`plan.ts`,
  `plan_yardim.ts`). Seçilen varsayılanlar: çakma `> 1e-9 mm³` → hata (SPEC 29 K12 gürültü sınırı); `kalan_malzeme`
  sınırı `ozellikler` geometrisinden Σ P·Δ·H (freze Δ = 0.5, torna Δ = 0.25); `plan_blogu`'nun `opens[0]`
  (`kesici_boy_yetmez`, SPEC 29 testinin onaylı varsayılanı) yüzünden `kalan_malzeme` `uyari`. Örnek torna
  takımlarına SPEC 22 için `edge_len` eklendi (uydurma). Takım boyu için freze takımlarına Ek A testlerindeki tutucu.

**2026-12-26** (dal `claude/project-thread-8fv49b`; SPEC 25 #48 + 47a #87 birlikte)
- 47a kodu yedekten alındı (`yedek/2026-10-18/taslak/spec47a-kod`, PR #158); test çakışması test oturumunun çözümüyle.
- Plan ön yüzü tamamlandı: sahne çerçevelenmiyor ve çizim istenmiyordu (boş görünüyordu), stil yoktu; G-code sekmesi,
  işlem şeridi, seçenekler (`n_max`, `rest`, `rpm_max`), köşe artığı etiketi. `/ornekler` satırına `parca` eklendi.
- Torna ekranı `#/torna?is=<ad>`'ı yok sayıp hep `kademeli_mil`'i açıyordu; plandan gelen iş artık açılıyor.
- Ctrl K ile torna / montaj parametresi: yama işaretçisi SPEC 37 biçimine çevrildi (`/kademeli_mil/...`); önceki yol
  422 veriyordu. Açılamayan torna işinde önceki işin yolu ve G-code'u ekranda kalmıyor.
- Kapsam kuralı (`test_pr_kapsami`) gereği SPEC 25'in `sahne_montaj.ts` (keskin kenar normalleri) ve `devir_serit.ts`
  (üst üste binen yazı) düzeltmeleri bu PR'da yok; ayrı PR'a kaldı.
- Plan işlerinin parametresi sunucuda değişmez; tornada salt okunur gösterilir.

**2026-12-26, 47d** (kapsam: kullanıcı onayı 14:09 UTC, karar kartı)
- Plan ekranı kullanıcının STEP parçasını açar: `_plan_yukle.py` (okuma, yön, ham malzeme payları), uçlar `/yukle`,
  `/{ad}/kurulum`, `/{ad}/gcode/{program}`. Parça yalnız bellekte; geçici dosya okuma bitince silinir.
- Testler ayrı oturumdan (`test_yukle.py`, `e2e_47d.spec.ts`; commit 153d019). PR 161 gerekir (ofset çökmesi).
- Kapsam dışı: kendi takım kütüphanesi, başka malzeme, bağlama elemanı, projeye kaydetme, STL.

## Açık sorular
_(yok; beşi de önerilerle kapandı)_
