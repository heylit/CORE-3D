# SPEC AT9: Mesafeli kesim gövde içindeki eskizde 1 mm fazla kaldırıyor

> **Durum: ONAYLANDI** (kullanıcı, 2026-12-28 05:11 UTC, yazılı: "Atölye dalgası AT1–AT11 taslaklarını önerilen kararlarla onaylıyorum."). Kararlar önerilen seçeneklerle kapandı. Paket: `geometry/extrude.py` (`extrude_cut`). Test: `tests/geometry/`
> (`@pytest.mark.occt`). Arayüz değişikliği yok.

## Sorun (kod okunarak doğrulandı, çalıştırılmadı: bulutta build123d kurulu değildi)
`extrude_cut` kesici gövdeyi `plane.origin + PAY·normal`'den başlatıyor (`geometry/extrude.py:131-132`). Eskiz
düzlemi parçanın üst yüzündeyse PAY yalnız eş-düzlem sorununu önler; ama düzlem gövdenin **içindeyse** düzlemin
üstündeki PAY kalınlığındaki malzeme de kesilir. DEVIR.md bilinen sorun 2.

## Kapsam
1. Mesafeli kesim (`depth` verildi): kesici tam olarak `[plane, plane − depth·normal]` arasıdır, üst taşma yalnız
   düzlemin üstünde malzeme **yoksa** eklenir (düzlem + PAY noktalarında parça dışı testi ya da kesicinin parçayla
   kesişimini iki adımda almak; yöntem kodlayıcının).
2. Boydan boya kesim (`depth=None`) bugünkü gibi kalır.

## Kabul kriterleri ve analitik testler
- **K1** Blok 40×40×20 (z 0..20), eskiz düzlemi z = 10 (normal +Z), 10×10 kare, `depth = 5` →
  ΔV = 10·10·5 = 500 mm³ (±1e-6). Bugün 600 mm³.
- **K2** Aynı kare, düzlem z = 20 (üst yüz) → ΔV = 500, sonuçta eş-düzlem artığı yüz yok (yüz sayısı 6 + 5 = 11).
- **K3** `depth = None` testleri değişmez.
- **K4** Düzlem gövdenin tamamen üstünde (z = 30), `depth = 5` → malzeme kaldırmıyor, `GeometryError`.
