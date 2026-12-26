# DURUM — SPEC 55 Windows tek tık kurulum

Dal: `claude/project-thread-tcoj08` (ilk kod: `claude/project-thread-ayiorn`, PR #124) · Oturum: bulut

## Sıradaki adım
K12'nin kullanıcı makinesinde elle kabulü (OneDrive'lı masaüstü dahil). Aynı adımlar GitHub'ın Windows makinesinde geçti (aşağıda).

## Test durumu
| Tarih | Geçen | Kalan | Not |
|---|---|---|---|
| 2026-10-18 | — | — | İskelet: `kurulum/kontrol.py` (NotImplementedError); `.bat` dosyaları henüz yok. |
| 2026-10-18 | 52 | 0 | `tests/kurulum`: kontrol.py + 4 `.bat` (CRLF) + BENIOKU.md. |
| 2026-12-26 | 14 | 0 | Windows Server (GitHub), Python 3.14.11, yol `Ali Çelik Işık\yeni (1)`: K12'nin (a)–(e) adımları geçti. |

## Son oturum
**2026-12-26** (ilk gerçek Windows denemesi)
- Masaüstü `Tezgah.bat` `chcp 65001` içermiyordu: Türkçe karakterli yolda "path not found". Eklendi.
- `kontrol.py` çıktısı dosyaya / `nul`'a yönlenince cp1252'de UnicodeEncodeError veriyor, `baslat.bat` bunu "port dolu"
  sanıyordu. `kur.bat` ve `baslat.bat` artık `PYTHONUTF8=1` veriyor (`kontrol.py` değişmedi).
- `kur.bat` katı modeli gerçekten kurup deniyor (3b): build123d sürümü uyumsuzsa artık "tam" demiyor, 2 ile çıkıyor.
- `kur.bat` `.[mesh]`'i de kuruyor (3c): Analiz ekranı gmsh olmadan kapalıydı. SPEC metni yalnız `web` ve `cad` der;
  kullanıcı onayı PR'da istenir.
- Deneme, `test.yml` işi dalda geçici değiştirilerek elle çalıştırıldı (51952740909, 51956319439) ve geri alındı.
- Denenmedi: OneDrive'a yönlendirilmiş masaüstü, internetsiz kurulum, Türkçe Windows, Windows 10 / 11.

## Önceki oturum
**2026-10-18**
- `specs/55-windows-kurulum.md` onaylı taslaktan yazıldı; açık sorular "Kararlar" bölümüne işlendi.
- Karar 3: `* text=auto` yüzünden CRLF ancak `.gitattributes`'a `*.bat text eol=crlf` ile korunur; satır bu PR'da.
- Kod: `kurulum/kontrol.py`, `kur.bat`, `baslat.bat`, `guncelle.bat`, `kaldir.bat`, `BENIOKU.md`; README ve BASLANGIC kurulum satırları.
- Karar 4: SPEC 24'te sağlık ucu yok; "port Tezgah'ta mı" `/api/openapi.json` `info.title == "Tezgah"` ile.

## Açık sorular
- K12 elle kabul (kullanıcının Windows makinesi) kod birleştikten sonra yapılacak.
