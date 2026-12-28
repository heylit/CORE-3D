# SPEC AT5: Heidenhain delik çevrimleri (CYCL DEF 200 / 203 / 207)

> **Durum: ONAYLANDI** (kullanıcı, 2026-12-28 05:11 UTC, yazılı: "Atölye dalgası AT1–AT11 taslaklarını önerilen kararlarla onaylıyorum."). Kararlar önerilen seçeneklerle kapandı. Paket: `cam/post/format_heidenhain.py`, `cam/post/read_heidenhain.py`.
> Test: `tests/cam/`. Arayüz değişikliği yok. **Sıra:** AT3'ten sonra; AT4 ile paralel (dosyalar ayrı).

## Sorun (doğrulandı)
Heidenhain lehçesi de `canned_cycles=False` (`format_heidenhain.py:47`): delikler L satırlarıyla açılıyor, havşa ve
kılavuz yazılamıyor.

## Kapsam
AT4'ün Heidenhain karşılığı; `post(..., cycles=False)` parametresi ortak.
- G81/G82 → `CYCL DEF 200 DRILLING` (Q200 güvenlik mesafesi, Q201 derinlik (−), Q206 dalma ilerlemesi, Q202 dalma
  derinliği = |Q201|, Q210 = 0, Q203 yüzey koordinatı, Q204 2. güvenlik mesafesi, Q211 dipte bekleme).
- G83 → `CYCL DEF 203 UNIVERSAL DRILLING` (Q202 = Q, Q212 = 0, Q213 = 0 tam geri çekme).
- G84 → `CYCL DEF 207 RIGID TAPPING` (Q239 = P).
- Delik konumları: `L X.. Y.. R0 FMAX M99`. Q sıraları kodlayıcı tarafından HEIDENHAIN TNC 640 "Programming of
  Machining Cycles" kılavuzuyla doğrulanır [Muhtemel, kılavuz bu taslakta açılmadı].
- `read_heidenhain` bu çevrimleri kanonik harekete açar; tanımadığı Q değeri → `CamError`.

## Kabul kriterleri ve analitik testler
- **K1** `cycles=False` → çıktı bayt bayt aynı.
- **K2** 4 delik → bir `CYCL DEF 200`, dört `M99` satırı; Q201 = −(RFP − DP).
- **K3** CYCL 203, derinlik 20, Q202 = 6 → açılımda 4 dalma.
- **K4** Gidiş-dönüş AT4 K4 ile aynı ölçüt.
- **K5** CYCL 207'de Q239 = 1,25 (M8).
