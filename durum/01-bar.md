# DURUM — SPEC 01 1D çubuk elemanı ve doğrusal statik çözücü

Dal: `claude/project-thread-gmmhu4` · Oturum: bulut thread "FEM çubuk (SPEC 01)"

## Sıradaki adım
PR incelemesi ve birleştirme. Sonra SPEC 02 (kafes) bu iskeleti kullanır.

## Test durumu
| Tarih | Geçen | Kalan | Not |
|---|---|---|---|
| 2026-10-18 | 117 | 0 | SPEC 01 uygulandı: tüm testler yeşil (bulut, .venv). |
| 2026-10-18 | 12 | 29 | Veri modeli testleri geçiyor, SPEC 01 testleri bilerek kırmızı (TDD). Yerelde Python 3.14.7 ile doğrulandı. |

## Son oturum
**2026-12-26 — Bellek: dolgu azaltan sıra ve dizi tabanlı birleştirme**
- `splu` sırası ters Cuthill-McKee yerine en küçük derece (`MMD_AT_PLUS_A`); mekanizma testi aşağıda.
- `assemble_K` / `assemble_M` üçlüleri Python listesi yerine numpy dizisinde toplar.
- Neden: 223 bin DOF'lu tet10 plakası (SPEC 67b K17) tek başına 11,6 GB istiyor, tam takımda bellek yetmiyordu.

**2026-12-26 — Mekanizma testi: pivot sınırı yerine enerji ölçütü**
- Hata: `d_i <= 1e-13 · K_ii` testi eksik mesnetli bazı 3B modelleri kaçırıyordu (ör. tek kenarı tutulu kutu) ve
  `solve` hata vermeden sonuç döndürüyordu. Yuvarlama birikince mekanizmanın pivotu sıfırdan uzak kalıyor.
- Yeni test: en yumuşak şeklin enerjisi yuvarlama gürültüsünden ayırt edilemiyorsa `ModelError` (`_enerjisiz_hareket_var`).
- Deneme (repo dışı betik): 48 eksik mesnetli kutunun 48'i yakalandı (eski test 43), 16 geçerli kutu çözüldü. 97 bin DOF'a
  kadar, döndürülmüş ağlarda da ayrım korunuyor.
- Sınır: çelik içinde 1e-6 MPa'lık eleman (rijitlik oranı 5e-12) ~20 bin elemana kadar kabul edilir; ötesi `ModelError`.

**2026-10-18 — Mekanizma kontrolü düzeltildi (inceleme Y3)**
- Koşul sayısı (`cond`, sadece <= 2000 DOF) kaldırıldı. Yerine boyuttan bağımsız pivot testi:
  ters Cuthill-McKee sırası + satır değişimsiz `splu` (simetrik eliminasyon), her pivot
  `d_i <= 1e-13 · K_ii` ise `ModelError`. Tek ayrışım hem testi hem çözümü yapar.
- Önceki hata: 1500 düğümde yumuşak elemanlı geçerli model reddediliyordu; 2000 DOF üstünde
  gerçek mekanizmalar (kopuk parça, mesnetsiz yüksüz çubuk) sessizce "çözülüyordu".
- Yeni testler: `tests/unit/test_solver_tekillik.py` (10 / 1500 / 3000 düğüm).

**2026-10-18 — SPEC 01 uygulandı**
- `bar1d` (length, ke, dofs, axial_force), `assemble_K` (COO -> CSR toplama), `assemble_F`, `solve`, `post` yazıldı.
- Mekanizma kontrolü: K_ff boyutu <= 2000 ise `cond > 1e12`, ayrıca `MatrixRankWarning`/`RuntimeError`/sonlu olmayan sonuç -> `ModelError`.
- Aynı DOF'a çelişen iki BC -> `ModelError`.
- Not: `core/model.py` `ruff format --check`'ten geçmiyor (önceden var, ortak dosya; ayrı PR).

**2026-10-18 — İskelet kurulumu**
- Proje yapısı, `core/model.py` veri modeli, SPEC 01 ve testleri (41 test) hazırlandı.
- Testler bağımsız bir örnek çözümle doğrulandı: 41/41 geçti; bilerek eklenen 3 hatayı yakaladı.
- Yerel CI kuruldu: pre-commit, pre-push hook'ları ve `ci.ps1`.

## Açık sorular
_(yok)_
