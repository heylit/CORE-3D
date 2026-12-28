# DURUM — SPEC 53 performans (bloklu simülasyon, BVH, LOD)

Dal: `claude/spec-05-cam-sim-ch33p2` · Oturum: bulut

## Sıradaki adım
PR #120 main'de. B2 hız testi `tek_basina` işaretiyle, paralel takımdan sonra ayrı adımda koşar (CI ve pre-push).
Linux payı dar (%5-8): yavaş bir çalıştırıcıda yine 10 s aşılabilir. Sınır değişikliği SPEC 53 K4 değişikliğidir,
kullanıcı kararı ister; öbür yol B2'yi hızlandırmak.

## Ölçümler (0.1 mm z-map, bulut oturumu; bu makinede bellek sayfa hataları pahalı, CI daha hızlı olmalı)
| Program | Yol | Süre | Not |
|---|---|---|---|
| B1 | eski (`block=None, merge=False`) | 32.2 s | 439 hareket; 13 s'si olay sıralaması (lexsort) |
| B1 | yeni | 9.6 s | z-map eski yolla bit düzeyinde aynı |
| B2 | eski | ölçülmedi | 0.5 mm'de bile 384 s (70 319 hareket, altın oran araması) |
| B2 | yeni | 70–103 s | fark ≤ 1.4e-14 mm; 39 s zarf, ~30 s olay kaydı/yerleştirme |
| CI (`ubuntu-latest`) | yeni, B2 tek başına | 9.20–9.45 s | 2026-12-27, 8 ölçüm, tek çalıştırıcı; paralel takım içinde 10.11 ve 10.27 s ile düştü |
| CI (`windows-latest`) | yeni, B2 tek başına | 5.12–5.24 s | 2026-12-27, 8 ölçüm, tek çalıştırıcı; paralel takım içinde 11.72 s ile düştü |
| Bulut oturumu (4 çekirdek) | yeni, B2 tek başına | 8.57–10.03 s | 2026-12-27; sınırda, pre-push yer yer düşebilir |

## numba yolu (kullanıcı onayı 2026-10-18 17:57 UTC: "SPEC 53 için numba bağımlılığını onaylıyorum")
- `cam/sim/hizli.py`: z-haritası + düz / küresel uç, tek kirişli hareket için derlenmiş hücre döngüsü (aynı formüller,
  aynı işlem sırası); küresel uçta iz dışı ve alt sınır erken çıkışları; olaylar tek büyüyen tamponda.
  numba yoksa `VAR = False` → numpy yolu (sonuç aynı; B1 0.5 mm'de iki yol eski yolla birebir).
- Bu makinede (bellek sayfa hataları çok pahalı): B1 3.2 s; B2 toplam ~42 s, çekirdek ~13 s, kalanı 94 M olayın
  bellek yazımı / yerleştirmesi (4.5 GB RSS). CI ölçümü bekleniyor.

### 2026-12-26 hızlandırması (sonuç bit düzeyinde aynı: B1 0.1, B2 0.5 ve 0.1 mm'de z-map, olaylar ve adımlar)
Aynı bulut makinesinde (4 çekirdek) B2 0.1 mm: 13.3 s → 8.0 s; B1: 1.95 s civarı. Sınır 10 s, CI'da henüz ölçülmedi.
- Hücre elemesi satır başına dallanmasız döngüde (`_aday_satiri`), kapsül sabitleri hareket başına bir kez.
- Gövde denetimi: stok üst sınırı gövdenin altındaysa pencere taranmaz.
- Olay tamponu büyürken kopyalanmaz (parça listesi); birleştirmede ucuz doğrusallık ön elemesi (`_kirik`).

## Uygulama notları
- `merge=True`: hareketin alt adımları ve aynı doğrudaki ardışık G1'ler tek süpürme. Gövde denetimi hareket öncesi
  yüzeyle temiz çıkmıyorsa, `part_z` verilmişse veya hareket G0 ise SPEC 05 yolu (çarpışma kayıtları birebir).
- Küresel uç zarfı kapalı form (kapsül–ışın); iz sınırı halkasında (|d² − R²| ≤ 1e-9 R²) SPEC 05 zarfı, çünkü √ orada
  kötü koşullu (teğet hücrede iki yol farklı karar verebiliyordu: 0.2 mm ızgarada 4 mm fark görüldü, düzeltildi).
- Aynı doğrudaki G1 grubu (`merge_collinear`) hareket hareket süpürülür: SPEC'teki "pencere farkı" paylaştırması
  K1'in adım hacmi rel 1e-12 şartını tutmuyordu (test 130.68 vs 104.67 mm³), hareket başına süpürme kesin.
- Olaylar hücre başına sayaçla doğrudan yerleştiriliyor (lexsort yerine, aynı sonuç).
- `block`: karo içinde hücre başına işlem → sonuç karo boyundan bağımsız (bit düzeyinde).
- BVH: 2000 halkalı mil senaryosunda sort and sweep 8.8 s, BVH 0.056 s (158×); aday listeleri aynı.
- LOD: 81 920 üçgenli kürede üç seviye 43 s; Hausdorff K7 sınırının ~1/3'ü; ağ kapalı. Hata tipi `VizError`.

## Test durumu
| Tarih | Geçen | Kalan | Not |
|---|---|---|---|
| 2026-10-18 | SPEC 53 testleri 133/134 | K4 B2 (70 s > 10 s) | Test commit'i fd01145 (54e4740 cherry-pick). Tüm takım yeşil. |
| 2026-10-18 | — | — | `specs/53-performans.md` (onaylı taslaktan) + `NotImplementedError` iskeleti. |

## Son oturum
**2026-10-18 — SPEC ve iskelet**
- Taslak `specs/53-performans.md`'ye alındı; açık sorular önerilen cevaplarla karar olarak yazıldı.
- İskelet: `cam/sim/blok.py` (`merge_collinear`), `assy/bvh.py` (`Bvh`), `viz/lod.py` (`Level`, `simplify`,
  `hausdorff`, `levels`, `pick`); `simulate(block=256, merge=True)` ve `check(broadphase="bvh")` parametreleri
  doğrulanıyor, iskelette eski yol kullanılıyor (mevcut davranış bozulmaz).

## Açık sorular
- Yok.
