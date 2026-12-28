# DURUM — SPEC AT4 sinumerik-cevrimleri

Dal (test): `claude/project-thread-pqv87q` · Dal (kod, PR): henüz yok (AT3 birleştikten sonra) · Oturum: bulut

## Sıradaki adım
Kod oturumu AT3 birleşince başlar. Test commit'ini cherry-pick eder (squash yok), kodu yazar; 33 xfail testi
XPASS olunca test oturumu işaretleri kod dalının ucunda kaldırır.

## Test durumu
| Tarih | Geçen | Kalan | Not |
|---|---|---|---|
| 2026-12-28 | 7 yeşil koruma | 33 xfail(strict) | `tests/cam/test_at4_sinumerik_cevrim.py`, K1–K6; kod yok (main 328a7b4) |

## Kodlayıcıya notlar
- Parametre sırası Siemens 840D "G-code / Cycles programming" CYCLE81–84 tablolarından doğrulandı; SPEC'teki
  sıra kılavuzla aynı. CYCLE83 VARI = 1 talaş boşaltma (Siemens), DTB saniye (Fanuc'taki ms değil).
  RTP/RFP/DP mutlak, DPR artımlı, SDIS işaretsiz ve RFP'ye eklenir.
- Testler `post(..., cycles=True/False)` anahtar sözcüğünü bekler (Karar K1). `cycles` verilmeyince çıktı
  `tests/cam/data/at4_k1_altin.json` ile bayt bayt aynı kalmalı (bugün yeşil koruma).
- RFP = `stock_top` (testlerde 0), RTP: G98 → `safe_z`, G99 → R. CYCLE83'te FDEP = RFP − Q, DAM = Q.
- Okuyucu CYCLE83'ü Siemens anlamıyla açar: ilk dalma FDEP, sonra DAM adımları, son dalma DP
  (ISO G83'ün R'den başlayan derinliklerinden farklı; K4 yalnız dipleri ve konumları karşılaştırır).
- MCALL içindeki konum satırlarında Z yok; dört konumun hepsi `MCALL CYCLEnn(...)` ile kapanış `MCALL` arasında.
- CYCLE84: PIT = takım hatvesi, SST = devir, SDAC ∈ {3,4,5}, MPIT boş ya da 8; çıktıda M29 yok.
  Okumada çıkış (dipten R'ye) F = S·P ile G1.
- K5'in "AT1 örneği Sinumerik profiliyle uçtan uca geçer" yarısı AT1 kodu birleşmeden yazılamadı; AT1 sonrası ek test.
- Risk: AT3 (M8/M9) varsayılan çıktıyı değiştirirse altın dosya kırmızı olur. AT3'ün varsayılanı soğutmasız
  olmalı; değilse kullanıcıya sorulur, altın dosya sessizce yenilenmez.

## Son oturum
**2026-12-28** — SPEC metni `specs/`'e kondu; testler yazıldı (Siemens kaynağıyla parametre kontrolü).
