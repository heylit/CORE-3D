# 3D-CORE devir özeti (27 Aralık 2026)

> Projeye başka bir yerden devam edecek kişi ya da oturum için. Parantez içindeki sayılar PR numarasıdır.
> SPEC'lerin ayrıntısı `durum/NN-*.md` dosyalarında, çalışma kuralları `CLAUDE.md` ve `BASLANGIC.md` içindedir.
>
> **(yerel)** işaretli dosyalar bu depoda yoktur; yalnız Claude'daki "3DCore" projesinin dosyalarında durur.

## Depo değişikliği (27 Aralık 2026)
Çalışma deposu artık **CORE-3D**. Önceki depo 3D-CORE yalnız arşivdir ve silinmemeli.

- **Yeniden klonlayın.** Commit kimlikleri değişti; eski klonu ya da eski dalları buraya push veya merge etmeyin.
- **PR numaraları** bu belgede, `durum/` dosyalarında ve commit mesajlarında eski 3D-CORE deposuna aittir.
  Belgelerdeki commit kimlikleri de oranındır.
- **Taşınan dallar:** `main`, 140, 144, 148 ve 149'un iş dalları, bunların test dalları ve kod yamaları. Burada
  açık PR'ları yok. Yarım kalan işler için eski depo gerekmez.
- **Taşınmayanlar:** 158'in 18 Ekim yedeğinin kalanı ve bitmiş işlerin dalları; yalnız eski depoda.

## Durum
26–27 Aralık'ta main'e 45 PR birleştirildi; 87, 145, 151 ve 157 de içerikleri girince kendiliğinden kapandı. Test sayıları o günkü main'e (eski depoda b577d7b) aittir; sonra yalnız belgeler ve bir belge testi değişti (184, 185).
CORE-3D main'i eski main ile aynı dosyaları içerir.

- **Linux:** GitHub'da 12.059 test geçti, hiçbiri düşmedi.
- **Windows:** GitHub'da 11.957 test geçti, hiçbiri düşmedi.

G-code yalnız simülatörlerle denendi, hiçbir çıktı gerçek tezgâhta kesilmedi. Bütün tezgâh profilleri "doğrulanmamış" işaretli kalmalı.

## Main'e girenler
- **Ekranlar:** Freze, Çok eksen, Analiz, Model (165); torna, montaj, plan ve STEP yükleme (48, 87, 164); gerçekçi malzeme görünümü (145, 173, 178); imal edilebilirlik paneli (163); ölçü sürükleme ve canlı katı (157, 176, 180); Analiz ekranında tet10 ve Freze'de GRBL takım boyu koruması (177); internetsiz yazı tipi ve hızlı açılış (182).
- **Tezgâha gönderme:** gönderme penceresi (130, 170); takım boyu, iş sıfırı ve kurs denetimi (179).
- **G-code ve CAM:** GRBL ve Heidenhain düzeltmeleri (167, 171); torna doğrulaması (162); plan düzeltmeleri (169); 3 eksen bağımsız simülatör testleri (174); 5 eksen çıkışı (151, 160); otomatik CAM 2 (132); 5 eksen kaba ve yanak (129); mill-turn (126); diş simülasyonu (119); hızlı simülasyon (120).
- **Analiz:** tet10 eleman (122); ısı (118, 136); yükler (147); burkulma (141); yorulma (138); çözücü belleği ve eksik mesnet uyarısı (172).
- **Diğer:** MES bağlantısı (135); proje dosyası sürümü (150); çevrim süresi (143); süre, maliyet ve teklif (139, 181); takım ömrü (137); hata mesajları (146); Windows kurulumu (166); "geri" kesim düzeltmesi (175); sürüm sabitleme ve numba (159, 153); test altyapısı (156, 168, 183).

## Yarım kalan işler ve sıradaki adım
Dalların hepsi bu depodadır. Kod yamaları `claude/yarim-is-yamalari` dalında; nasıl alınacağı o dalın `OKU.md` dosyasında.

| Eski PR | Ne | İş dalı | Test dalı | Sıradaki adım |
|---|---|---|---|---|
| 140 | SPEC 69 mekanizma dinamiği | `claude/spec-69-yerel` (testler ve birkaç düzeltme içeride); ilk iskelet `claude/project-thread-fe0oon` | `claude/project-thread-71up4b` (34f698c: K7 testi) | K7 testini al, `spec-69-kod.patch`'i uygula. |
| 144 | SPEC 65a serbest yüzey | `claude/project-thread-8dzgzc` (iskelet ve testler) | `claude/project-thread-qqxkwb` (9f20714: `test_bspline_yuzey.py` düzeltmesi) | Test düzeltmesini al, `spec-65a-kod.patch`'i uygula. |
| 148 | SPEC 68c harmonik analiz | `claude/spec-45-modal-xigwto` (iskelet ve testler) | `claude/project-thread-p8ds2u` (4e34b29: `test_frf_cubuk.py` düzeltmesi) | Test düzeltmesini al, `spec-68c-kod.patch`'i uygula, sonra main'i merge et (FEM dosyaları değişti). |
| 149 | SPEC 71 tırlama kararlılığı | `claude/spec-07-montaj-agaci-ejmdg5` (iskelet) | `claude/project-thread-6bgsys` (37560d8) | Testleri al, kodu yaz. |

Test commit'lerini cherry-pick ile alın; `Claude-Session` izi korunmalı (bağımsızlık kapısı). Yamaların bu dallara
uygulandığı denendi, testler yamalarla yeniden koşulmadı.

## Kapatılan eski PR'lar
Kullanıcının onayıyla 161 (yerini 169 aldı) ve 155 (yerini 163 aldı) kapatıldı. Dalları eski depoda duruyor.

## Bilinen sorunlar, önem sırasıyla
1. **Plan'dan Freze'ye aktarılan işte takım boyu telafisi eksik.** Freze ekranından inen G-code'da G54 ve G43.1 bulunmuyor. Düzeltme 177'nin eklediği alanı (`IsTanimi.boy_ofsetleri`) kullanacak; 177 main'de, iş başlatılabilir. Düzelene kadar programı Plan ekranından indirin. Plan ayrıca yalnız örnek alüminyum takımlarını kullanıyor; kendi takım listeniz girilmeden tezgâhta kullanmayın.
2. **Mesafeli kesim 1 mm fazla kaldırabiliyor.** Eskiz düzlemi gövdenin içindeyse oluyor (`geometry/extrude.py`, `extrude_cut`).
3. **Freze ekranındaki süre iyimser.** İvme ve takım değişimi hesaba katılmıyor; `cam/sim/cevrim.py` hazır ama bağlı değil.
4. **Proje dosyası yükseltmesinde yedek alınmıyor.** `tezgah/ekranlar/kabuk.py::_yukle`; ilk gerçek biçim değişikliğinden önce düzeltilmeli.
5. **5 eksen çıkışı ekrana bağlı değil,** yalnız koddan kullanılabiliyor.
6. **Merkezi ve iki ucu sabit yay** eskiz çözücüsünde IndexError veriyor (`sketch/solver.py`).
7. **Windows'ta Freze 3B alanı ilk açılışta boş kalabiliyor.** Linux'ta düzeltildi, Windows'ta denenmedi (deneme yaması: `windows-kurulum/freze-windows-denemesi.patch`, yerel).

## Testler hakkında
- **`test_K4_B2_hiz` artık tek başına koşuyor (183), sınır 10 saniye kaldı.** Tek başına ölçümler: GitHub Windows 5,1–8,1 s; GitHub Linux 6,4–9,5 s (makineye göre değişiyor); bulut makinesinde 7,1–10,0 s. Bulutta `git push` kapısı bir kez 10,03 s ile durdu; yavaş bir makinede yine düşebilir. Kalıcı çözüm B2 simülasyonunu hızlandırmak. Sınırı değiştirmek kullanıcı kararı ister (`durum/53-performans.md`).
- **Paralel koşuda düz `-n 4` kullanın.** `--dist worksteal` bir kez, `--dist loadfile` bir kez ilgisiz ekran testlerini düşürdü: testler `tezgah.ekranlar` modüllerini sıraya bağlı biçimde siliyor.
- **`test_kurtarma_cokme::test_background` ara sıra düşüyor.** Önceki testin zamanlayıcısı kapanmıyor (gönderme işinin tespiti).
- **Tarayıcı testleri CI'da koşmuyor.** `kabuk.e2e` içinde 3 test main'de de düşüyor (ilgili iş parçalarının bildirimi); torna süre rozeti düzeltmesinden sonra yeniden sayılmadı.
- **139 için ayrı bir test oturumu gerekiyor:** MES süre ve maliyet uçları SPEC 58 hesabına eşit mi, gönderimden sonra değişen işte 409 dönüyor mu (`durum/64`).
- **CI:** `pytest-windows` yalnız main'de koşuyor. Depo artık herkese açık olduğundan PR'larda da açmak ücretsiz olur; bu bir öneri, değiştirilmedi.

## Kullanıcının kararını bekleyenler
- SPEC 47d metni taslakta duruyor: `ekranlar/spec-47d-taslak.md` (yerel).
- SPEC 68a burkulma emniyet alanı (`n_b`) için ad ve kabul kriteri yok.

## Devam için gereken yerel dosyalar
Claude'daki "3DCore" projesinin dosyalarından alınır; depoya eklenmez.

| Dosya | Ne için |
|---|---|
| `ekranlar/spec-47d-taslak.md` | SPEC 47d taslak metni; karar bekliyor. |
| `windows-kurulum/freze-windows-denemesi.patch` | Windows'ta boş kalan Freze 3B alanı denemesi (sorun 7). Güncel main'e doğrudan uygulanmıyor, elle uyarlayın. |
| `simulator/rs274_kur.sh` | Bağımsız G-code simülatörü rs274'ün kurulumu. |

Diğer yerel klasörler ekran görüntüsü ya da yedektir.

## Devam ederken
- Birleştirme kuralı: `pytest` ve `kapi` yeşil, çakışma yok, merge commit (squash yok). Sıradaki PR'ları önce main ile birlikte yerelde deneyin; 135 ve 167 ayrı ayrı yeşildi, birlikte main'i kırdı (171 ile düzeldi).
- Yerel kurulum: `pip install -e ".[dev,cad,viz,mesh,web]"`, `libglu1-mesa`, `libosmesa6`, `calculix-ccx`; rs274 için `simulator/rs274_kur.sh` (yerel).
