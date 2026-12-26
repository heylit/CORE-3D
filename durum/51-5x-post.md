# DURUM — SPEC 51 5x-post

Dal: `claude/project-thread-vlfay8` (iskelet: `claude/project-thread-t2yott`, PR #151) · Oturum: bulut

## Sıradaki adım
K7 testinin hız beklentisi düzeltilmeli (kullanıcı onayı + ayrı test oturumu); sonra gerçek tezgâhta kuru koşu.

## Test durumu
| Tarih | Geçen | Kalan | Not |
|---|---|---|---|
| 2026-10-18 | 0 | K1–K9 | iskelet |
| 2026-12-26 | K1–K6, K8, K9 | K7 | K7'nin beklentisi `rs274` davranışına uymuyor (aşağıda). |

Testler ayrı oturumda yazıldı (`ad0bd69`, `65427d1`, `1f5b35c`), cherry-pick edildi; kod oturumu test dosyasına dokunmadı.

### K7 ve LinuxCNC 2.9.9 (yerelde kaynaktan derlendi)
- Test G93 hareketlerini `SET_FEED_MODE(…, 1)` ile arar; LinuxCNC G93'te de 0 yazar, 1 yalnız G95'tir.
  Bu yüzden 0 hareket bulur ve düşer.
- Test kanonik F'nin yazılan F ile aynı olmasını ister; LinuxCNC `F · yol boyu` yazar (XYZ boyu, XYZ durursa açı).
- Geçici betikle 65 + 118 hareket karşılaştırıldı: XYZ ≤ 0,0005 mm, döner ≤ 0,0005° (yazılan ondalık),
  hız `F · yol boyu` ile göreli 5e-6 içinde.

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
- `test_model_ek4` K1 yalnız Ek 4'ten önceki profilleri denetler (kullanıcı onayı 2026-12-26; test commit'i 65427d1).

## Tezgâhta doğrulanacaklar (hiçbiri doğrulanmadı; profiller `verified: false`)
1. Döner eksenlerin artı yönü ve pivotlar profildeki `u` / `pivot` ile aynı mı (elle +10° döndürüp bakın).
2. Sinumerik: döngü sürümü, `_TC` veri kaydı adı, `_A` ilk dönüş (Z) mü, `_DIR` hangi eksene bakıyor.
   Programdaki `; CYCLE800 SIRA Z= Y= X=` yorumunu ekrandaki değerlerle karşılaştırın.
3. Fanuc: `G43.4` koordinatları iş parçasıyla dönüyor mu (parametre), `G49` tek başına eksen oynatıyor mu.
4. Heidenhain: `SEQ` ana ekseni, `M140 MB MAX` ve `TRANS DATUM` davranışı.
5. Önce takımsız, sonra havada, tek blok ve düşük hızlı ilerlemeyle kuru koşu.
6. Fanuc / Sinumerik TCP kapalı: programa yazılan iş sıfırı `origin − gauge`'dur; ekrandaki G54 ile karşılaştırın.

## Açık sorular
- `CYCLE800` parametre tablosu Siemens kılavuzunun aslından okunamadı (ağ izni yok); üçüncü taraf kaynakla
  denetlendi.
