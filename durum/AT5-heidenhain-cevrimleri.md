# DURUM — SPEC AT5 heidenhain-cevrimleri

Dal (test): `claude/project-thread-wwp91m` · Oturum: bulut (test, dogrulayici) · Test commit: `430f9a4`

## Sıradaki adım
AT3 birleşince kod oturumu `430f9a4`'ü cherry-pick eder (squash yok), `post(..., cycles=)` + Heidenhain
çevrim yazımı + `read_heidenhain` açılımını yazar. Kod gelince test oturumu `xfail` işaretlerini kodun
ucunda kaldırır; kod oturumu o commit'i de alır.

## Test durumu
| Tarih | Geçen | Kalan | Not |
|---|---|---|---|
| 2026-12-28 | 7 koruma | 37 xfail(strict) | `tests/cam/test_at5_heidenhain_cevrim.py`; kod yok |

## Kılavuz kontrolü (test oturumu)
TNC 620/640 "Cycle Programming" (manualslib s. 73–74, 80, 84, 118–120; heidenhain.de PDF'i bu ağdan açılmadı):
- 200: Q200, Q201, Q206, Q202, Q210, Q203, Q204, Q211, Q395 — SPEC'teki sırayla aynı (+ Q395).
- 203: 200'ünkiler + Q212, Q213, Q205, Q208, Q256 (+ Q395). Dalmalar yüzeyden (Q203) ölçülür.
- 207: Q200, Q201, Q239 (+ sağ el), Q203, Q204 (TNC 640'ta + Q336). İlerleme yazılmaz.
- Pozitif derinlik çevrimi tersine çevirir: okuyucuda CamError bekleniyor.

## Kodlayıcıya notlar
- Bugün çevrimsiz Heidenhain G82'yi de yazamıyor (`Dwell` bloğu CamError). K1 gereği `cycles=False`
  bu davranışı korur; G82 yalnız `cycles=True` ile (`CYCL DEF 200`, Q211 = bekleme) yazılır.
- Yüzey (RFP) planda yok: testler yalnız Q203 + Q200 = R, Q203 + Q201 = dip, G98 → Q203 + Q204 =
  başlangıç Z, G99 → Q204 ≤ Q200 değişmezlerini ister. `stock_top` verilirse yüzey olarak kullanılabilir.
- Okuyucu testleri gerçek TNC biçimini okur: numarasız `  Q..=..  ;YORUM ~` devam satırları.
  Q395 = 1, bilinmeyen Q, eksik Q201, pozitif Q201, CYCL DEF'siz M99 → CamError ('satır <n>').
- 207 açılımı SPEC 04b G84 gibi: dibe G1, R'ye G1, F = S · |Q239|.
- K1 korumaları bugünkü çıktının SHA-256 özetini (main c66d5ba) tutar.

## Son oturum
**2026-12-28** — SPEC metni `specs/`'e kondu; testler yazıldı.
