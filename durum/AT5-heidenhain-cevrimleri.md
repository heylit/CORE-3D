# DURUM — SPEC AT5 heidenhain-cevrimleri

Dal (test): `claude/project-thread-wwp91m` · Oturum: bulut (test, dogrulayici) · Test commit: `430f9a4` + `534a003`
Dal (kod): `claude/project-thread-rx5rk3` · Oturum: bulut (kodlayıcı)

## Sıradaki adım
Kod dalda. Test oturumu `xfail` işaretlerini kodun ucunda kaldırır; kod oturumu o commit'i alır, CI yeşilse PR birleşir.

## Test durumu
| Tarih | Geçen | Kalan | Not |
|---|---|---|---|
| 2026-12-28 | 7 koruma | 37 xfail(strict) | `tests/cam/test_at5_heidenhain_cevrim.py`; kod yok |
| 2026-12-28 | 44 (`--runxfail`) | 0 | Kod geldi: 37 XPASS(strict). cam + reference + uçtan uca + tezgah: kalan hatalar yalnız tezgah analiz ekranları (libGLU / gmsh), main'de de aynı |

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
**2026-12-28 — kod**
- `post(..., cycles=False)`; Heidenhain'de `True` → `HEIDENHAIN_CEVRIM` (canned_cycles, rigid_tap "g84"). ISO çevrimli dillerde etkisiz, çevrimsiz dillerde CamError.
- `format_heidenhain`: G81/G82 → `CYCL DEF 200 DRILLING`, G83 → `203 UNIVERSAL DRILLING`, G84 → `207 RIGID TAPPING`; Q satırları `~` devam satırı, yorumlu; her delik `L X Y R0 FMAX M99`. Q sırası TNC 640 "Cycle Programming" (892905-20) örnek bloklarıyla doğrulandı. Eşleme: Q203 = R, Q200 = 0, Q201 = dip − R, Q204 = G98'de başlangıç Z − R, G99'da 0; Q239 = F / S. Çevrimden sonra ilk kesme F'yi yeniden yazar (Q206 modal değil); M5/M30 M99 bloğuna değil ayrı `L Z` bloğuna.
- `read_heidenhain`: genel `~` devam satırları; 200/203/207 Q kümeleri (bilinmeyen / eksik Q, Q201 ≥ 0, Q395 ≠ 0, 203'te Q212/Q213 ≠ 0 → CamError); `M99` çevrimi kanonik harekete açar (dalmalar Q203'ten Q202 adımla).

**2026-12-28** — SPEC metni `specs/`'e kondu; testler yazıldı.

## Açık sorular
- AT4 de `post()`'a `cycles` ekleyecek: ikinci birleşen PR `cam/post/__init__.py`'deki çakışmayı çözer.
