# SPEC AT3: Soğutma komutları (M8 / M9)

> **Durum: ONAYLANDI** (kullanıcı, 2026-12-28 05:11 UTC, yazılı: "Atölye dalgası AT1–AT11 taslaklarını önerilen kararlarla onaylıyorum."). Kararlar önerilen seçeneklerle kapandı. Paket: `cam/post/` (`blocks.py`, `format_iso.py`, `format_sinumerik.py`,
> `format_heidenhain.py`, `__init__.py`, `lathe.py`). Test: `tests/cam/`. `*/model.py` değişmez.
> **Sıra:** AT4 ve AT5 aynı biçimleyicilere dokunur; AT3 önce birleşir, onlar main'i merge eder.

## Sorun (doğrulandı)
`cam/` altında hiçbir yazıcı M7/M8/M9 üretmiyor (`grep` ile: yalnız `cam/gcode/reader.py:50` bunları okurken kabul
ediyor). Tezgâhta operatör soğutmayı elle açmak zorunda; unutulursa takım yanar.

## Kapsam
1. Yeni blok `Coolant(kod: str | None)` (`cam/post/blocks.py`): `"M8"` sıvı, `"M7"` sis, `None` → `M9`.
2. `post(..., coolant: str | None = None)` ve `post_lathe(..., coolant=None)`: `None` → çıktı bugünküyle bayt bayt
   aynı. `"M7"`/`"M8"` dışı değer → `CamError`.
3. Kural: her iş mili başlatmasından (`Spindle(S)`, S ≠ None) hemen sonra `Coolant(kod)`; her `Spindle(None)` (M5)
   ve program sonundan hemen önce `Coolant(None)`. Devir değişimi (M3 S yeniden) soğutmayı yinelemez.
4. Bütün lehçeler (ISO/Fanuc/Haas, GRBL, Sinumerik, Heidenhain, torna) aynı kelimeyi yazar: `M8` / `M7` / `M9`.
   GRBL'de `M7` profil izin vermiyorsa `CamError` (Karar K2).
5. Okuyucular (`read_program`, `read_sinumerik`, `read_heidenhain`, torna okuyucu) M7/M8/M9'u kabul eder ve yola
   yansıtmaz; gidiş-dönüş testi soğutmalı programda da geçer.

## Kabul kriterleri ve analitik testler
- **K1** `coolant=None` → mevcut bütün post testleri ve altın çıktılar değişmez.
- **K2** 3 takımlı programda `coolant="M8"`: `count(M8) == count(M9) == 3` (iş mili başlatma sayısı).
- **K3** Sıra: her `M8` bir `M3` satırından sonra ve ilk kesme hareketinden (G1/G2/G3) önce; her `M9` bir `M5`'ten
  ya da `M30`'dan önce. Bir `M9` ile sonraki `M8` arasında kesme hareketi yok.
- **K4** Aynı takımla devir değişen iki op → tek `M8`.
- **K5** Gidiş-dönüş: `read_program(post(..., coolant="M8"))` hareketleri `coolant=None` ile aynı (SPEC 31 toleransı).
- **K6** Torna (`post_lathe`) için K2–K5'in karşılığı.
- **K7** `coolant="M88"` → `CamError`.

## Kararlar (kullanıcıya)
- **K1** Varsayılan `None` (önerilen): mevcut altın testler bozulmaz; Tezgah'ta varsayılanı açık yapmak AT11'de.
  Alternatif: varsayılan `"M8"` (çok sayıda altın test elle güncellenir, kullanıcı onayı gerekir).
- **K2** Takım içinden soğutma (M7 yerine üreticiye özel M-kodu, DMG MORI'de genelde M51 gibi) bu SPEC'te yok;
  tezgâh profilleri doğrulanınca (SPEC 48) ayrıca eklenir.
