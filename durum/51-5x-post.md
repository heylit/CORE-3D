# DURUM — SPEC 51 5x-post

Dal: `claude/project-thread-vlfay8` (iskelet: `claude/project-thread-t2yott`, PR #151) · Oturum: bulut

## Sıradaki adım
Gerçek tezgâhta kuru koşu; çıkışı Tezgah arayüzüne bağlamak (ayrı iş).

## Test durumu
| Tarih | Geçen | Kalan | Not |
|---|---|---|---|
| 2026-10-18 | 0 | K1–K9 | iskelet |
| 2026-12-26 | K1–K9 | – | K7 LinuxCNC 2.9.9 `rs274` ile yerelde koştu. |

Testler ayrı oturumda yazıldı (`ad0bd69`, `65427d1`, `1f5b35c`, `f865c7c`), cherry-pick edildi; kod oturumu test dosyasına dokunmadı.

### K7 ve LinuxCNC 2.9.9
- LinuxCNC `G93`'te `SET_FEED_MODE` 0 yazar (1 yalnız `G95`) ve kanonik hızı `F · blok boyu` olarak verir. Testin ve
  SPEC'in "F aynen" beklentisi buna göre düzeltildi (kullanıcı onayı 2026-12-26; ayrı test oturumu).
- Kapsam yalnız Fanuc biçiminde TCP kapalı çıkıştır; TCP açık çıkışı yalnız kendi okuyucumuz denetler.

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
- Heidenhain `CYCL DEF 247` iki satırdır; `Q339` devam satırı numarasızdır (main'deki SPEC 31 biçimiyle aynı).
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
