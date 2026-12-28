# DURUM — SPEC 71 Chatter kararlılık lobu

Dal: `claude/spec-07-montaj-agaci-ejmdg5` (bulut oturumunun verdiği dal adı; main'den yeniden başlatıldı) · Oturum: bulut

## Sıradaki adım
Kod yazıldı. K7 Kienzle testlerinin xfail işaretini test oturumu kaldırır (6d29354'ün devamı), sonra PR.

## Test durumu
| Tarih | Geçen | Kalan | Not |
|---|---|---|---|
| 2026-10-18 | — | — | iskelet (`NotImplementedError`) |
| 2026-12-28 | 74 + 1 | 10 XPASS(strict) | K1–K6, K8–K10 yeşil; K7 Kienzle testleri geçiyor, işaret kaldırılmayı bekliyor |

## Son oturum
**2026-12-28 — kod (CORE-3D, dal `claude/project-thread-buy4nz`)**
- Testler cherry-pick: 37560d8 (K1–K6, K8–K10), 6d29354 (K7 Kienzle). main (4dacb13) merge edildi.
- `cam/frf.py`: CSV okuma (`# birim: mm/N` zorunlu, m/N için "1000 ile çarpın" mesajı), modal FRF, bant içi ara değer.
- `cam/chatter.py`: lob noktaları ölçülen frekans ızgarasında hesaplanır; zarf her lob eğrisinin devirde monoton
  parçalarından doğrusal ara değerle, 4001 noktalı devir ızgarasında bulunur. Hiçbir lobun ölçülen bantla kapsamadığı
  devir `gecerli = False` (ekstrapolasyon yok). Frezede 2×2 Φ'nin iki özdeğeri karekök dalı izlenerek sürekli iki aile.
- Tornada `K_s` verilmezse Kienzle `K_s = kc11 · fn^(−mc)` (h ≈ fn); SPEC bunu açık yazmıyor, testi yok.
- `ae/D < 0.1` uyarısı (karar 3) `Lob`'da alan olmadığı için yalnız docstring'de; uyarı alanı arayüz değişikliği ister.
- `cam/__init__.py` değişmedi: pakette dışa aktarılan ad yok, diğer modüller de doğrudan içe aktarılıyor.

**2026-10-18 — iskelet**
- SPEC metni onaylı taslaktan `specs/71-chatter-lobu.md`'ye kondu (kullanıcı onayı 16:19 UTC).
- `cam/frf.py` (FRF, frf_csv, frf_modal, TakimFRF) ve `cam/chatter.py` (Lob, yonsel_katsayilar, lob_freze, lob_torna, karar) iskeletleri.
- Hata sınıfı `cam.model.CamError` (ValueError alt sınıfı): SPEC "ModelError" diyor, ama K10 yalnız `cam.model` importuna izin veriyor; cam paketinin hatası budur.
- `yonsel_katsayilar` K5'i doğrudan test edilebilir kılmak için açık; `profil` (SPEC 30 MachineProfile, isteğe bağlı) hata listesindeki devir sınırı için.

**2026-10-18 — K7 arayüzü**
- main (SPEC 66, 6c559bb) dala merge edildi.
- `kesme_katsayisi(malzeme, fz, phi_st, phi_ex)` iskeleti: K_t = kc11·h_m^(−mc). `malzeme` ördek tiplemeli
  (`kc11`, `mc` öznitelikleri): `malzeme.model.Malzeme` ya da `cam.kuvvet.KienzleMaterial`; K10 gereği import edilmez.
- `lob_freze`: `K_t` verilmezse `malzeme` + `fz` ile `kesme_katsayisi`; `K_r` verilmezse 0.3 ve `varsayilan_Kr=True`.

## Açık sorular
_(yok)_
