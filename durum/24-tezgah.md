# DURUM — SPEC 24 tezgah

Dal: `claude/project-thread-c0lzh0` · Oturum: bulut

## Sıradaki adım
CI yeşil olunca PR #40 birleştirilir (kullanıcı: "Yeşilse birleştir").

## Test durumu
| Tarih | Geçen | Kalan | Not |
|---|---|---|---|
| 2026-10-18 | — | — | İskelet; test yok. |
| 2026-10-18 | pytest 2081 (tests/tezgah 86) · vitest 34 · Playwright 7 | 0 | SPEC 05 kodu yerelde çalışma ağacında (commit'lenmedi). Test commit'i 41e1ed4 (b760482'den cherry-pick, ayrı oturum). |
| 2026-10-18 | tests/tezgah 86 · vitest 34 · Playwright 7 | 0 | `main` (SPEC 05 + CAM güvenliği #33) dalda; K3/K5/K6 gerçek simülasyonla yeşil. |

## Son oturum
**2026-12-26 — arayüz ve deneyim (Freze, Çok eksen, Analiz, Model, üst çubuk)**
- Freze: iş seçici, sayı kutuları, sıraya alınan parametre değişiklikleri, G-code indirme/kopyalama; Model'den gelen iş
  salt okunur. Yeni uç `GET /api/ekran/freze/isler`.
- Model: XY/XZ/YZ/yüzde eskiz, dikdörtgen, öğe silme, delik, ekle/kes, adım düzenleme ve silme, parametre ekleme/silme.
  Yeni uç `GET /api/ekran/model/rapor`; PUT'ta `X-Tezgah-Kati: 1` kurulamayan modeli reddeder (422, model değişmez).
  Geçmişin ortasına adım eklemek sonraki adımları artık silmez.
- `modelleme.py`: bir yüzle çakışan +Z düzlemindeki kör delik derinliği o yüzden ölçülür (önceden parçanın üstünden).
- Analiz: yakınsama, düğüm aralığı tam h olan kenarda sabitleme noktası bulunamadığı için duruyordu (yuvarlama); düzeltildi.
  Seçim eklemek çözümü silmez.
- Üst çubuk: proje menüsü (kayıtsız değişiklikte onay), tek komut paleti, geri al / yinele düğmeleri.
- Bu oturum yalnız kod yazdı; `tests/` ve `tezgah/arayuz/tests/` değişmedi. Yeni davranışların testi ayrı oturuma kaldı.

**2026-10-18**
- Köprü (`tezgah/kopru.py`): hareket↔G-code satır eşlemesi (önek programlar; FANUC sabit çevrimleri delik başına),
  `cam.sim.simulate` (Machine(), cell=1.0, part_z=mesh_zmap) ile sim; noktalar/sim ikili biçimleri,
  kontroller (çakma, hızlı çarpma, sap, tutucu, G-code geri okuma).
- Örnek iş `flans-plakasi` (uydurma geometri): yüzey, dış kontur, dairesel cep, 4 delik G83, FANUC.
- Sunucu: FastAPI, `/api/isler`, `/api/is/{ad}`, `/noktalar`, `/sim`, `POST /parametre` (hata → 422, iş değişmez).
- Ön yüz: three.js sahne (z-map yüzeyi, yol katmanları, hayalet takım, eski yol izi), zaman şeridi,
  G-code paneli, müfettiş, komut çubuğu (Ctrl K), klavye kısayolları, 400–1440 px duyarlı.
- SPEC 04 Ek C1 uyumu: güvenli Z verilmemişse kesme seviyesi + 5 mm (`GUVENLI_PAY`); SPEC 03 Ek A
  (yan adım ≤ D/2) için örnek cep takımı D10.
- Playwright yerel çalıştırma: `TEZGAH_PYTHON` ve `TEZGAH_CHROMIUM` ortam değişkenleri.

## Açık sorular
- `model.e2e.spec.ts` K12, parametre değişikliğinden sonra Ctrl Z ile geçmiş şeridinin n−1 olmasını bekliyor; SPEC 37
  Karar 1'e göre Ctrl Z proje geneli son değişikliği geri alır. Hangisinin geçerli olduğu kullanıcıya soruldu.
