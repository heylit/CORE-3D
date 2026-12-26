# DURUM — SPEC 68a Doğrusal burkulma (geometrik rijitlik + özdeğer)

Dal: `claude/project-thread-gmmhu4` · Oturum: bulut thread "FEM çubuk (SPEC 01)" (68a kodlayıcısı)

## Sıradaki adım
Aşama 1 (tet4) PR #141'de: dal #147 (67b) üstünde; #147'den sonra birleşir (GitHub'da pytest + kapı yeşilse).
Aşama 2 de bu dalda: tet10 `kg`, `to_inp_buckle`, `parca_burkulmasi`. Kalan: n_b (Açık sorular).

## Test durumu
| Tarih | Geçen | Kalan | Not |
|---|---|---|---|
| 2026-10-18 | — | — | İskelet; 68a testleri henüz yok. |
| 2026-12-26 | 106 | 0 | Aşama 2 (tet10, K7, K8); 68a testlerinin tümü, slow dahil. |
| 2026-10-18 | 45 | 0 | tet4 aşaması; test commit `280b963` (ayrı oturum), kod ayrı commit. k=8 slow ~60 s. |

## Son oturum
**2026-12-26 — aşama 2 kodu**
- Testler ayrı oturumdan (`990c49a`, `3be20e8`, dal `claude/project-thread-os4zzb`) cherry-pick edildi; test dosyalarına dokunulmadı.
- `tet10.kg` 4 Gauss noktası; `buckling` tet10'da `stress_gauss` (4, 6) kullanır, eleman ortalaması değil.
- `fileio.calculix.to_inp_buckle`: 1 × 1 × 20 tet10 konsolunda ccx ile elle karşılaştırıldı, ilk 4 λ 7 basamakta aynı.

**2026-12-26 — 67b ve 56 üstüne alındı**
- #147 dalı (67a, 67b, 56 ve `main`) birleştirildi; `tet4.kg` / `tet4.kt` ve eleman sözleşmesinde iki taraf da korundu.

**2026-10-18 — tet4 kodu**
- Testler ayrı oturumda yazıldı (dal `claude/project-thread-1kzji0`, commit `280b963`, iskeletin üstünde; ileri sarıldı, iz korundu).
- `tet4.kg`: `V · (GᵀSG) ⊗ I₃`. `assemble_Kg`: `assemble_M` deseni. `buckling`: `solve` ile u0, `(−Kg_ff) φ = ν K_ff φ`,
  n_f ≤ 300 yoğun `eigh`, aksi `eigsh(which="LM")`; `λ = 1/ν`, |ν| ≤ 1e-10·max|ν| → λ = ∞; max|ν| ≤ 1e-14 → `ModelError`.
- Konsol (tet4, λ1·P): k=1 39 142, k=2 18 157, k=4 12 703, k=8 11 286 > 10 794.88 (yukarıdan, azalan).
- Test yazarının varsayımları (SPEC metni değişmedi):
  1. K2 paydası `P·∫(w')² dz` (metindeki "P/L ∫" çubuk Kg'si ile boyutça tutarsız); çubuk z ekseninde 2×2×40,
     σzz = P/A doğrudan sigma0; w = sin(πz/L) ve (z/L)².
  2. K1 tam formül `Kg[3a+i, 3b+k] = δ_ik V ∇N_aᵀ S ∇N_b`; Voigt kayma bileşeni tensör bileşenidir.
  3. K5 tet4: çekmede bütün λ < 0 ve λ_çekme = −λ_basma (göreli 1e-6); "−10 794.88/P'ye %1" maddesi tet4
     kilitlenmesi yüzünden tet10 aşamasına kaldı.
  4. K3 tet4: her k'da λ1·P > P_cr, k = 2 → 4 → 8 azalır (k = 8 slow).
  5. K6'ya ek: serbest DOF yok, gerilmesiz model, n_modes = −1; assemble_Kg'de eksik sigma0 ve bar1d.
  6. K9: izinli import'lar numpy, scipy, core, __future__, dataclasses, typing, math, collections
     (bu yüzden `numbers` yerine `isinstance(n, (int, np.integer))`).

**2026-10-18 — Onay ve iskelet**
- SPEC metni kullanıcı tarafından onaylandı (16:19 UTC, Dalga 7 toplu yazılı onayı, "önerileriyle").
- `NotImplementedError` iskeleti: `core/burkulma.py` (`BucklingResult` dataclass gerçek), `tet4.kg`, `assemble_Kg`;
  `core/elements/__init__.py` sözleşmesine `kg` satırı.
- `specs/68a-burkulma.md`'ye arayüz ayrıntısı eklendi: `sigma0` biçimi (eleman id → `(6,)` Voigt), `assemble_Kg` hataları.

## Açık sorular
- `to_inp_buckle(model, n_modes)` imzası SPEC'te yoktu, burada seçildi; testi `tests/unit/test_calculix_buckle.py`.
- Karar 1 (n_b = λ_cr, `Dayanim` raporunda ayrı alan): alan adı ve kabul kriteri SPEC'te yok, yapılmadı. `parca_burkulmasi`
  λ₁'i zaten verir.
