# DURUM — SPEC AT1 kılavuz ve havşa planı

Dal (test): `claude/project-thread-kyqzmm` · Dal (kod, PR): `claude/project-thread-8xe45z` · Oturum: bulut

## Sıradaki adım
Test oturumu K5 ve K6 testlerindeki iki test hatasını düzeltip `xfail` işaretlerini kod dalının ucunda kaldırır;
kod oturumu o commit'i cherry-pick eder, CI yeşilse birleşir.

## Test durumu
| Tarih | Geçen | Kalan | Not |
|---|---|---|---|
| 2026-12-28 | 4 + 14 XPASS | 3 xfail | `tests/cam/test_plan_kilavuz_havsa.py`; K5, K6×2 test tarafında takılıyor (aşağıda) |

## Son oturum
**2026-12-28 (kod)**
- `cam/plan.py`: havşa (`CHAMFER`, φ ±1e-6, D ≥ csk_d, tip_d < d → `DwellDrillOp`, `MillOptions.csk_dwell` 0,2 s,
  1 ms katı) ve kılavuz (`TAP`, hatve ve çap ±1e-6 → `TapOp`, `S = tap_rpm(n, P, 1)`, F = S·P).
  Kör: `z_tap = z_e − (thread_depth + lead·P)`, sığmazsa `dis_derinligi_yetmiyor`. Boydan boya: taşma
  `min(lead·P, z_e − depth − (zmin − alt_bosluk))`. Sıra matkap → havşa → kılavuz; takım başına tek op.
- Yeni kodlar `kilavuz_takimi_yok`, `dis_derinligi_yetmiyor` (`kilavuz_cevrimi_yok` listede kalır, üretilmez);
  `NOTE_CODES`'a AT2'nin `alt_bosluk_kullanildi` notu eklendi. `KINDS` += havsa, kilavuz.
- Tezgah: iki yeni gerekçe metni `_plan_kopru.py` ve `plan_yardim.ts`'te (koordinatör kararı, 12-28 05:38).

## Açık sorular
- K5 testi: S3 stokta (alt −3) plan ikinci bağlamada `alt_yuz` op'u üretir; `delik_indisleri(o.feature)` bütün
  op'larda çağrıldığı için `alt_yuz` adresinde AssertionError. Test hatası.
- K6 testi: Fanuc post `03-cep_kalan-T3` devrini (S10610) tezgâh sınırı 10000 dışında bulup reddediyor; AT1 ile
  ilgisiz, planda `n_max` verilmeli. Test hatası.
- Risk: boydan boya dişte kılavuz `lead·P` kadar taşar, matkap ise `breakthrough + uç konisi` kadar; uç açısı
  olmayan matkapta (b = 1) kılavuz stok altında matkabın açmadığı yere iner (S3 örneğinde −2,5'e karşı −1).
- Tezgah `NOT_METNI`'nde `uc_acisi_yok` ve `alt_bosluk_kullanildi` metni yok; bu notlar Tezgah'a gelirse KeyError.
  Test `set(NOT_METNI) == 4 kod` sabitlediği için burada eklenmedi (AT11 / test oturumu).
