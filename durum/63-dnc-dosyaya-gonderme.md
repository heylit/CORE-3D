# DURUM — SPEC 63 DNC (dosyaya gönderme)

Dal: `claude/spec-38-is-foyu-y2a9bm` (oturumun verdiği dal, güncel `main`'den yeniden başlatıldı) · Oturum: bulut

## Sıradaki adım
K8 ucu ve Freze ekranındaki "Tezgâha gönder" penceresi hazır (dal `claude/project-thread-z1xocg`, tabanı PR #165).
Kalan: yeni uçların ve pencerenin bağımsız testleri (ayrı oturum); torna karşılığı.

## Test durumu
| Tarih | Geçen | Kalan | Not |
|---|---|---|---|
| 2026-10-18 | — | — | İskelet: gövdeler `NotImplementedError` |
| 2026-10-18 | 156 (`tests/atolye`) | 0 | SPEC 48 birleşince `profil_ozeti` testleri de koşuyor; K8 Tezgah thread'inde |
| 2026-12-26 | 8 (`tests/tezgah/test_gonder_ucu.py`) | 0 | K8; test commit'i 95445e6 cherry-pick edildi |

## Son oturum
**2026-12-26** (ekran)
- Uçlar `tezgah/ekranlar/_gonder.py`'de: hedef listele / ekle / sil, kayıtlar, önizle, gönder. Pencere
  `src/ekranlar/gonder.ts`.
- Önizleme gerçek `dnc.gonder`'i geçici klasöre çalıştırır; hedefe ve kayda dokunmaz. Gönderim önizlemenin
  sha256'sını (`ozet`) taşır: program arada değiştiyse yazılmaz.
- Ekrandan eklenen tezgâhın eksen kursu isteğe bağlıdır. Verilirse her gönderimde takım boyları ve iş sıfırının
  makine koordinatı istenir (`Olcu`): kurs denetlenir, `tool_change_z` varsa G53 / M91 çekilmesi yazılır.
  Ölçüler op ve kurulum kopyalarına işlenir, iş ve proje değişmez. Verilmezse yapılamayan denetimler uyarı olur.
- GRBL'de çok takımlı işte boylar hep istenir; `length_offsets` ilk takıma göre yazılır (G43.1), G54 Z'si ilk
  takımla ölçülmüş sayılır. Boysuz program reddedilir.
- Profil hep `verified=False`.
- Tezgâh profilleri `yerel_parcalar/tezgah-profilleri/` altında (repoya girmez).

**2026-10-18**
- Onaylı metin `specs/63-dnc-dosyaya-gonderme.md`'ye kondu.
- `atolye/dnc.py` arayüz iskeleti ve `atolye/dnc_kurallari.json` kural tablosu yazıldı.
- Kural tablosundaki satır uzunluğu sınırları (SPEC tablosunda sayı yok) kodlayıcının seçimi: sinumerik 512,
  heidenhain 254, fanuc / haas 256, grbl 80.
- K8 (Tezgah gönder ucu) Tezgah thread'inin dosyalarına dokunur; değişiklik koordinatöre dosya olarak gönderilecek.
- SPEC 48 özet fonksiyonları `main`'de yoksa K6'nın `profil_ozeti` alt koşulu atlanır; özet hesabı `dnc.py`'de.

- Test commit'i 6981a0f (ayrı oturum) cherry-pick edildi; kod ayrı commit'te.
- Kod kararları (SPEC'te yok): Ö2 okunan yolun üretilen her hareketi sırayla içermesi (uç ≤ 0.5·10⁻ᵈ mm, merkez
  ≤ 1e-2 mm); bozuk satır öneklerin okunmasıyla ikili aramada bulunur. Sıra Ö1, Ö4, Ö5, Ö2 (Ö3 `gonder`'de).
  Ad verilmezse Sinumerik `PRG_<no>`, Heidenhain/GRBL `<no>`, Fanuc/Haas `O` + hane. Heidenhain `BEGIN/END PGM`
  adı dosya adına çevrilir; Fanuc/Haas O satırı dosya adıyla aynı olmalı. `profil.ozet` SPEC 48
  `atolye.dogrulama.profil_ozeti` ile hesaplanır (48 main'de). Kayıt dosyası yoksa `kayitlari_oku` → `[]`.
- `atolye/dnc_kurallari.json` paket verisi: `pyproject` package-data satırı DURUM thread'inin (editable kurulumda
  gerekmez).

## Açık sorular
_(yok)_
