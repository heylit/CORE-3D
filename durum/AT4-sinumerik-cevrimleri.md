# DURUM — SPEC AT4 sinumerik-cevrimleri

Dal (test): `claude/project-thread-pqv87q` · Dal (kod, PR): `claude/project-thread-ui7q6s` · Oturum: bulut

## Sıradaki adım
Kod yazıldı (main 7e0e65d üstünde, test 5480368 cherry-pick). Test oturumu 33 xfail işaretini kod dalının ucunda
kaldırır; kod oturumu o commit'i cherry-pick eder; pytest + kapi GitHub'da yeşilse PR birleşir.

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
**2026-12-28 — kod**
- `SINUMERIK_CEVRIM` (`cam/post/format_sinumerik.py`, SINUMERIK'in yanında; dialect.py'de değil, çünkü
  SINUMERIK orada tanımlı): canned_cycles = True, rigid_tap = "g84" (M29 yok).
- `post(..., cycles=False)`: True yalnız Sinumerik'te; başka dilde CamError. RFP = `stock_top`, verilmezse
  `setup.stock.zmax`; ikisi de yoksa çevrim yazımında CamError. `Cycle.pitch` alanı eklendi (G84 PIT).
- Biçim: `F<f>`, `MCALL CYCLE8x(...)`, her delik `X.. Y..` (ilk delik dahil), `MCALL`. CYCLE83:
  FRF = 1, VARI = 1; CYCLE84: SDAC = 3, SST = SST1 = devir, DTB / MPIT / POSS boş.
- Okuyucu: Siemens CYCLE83 azalma kuralı (s_k+1 = s_k − DAM, DAM'dan küçükse DAM), VARI 1 → R'ye boşaltma
  + `peck_clearance` (0,5) üstüne iniş, VARI 0 → 1 mm kırma; FRF ilk dalma ilerlemesine çarpan. CYCLE84 iniş
  ve çıkış G1, F = SST·PIT. Desteklenmeyen dolu parametre CamError.
- [Tahmin] MCALL'dan sonraki ilk konum satırı takımın zaten bulunduğu noktayı yeniden yazar (X10 Y10);
  Siemens'in bu satırda çevrimi çalıştırdığı varsayıldı. SPEC 48 kuru çalıştırmasında DMU'da doğrulanmalı.
- K5 AT1 uçtan uca (test c7f9943) gerçek hata buldu: alnı işlenmiş yüzeyde R (21) ham üstün (22) altında,
  SDIS < 0 CamError. Düzeltme: op başına RFP = min(malzeme üstü, R), SDIS = R − RFP ≥ 0.

**2026-12-28** — SPEC metni `specs/`'e kondu; testler yazıldı (Siemens kaynağıyla parametre kontrolü).
