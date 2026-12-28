# SPEC AT2: Boydan boya delikte alt boşluk

> **Durum: ONAYLANDI** (kullanıcı, 2026-12-28 05:11 UTC, yazılı: "Atölye dalgası AT1–AT11 taslaklarını önerilen kararlarla onaylıyorum."). Kararlar önerilen seçeneklerle kapandı. Paket: `cam/plan.py`. Test: `tests/cam/`. Arayüz değişikliği yok.
> **Sıra:** AT1'den önce birleşir (aynı fonksiyon).

## Sorun (doğrulandı, kısmen düzeltilmiş)
Main'de (87b303e) taşma payına uç konisi eklendi: `b_tam = breakthrough + L_uç`, `L_uç = (D/2)/tan(φ/2)`.
Ama `b = min(b_tam, z_e − depth − stock.zmin)` (`cam/plan.py:496-497`). Stok tabanı parça tabanına eşitse
`b = 0`: plan yalnız `delik_tasma_kisildi` notu yazar, delik altta tam çapa açılmaz. Plan stok altında ne
olduğunu (paralel, feda plaka, tabla) bilmediği için bunu kendisi çözemez; bilgi kullanıcıdan gelmeli.

## Kapsam
1. `MillOptions.alt_bosluk: float = 0.0` (mm): stok tabanının altındaki serbest boşluk (paralel yüksekliği ya da
   feda plaka kalınlığı). Negatif ya da sonlu olmayan → `CamError`.
2. `b = min(b_tam, z_e − depth − (stock.zmin − alt_bosluk))`.
3. `alt_bosluk > 0` iken taşan op için not `alt_bosluk_kullanildi` (değer: stok altına inilen mm).
4. `alt_bosluk = 0` ile çıktı bayt bayt aynı kalır.
5. Simülasyon (SPEC 05/44) stok altındaki dalmayı çarpışma saymaz; `alt_bosluk`'tan derin inerse sayar.

## Kabul kriterleri ve analitik testler
- **K1** Ø6,6, φ = 118°, `breakthrough = 1`: `L_uç = 3,3 / tan 59° = 1,98284` (±1e-5), `b_tam = 2,98284`.
  `alt_bosluk = 3` → `b = b_tam`, not yok.
- **K2** Aynı delik, `alt_bosluk = 1,5` → `b = 1,5`, `delik_tasma_kisildi` notu, değer 1,5; uç konisi 1,98 > 1,5
  olduğu için detayda "tam çapa açılmaz".
- **K3** `alt_bosluk = 0` → mevcut davranış (b = 0 ve not), bütün mevcut testler yeşil.
- **K4** `alt_bosluk = −1` ve `nan` → `CamError`.
- **K5** Kör delik `alt_bosluk`'tan etkilenmez.

## Kararlar (kullanıcıya)
- **K1** Varsayılan 0 (önerilen): plan tablanın altını bilmez; sıfır dışı varsayılan bir gün mengene ya da tablayı
  deler. Tezgah'ta bağlama formuna alan eklemek ayrı iştir (AT11 ile birlikte yapılabilir).
