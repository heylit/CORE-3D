# SPEC AT11: Tezgah bağlantıları (gerçekçi süre, soğutma, alt boşluk)

> **Durum: ONAYLANDI** (kullanıcı, 2026-12-28 05:11 UTC, yazılı: "Atölye dalgası AT1–AT11 taslaklarını önerilen kararlarla onaylıyorum."). Kararlar önerilen seçeneklerle kapandı. Paket: `tezgah/` (yalnız `tezgah/kopru.py`, `tezgah/ekranlar/freze.py`,
> `tezgah/ekranlar/plan.py` ve arayüzdeki ilgili bileşenler). Test: `tests/tezgah/`.
> **Sıra:** AT2 ve AT3 birleştikten sonra başlar (onların parametrelerini ekrana bağlar).

## Sorun (doğrulandı)
1. Freze ekranındaki süre SPEC 05 simülasyon süresi; ivme ve takım değişimi yok. `cam/sim/cevrim.py::cycle_time`
   (SPEC 72) main'de ama `tezgah/` hiçbir yerde çağırmıyor (`grep cycle_time tezgah/` boş). DEVIR.md sorun 3.
2. AT3 (`coolant`) ve AT2 (`alt_bosluk`) yalnız koddan kullanılabilir.

## Kapsam
1. İş JSON'unda `sure` yanına `sure_gercekci` (`cycle_time` toplamı, profilin `TimeProfile`'ıyla); arayüz ikisini
   gösterir, ana sayı gerçekçi olandır. Profilde zaman verisi yoksa alan `null` ve arayüzde "profil zaman verisi yok".
2. Freze ve Plan ekranlarında "Soğutma: yok / M8 / M7" seçimi (varsayılan Karar K1), G-code'a `coolant` olarak gider.
3. Plan ekranının bağlama formunda "Parça altı boşluk (mm)" alanı → `MillOptions.alt_bosluk`.

## Kabul kriterleri
- **K1** Örnek iş için `sure_gercekci` = `cycle_time(...)` toplam süresi (tam eşitlik) ve `≥ sure`.
- **K2** Soğutma "M8" seçilince indirilen programda `M8` sayısı iş mili başlatma sayısına eşit (AT3 K2).
- **K3** `alt_bosluk = 3` girilen planda AT2 K1 sonucu (not yok, tam taşma).
- **K4** Mevcut ekran testleri yeşil; seçim yapılmazsa indirilen G-code bugünküyle aynı.

## Kararlar (kullanıcıya)
- **K1** Tezgah'ta soğutma varsayılanı "M8" (önerilen: atölyede kuru işleme istisna) ya da "yok".
