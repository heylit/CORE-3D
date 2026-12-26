# DURUM — SPEC 65b PBR görünüm

Dal: `claude/project-thread-y7mee8` (PR 145'in dalını, PR 165'in arayüzünü ve main'i içerir) · Oturum: bulut

## Sıradaki adım
PR 165 birleşince bu dal birleşir; PR 145 gereksiz kalır. WebGL bağlam kaybı ve malzeme paneli için testleri ayrı
oturum yazmalı. PBR yalnız Görünüm ekranındaki örnek montajda; Montaj ve Model ekranlarına bağlanması ayrı iş.

## Test durumu
| Tarih | Geçen | Kalan | Not |
|---|---|---|---|
| 2026-12-26 | 47 (pytest), 5 (Playwright; katı K8 beklenen hata) | 0 | K4 kütüphaneyle açıldı; K7 düzeltmesi (a6f3565) alındı |
| 2026-10-18 | 42 (pytest) | 5 uygulanmamış | K4'ün 5 testi SPEC 66 kütüphanesini bekliyor; sahte kütüphaneyle 7/7 geçti |
| 2026-10-18 | 4 (Playwright) | 1 | K7: kabuğun ipucu balonu 7 sn'de sönüyor, iki ekran görüntüsü arasında kayboluyor (test zamanlaması; `#ipucu` gizlenince geçer) |

## Son oturum
**2026-12-26**
- `malzeme.model.ModelError` ile `core.model.ModelError` ayrı sınıflar: kayıtta olmayan malzeme id'si artık
  `core.model.ModelError` veriyor.
- WebGL bağlamı düşüp geri gelince (GPU yeniden başlatma) 3B alan kullanıcı sürükleyene kadar boş kalıyordu; bütün
  ekranlarda yeniden çiziliyor, Görünüm'de yansıma haritası da yeniden üretiliyor. Windows'ta boş çıkan Freze
  görüntüsünün olası nedeni bu; Windows'ta doğrulanmadı.
- Ekran PR 165'in arayüzüne uydu: panel düzeni, malzeme listesi, pencereye sığan kamera, zaman şeridi yok.

**2026-10-18**
- Metin onaylandı (16:19); `specs/65b-pbr-gorunum.md` olarak eklendi (Arayüz kod bloğu yalnız `ruff format` ile hizalandı, içerik aynı).
- İskelet: `tezgah/gorunum.py` (`NotImplementedError`; `montaj_gorunumu` API gövdesi için), `tezgah/arayuz/src/gorunum.ts`
  (`malzemeOlustur`, `ortamKur`, `gorunumModu`, test kancası `window.__tezgah.gorunum` arayüzü `GorunumKanca`).
- Hata sınıfı `core.model.ModelError` (`tezgah.gorunum.ModelError` olarak da erişilir).

## K9 performans (bilgi)
198 bin üçgen (4 küre × 49,5 bin), 1280×800, antialias, 60 kare ortalaması, bulut konteyneri **yazılım GPU'su**
(SwiftShader, readPixels ile eşzamanlı ölçüm): gerçekçi 399 ms, teknik 133 ms, analiz 117 ms/kare.
PBR (MeshPhysical + clearcoat/anisotropy + ortam) ≈ 3× teknik. Gerçek GPU'da yerelde yeniden ölçülmeli.
(Ölçüm RoomEnvironment ile yapıldı; stüdyo ortamı da tek PMREM dokusu, kare maliyeti aynı.)

## Kararlar
- K8: mevcut `index.html` Google Fonts yüklüyor; Tezgah thread'i ayrı PR'la kaldıracak (koordinatör 17:25).
  O PR'a kadar katı K8 testi xfail(strict); `index.html`'e bu SPEC dokunmaz.
- Montajı gösterecek ekran yoktu: yeni "Görünüm" sekmesi (A3 kaydı, `tezgah/ekranlar/gorunum.py` +
  `src/ekranlar/gorunum.ts`); `/api/gorunum` `Ekran.kur` ile bağlanır, `sunucu.py` değişmedi.

- Ortam haritası RoomEnvironment yerine kodla kurulan Z-yukarı stüdyo (koyu zemin geçişi, gök, ışık kutuları):
  RoomEnvironment Y-yukarı ve duvarları tekdüze, düz metal yüzler boz plastik gibi görünüyordu (K7). Dosya indirmez.
- Ekran açıkken sahne zemini düz opak renk (CSS gradyanı yerine); kapanınca önceki hâline döner.
- Varsayılan gri tablodan gelmez (`#a0a0a0`); tablo anahtarları yalnız `grup:` (GRUPLAR), `id:`, `bitim:`.
- Çelik ön ayarları gerçek metal F0'ına yakın açıldı (C45 `#b8bcc0`, pürüzlülük 0,25).
- Ön yüz görünümleri `GET /api/gorunum?montaj=ornek`'ten, geometri ekranın kendi ucundan alınır.

## Açık sorular
_(yok)_
