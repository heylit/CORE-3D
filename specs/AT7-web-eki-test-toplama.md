# SPEC AT7: [web] eki yokken test toplama hatası

> **Durum: ONAYLANDI** (kullanıcı, 2026-12-28 05:11 UTC, yazılı: "Atölye dalgası AT1–AT11 taslaklarını önerilen kararlarla onaylıyorum."). Kararlar önerilen seçeneklerle kapandı. Yalnız test dosyaları: `tests/tezgah/test_depo_kaydedici.py`,
> `tests/tezgah/test_torna_kayit_25.py`. Kod değişmez; tek oturum (test oturumu) yeter, bağımsızlık kapısı ihlal
> olmaz (kod tarafı yok).

## Sorun (doğrulandı, çalıştırılarak)
`fastapi` kurulu değilken `pytest --co` 10.701 test toplar ve 2 hatayla durur:
`tests/tezgah/test_depo_kaydedici.py` ve `tests/tezgah/test_torna_kayit_25.py`. İkisi modül başında
`from tezgah.ekranlar import is_kaydet` yapıyor; `tezgah/ekranlar/__init__.py:20` `fastapi` ister.
`test_depo_kaydedici.py:98`'deki `importorskip` bir fonksiyonun içinde, toplama aşamasına yetişmiyor.

## Kapsam
İki dosyanın başına, `tezgah.ekranlar` importundan önce `pytest.importorskip("fastapi")`.

## Kabul kriterleri
- **K1** `pip install -e ".[dev]"` (web eki yok) ortamında `pytest --co -q` hata vermez.
- **K2** `[web]` kurulu ortamda iki dosyadaki test sayısı değişmez (önce/sonra `--co` sayısı eşit).
- **K3** Başka hiçbir testin davranışı değişmez.
