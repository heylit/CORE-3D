# SPEC AT4: Sinumerik delik çevrimleri (CYCLE81 / 82 / 83 / 84)

> **Durum: ONAYLANDI** (kullanıcı, 2026-12-28 05:11 UTC, yazılı: "Atölye dalgası AT1–AT11 taslaklarını önerilen kararlarla onaylıyorum."). Kararlar önerilen seçeneklerle kapandı. Paket: `cam/post/format_sinumerik.py`, `cam/post/read_sinumerik.py`,
> `cam/gcode/dialect.py` (yalnız yeni sabit). Test: `tests/cam/`. Arayüz değişikliği yok.
> Dayanır: SPEC 31. **Sıra:** AT3'ten sonra birleşir.

## Sorun (doğrulandı)
`SINUMERIK` lehçesi `canned_cycles=False` (`format_sinumerik.py:43`) ve `Cycle`, `RigidTap`, `Dwell` blokları
`CamError` veriyor (`:87-88`). Sonuç: delikler G1 açılımıyla deliniyor (operatörün düzenleyemediği uzun program),
havşa (G82) ve kılavuz (G84) Sinumerik'e hiç yazılamıyor. AT1 bu yüzden DMU'larda kullanılamaz.

## Kapsam
1. Yeni lehçe sabiti `SINUMERIK_CEVRIM = replace(SINUMERIK, canned_cycles=True, rigid_tap=...)`; `post()` profil
   `controller == "sinumerik"` ise `cycles: bool = False` parametresiyle seçer (Karar K1). `False` → bugünkü çıktı.
2. Yazım biçimi (modal çağrı):
   ```
   MCALL CYCLE81(RTP, RFP, SDIS, DP, DPR)
   X.. Y..        ; her delik
   MCALL          ; modal çağrı kapanır
   ```
   G83 → `CYCLE83(RTP, RFP, SDIS, DP, DPR, FDEP, FDPR, DAM, DTB, DTS, FRF, VARI)`; G82 → `CYCLE82(..., DTB)`;
   G84 → `CYCLE84(RTP, RFP, SDIS, DP, DPR, DTB, SDAC, MPIT, PIT, POSS, SST, SST1)`.
   Eşleme: `RTP` = geri çekme düzlemi (G98 → güvenli Z, G99 → R), `RFP` = malzeme üstü, `SDIS = R − RFP`,
   `DP` = mutlak dip Z, `DPR` boş; CYCLE83'te `FDEP = RFP − Q`, `DAM = Q`, `VARI = 1` (talaş boşaltma, tam geri çekme).
   Parametre sırası ve anlamı **kodlayıcı tarafından Siemens "SINUMERIK 840D sl Cycles Programming Manual"
   tablosuyla** doğrulanır ve kaynak docstring'e yazılır; yukarıdaki sıra [Muhtemel] (kılavuz bu taslakta açılmadı).
3. `read_sinumerik` bu çağrıları okur ve aynı kanonik hareketlere açar (simülasyon ve gidiş-dönüş için).
4. Desteklenmeyen parametre (ör. `DPR` dolu, `VARI ≠ 0/1`) okumada `CamError`, sessizce yok sayılmaz.

## Kabul kriterleri ve analitik testler
- **K1** `cycles=False` → çıktı bayt bayt aynı.
- **K2** 4 delikli G81 op → tam bir `MCALL CYCLE81(...)`, 4 konum satırı, bir kapanış `MCALL`; dosyada `G1 Z` delme
  satırı yok.
- **K3** G83, derinlik 20, Q = 6 → okuyucunun açılımında dalma sayısı `⌈20/6⌉ = 4`, son dalma dipte (±1e-9).
- **K4** Gidiş-dönüş: `read_sinumerik(post(cycles=True))` ile `read_sinumerik(post(cycles=False))` kesme
  hareketleri aynı dip Z'lerini ve delik konumlarını verir (SPEC 31 toleransı).
- **K5** G84 M8 (P = 1,25): `CYCLE84` içinde `PIT = 1.25`; AT1 örneği Sinumerik profiliyle uçtan uca geçer.
- **K6** `DPR` dolu bir `CYCLE81` okunursa `CamError`.

## Kararlar (kullanıcıya)
- **K1** Profil seçimi: `post(cycles=...)` parametresi (önerilen, arayüz değişmez). Kalıcı çözüm
  `MachineProfile.canned_cycles` alanı; bu `cam/model.py` değişikliği olduğundan ayrı arayüz PR'ı ister.
- **K2** İlk gerçek tezgâh denemesi SPEC 48 doğrulama bloğuyla bir DMU'da yapılmadan profil `verified` olmaz.
