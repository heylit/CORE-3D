# DURUM — SPEC 51 5x-post

Dal: `claude/project-thread-vlfay8` (iskelet: `claude/project-thread-t2yott`, PR #151) · Oturum: bulut

## Sıradaki adım
Ayrı bir test oturumu aşağıdaki "Testi olmayan davranışlar" için test yazmalı; sonra gerçek tezgâhta kuru koşu.

## Test durumu
| Tarih | Geçen | Kalan | Not |
|---|---|---|---|
| 2026-10-18 | 0 | K1–K9 | iskelet |
| 2026-12-26 | K1–K6, K8, K9 | K7 | K7 LinuxCNC `rs274` ister; yerelde atlandı. Tam takımda 3 kırmızı: aşağıdaki açık soru |

Testler ayrı oturumda yazıldı (`ad0bd69`), cherry-pick edildi; kod oturumu test dosyasına dokunmadı.

## Kararlar ve varsayımlar
- SPEC metni taslaktan alındı; açık sorular "Kararlar" bölümüne öneriyle işlendi (CYCLE800 güncel 840D sl,
  Heidenhain varsayılanı `FUNCTION TCPM`, LinuxCNC yalnız TCP kapalı, torna-freze Fanuc tabanlı).
- Yeni blokların satırları ayrı dosyada (`cam/post/format_multiaxis.py`): 3 eksen biçimleyicileri değişmedi.
- `CYCLE800`: `_MODE = 27` (Z-Y-X sırası), açılar (c, b, a) sırasıyla yazılır; sabit X-Y-Z ile aynı dönme.
  Geri çekme döngüye bırakılmaz (`_FR = 0`); takım önce `G0 SUPA Z… D0` ile çekilir.
- Geri çekme Z'si: `tool_change_z`, yoksa Z kursunun üstü. İkisi de yoksa Z uydurulmaz: `M0` ile durulur.
  Heidenhain'de `L M140 MB MAX`.
- Yaklaşma / çıkış: ham malzeme ve bağlama elemanlarını takım ekseni yönünde `CLEARANCE` aşan düzlem.
- TCP kapalı program yalnız yazıldığı iş sıfırı ve takım boyuyla geçerlidir. İkisi yorum olarak yazılır;
  okuyucu iş sıfırını `IS SIFIRI G54 X Y Z` yorumundan alır, yoksa CamError.
- Sınırı simetrik olmayan eksende yol sıfıra yakın daldan sığmazsa öbür çözüm dalı denenir (`_dal_sec`).
- Haas, GRBL ve torna-freze profili → CamError. Kafası dönen tezgâhta `swivel = yok` + yaylı 3+2 → CamError (41).

## Testi olmayan davranışlar (kod oturumunda yalnız geçici betikle denendi)
- Üç örnek profille çok op'lu, iki takımlı program (3 eksen + 3+2 + 5): gidiş-dönüş.
- Sıfırdan farklı iş sıfırı ve `gauge`; `swivel = yok` gidiş-dönüşü (yaylar dahil).
- Güvenli düzlem, geri çekme sırası, `M0` durağı, `_dal_sec`, doğrusal kurs denetimi.

## Tezgâhta doğrulanacaklar (hiçbiri doğrulanmadı; profiller `verified: false`)
1. Döner eksenlerin artı yönü ve pivotlar profildeki `u` / `pivot` ile aynı mı (elle +10° döndürüp bakın).
2. Sinumerik: döngü sürümü, `_TC` veri kaydı adı, `_A` ilk dönüş (Z) mü, `_DIR` hangi eksene bakıyor.
   Programdaki `; CYCLE800 SIRA Z= Y= X=` yorumunu ekrandaki değerlerle karşılaştırın.
3. Fanuc: `G43.4` koordinatları iş parçasıyla dönüyor mu (parametre), `G49` tek başına eksen oynatıyor mu.
4. Heidenhain: `SEQ` ana ekseni, `M140 MB MAX` ve `TRANS DATUM` davranışı.
5. Önce takımsız, sonra havada, tek blok ve düşük hızlı ilerlemeyle kuru koşu.

## Açık sorular
- `CYCLE800` parametre tablosu Siemens kılavuzunun aslından okunamadı (ağ izni yok); üçüncü taraf kaynakla
  denetlendi.
- `tests/cam/test_model_ek4.py::test_k1_existing_profiles_load` profil klasöründeki her dosyada `multiaxis is None`
  ister; SPEC 51 ve `test_post_machine.py` ise `multiaxis`'li üç örnek profil ister. İkisi birlikte sağlanamaz.
  Öneri: ek4 testi yalnız Ek 4'ten önceki profilleri denetlesin. Kullanıcı kararı ve ayrı test oturumu gerekir.
