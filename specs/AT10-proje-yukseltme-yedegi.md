# SPEC AT10: Eski sürümlü proje kaydedilirken yedek alınmıyor

> **Durum: ONAYLANDI** (kullanıcı, 2026-12-28 05:11 UTC, yazılı: "Atölye dalgası AT1–AT11 taslaklarını önerilen kararlarla onaylıyorum."). Kararlar önerilen seçeneklerle kapandı. Paket: `tezgah/ekranlar/kabuk.py` (`_yukle`). Test: `tests/tezgah/`.
> Arayüz değişikliği yok. Dayanır: B1 (`specs/37-ek-b1-proje-surumu.md` §4).

## Sorun (kod okunarak doğrulandı)
`fileio/proje.kaydet` B1 §4 kuralını uyguluyor: `p.goc` doluysa ve hedef `p.kaynak_yol` ise özgün dosyayı önce
`.yedek` olarak kopyalıyor (`fileio/proje.py:386-396`). Ama Tezgah kabuğu açılan projeyi
`Proje(p.ad, yeni, {}, p.gecmis, tuple(uyarilar))` diye yeniden kuruyor (`kabuk.py:424`); `goc` ve `kaynak_yol`
düşüyor, yedek hiç alınmıyor. DEVIR.md bilinen sorun 4.

## Kapsam
`_yukle` yeni `Proje`'yi kurarken `goc` ve `kaynak_yol` alanlarını taşır (`dataclasses.replace` ile). Başka davranış
değişmez.

## Kabul kriterleri
- **K1** `tests/fileio/goc/` altındaki eski sürümlü uydurma dosya kabukla açılıp aynı yola kaydedilince
  `<ad>.yedek` oluşur ve SHA-256'sı özgün dosyanınkiyle aynıdır.
- **K2** Güncel sürümlü dosya açılıp kaydedilince yedek oluşmaz.
- **K3** Farklı bir yola kaydedilince (farklı kaydet) yedek oluşmaz; özgün dosya değişmez.
- **K4** Yükleme hatasında hiçbir ekran değişmez (mevcut test yeşil kalır).
