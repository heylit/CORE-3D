"""Geçici: Windows'ta kurulum betiklerini gerçekten çalıştırır (SPEC 55 K12). PR'dan önce silinir."""

import base64
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

DEPO = Path(__file__).resolve().parents[1]
CIKTI = DEPO / "deneme_cikti"
CIKTI.mkdir(exist_ok=True)
sys.stdout.reconfigure(encoding="utf-8")
MASA = Path(os.environ["USERPROFILE"]) / "Desktop"
URL = "http://127.0.0.1:8724"
YENI = subprocess.CREATE_NEW_CONSOLE
CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
sonuc = []


def not_al(ad, tamam, ek=""):
    sonuc.append((ad, bool(tamam), str(ek)))
    print(f"### {'OK  ' if tamam else 'HATA'} {ad}: {ek}", flush=True)


def bat(yol, *arg, stdin=None, sure=600):
    satir = f'cmd /s /c ""{yol}" {" ".join(arg)}"'
    kw = {"input": stdin} if stdin is not None else {"stdin": subprocess.DEVNULL}
    t = time.time()
    try:
        r = subprocess.run(satir, stdout=-1, stderr=-2, creationflags=YENI, timeout=sure, **kw)
        kod, metin = r.returncode, r.stdout.decode("utf-8", "replace")
    except subprocess.TimeoutExpired as e:
        kod, metin = "zaman aşımı", (e.stdout or b"").decode("utf-8", "replace")
    print(f"--- {yol} {arg} -> {kod} ({time.time() - t:.0f} s)\n{metin}", flush=True)
    return kod, metin


def istek(yol, veri=None, metot="GET"):
    govde = None if veri is None else json.dumps(veri).encode()
    q = urllib.request.Request(URL + yol, govde, {"Content-Type": "application/json"}, method=metot)
    with urllib.request.urlopen(q, timeout=90) as y:
        return y.read()


def ac():
    """Masaüstündeki Tezgah.bat'ı çift tıklama gibi yeni konsolda açar; sunucuyu bekler."""
    surec = subprocess.Popen(f'cmd /s /c ""{MASA / "Tezgah.bat"}""', creationflags=YENI)
    for _ in range(60):
        try:
            istek("/api/isler")
            return surec, True
        except OSError:
            time.sleep(1)
    return surec, False


def kapat(surec):
    subprocess.run(["taskkill", "/T", "/F", "/PID", str(surec.pid)], capture_output=True)
    time.sleep(2)


def kopya(ad, eski):
    hedef = Path(os.environ["USERPROFILE"]) / "Ali Çelik Işık" / ad
    shutil.copytree(DEPO, hedef, ignore=shutil.ignore_patterns("deneme_cikti", "node_modules", "dist"))
    if eski:
        for f in ("kur.bat", "baslat.bat"):
            veri = subprocess.run(
                ["git", "show", f"HEAD~2:kurulum/{f}"], cwd=DEPO, capture_output=True
            ).stdout
            (hedef / "kurulum" / f).write_bytes(veri.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
    return hedef


def dene(ad, eski):
    kok = kopya(ad, eski)
    kod, _ = bat(kok / "kurulum" / "kur.bat", "/sessiz")
    not_al(f"{ad}: kur.bat", kod == 0, f"çıkış {kod}")
    log = kok / "kurulum" / "kurulum.log"
    metin = log.read_text("utf-8", "replace") if log.exists() else ""
    shutil.copy(log, CIKTI / f"{ad}.log")
    not_al(f"{ad}: günlükte Traceback yok", "Traceback" not in metin)
    if (MASA / "Tezgah.bat").exists():
        print((MASA / "Tezgah.bat").read_text("utf-8", "replace"))
    surec, acik = ac()
    not_al(f"{ad}: masaüstü Tezgah.bat sunucuyu açtı", acik)
    if not acik:
        kapat(surec)
        bat(MASA / "Tezgah.bat", sure=20)
        bat(kok / "kurulum" / "baslat.bat", sure=20)
        return kok
    try:
        not_al(f"{ad}: ana sayfa", b"<html" in istek("/"))
        model = json.loads(istek("/api/ekran/model/"))
        y = json.loads(istek("/api/ekran/model/", model, "PUT"))
        ag = istek("/api/ekran/model/ag")
        not_al(f"{ad}: katı model", (y["hacim"] or 0) > 0, f"hacim {y['hacim']} mm³, ağ {len(ag)} bayt")
        ekranlar = json.loads(istek("/api/ekranlar"))["ekranlar"]
        not_al(
            f"{ad}: ekranlar hazır",
            all(e["hazir"] for e in ekranlar),
            [(e["ad"], e["neden"]) for e in ekranlar],
        )
        ornek = json.loads(istek("/api/ekran/analiz/ornekler"))["ornekler"][0]
        c = istek(f"/api/ekran/analiz/{ornek}/coz", {}, "POST")
        not_al(f"{ad}: analiz ağı ve çözümü", b"nan" not in c.lower(), f"{ornek}, {len(c)} bayt")
        if not eski:
            goruntu(kok)
            kod, m = bat(MASA / "Tezgah.bat", sure=30)
            not_al("ikinci açılış yeni sunucu açmadı", kod == 0 and "zaten açık" in m, kod)
    except Exception as e:  # noqa: BLE001  deneme: hatayı yazıp sürdür
        not_al(f"{ad}: çalışma", False, repr(e))
    kapat(surec)
    return kok


def goruntu(kok):
    arayuz = kok / "tezgah" / "arayuz"
    (arayuz / "_goruntu.mjs").write_text(
        """
import { chromium } from "@playwright/test";
const b = await chromium.launch({ executablePath: process.argv[2], args: ["--enable-unsafe-swiftshader"] });
const p = await b.newPage({ viewport: { width: 1440, height: 900 } });
const hatalar = [];
p.on("pageerror", (e) => hatalar.push(String(e)));
for (const ad of ["freze", "model", "analiz"]) {
  await p.goto(process.argv[3] + "/#/" + ad);
  await p.waitForFunction(() => window.__tezgah?.hazir === true, null, { timeout: 60000 });
  await p.waitForTimeout(1500);
  await p.screenshot({ path: process.argv[4] + "/" + ad + ".jpg", type: "jpeg", quality: 60 });
}
await b.close();
if (hatalar.length) { console.log(hatalar.join("\\n")); process.exit(1); }
""",
        "utf-8",
    )
    r = subprocess.run(["node", "_goruntu.mjs", CHROME, URL, str(CIKTI)], cwd=arayuz, capture_output=True)
    for f in sorted(CIKTI.glob("*.jpg")):
        print(f"@@{f.name}@@{base64.b64encode(f.read_bytes()).decode()}@@")
    not_al(
        "arayüz tarayıcıda açıldı",
        r.returncode == 0,
        (r.stdout + r.stderr).decode("utf-8", "replace")[-1500:],
    )


def e2e(kok):
    ortam = dict(os.environ, TEZGAH_CHROMIUM=CHROME, PYTHONUTF8="1")
    ortam["PATH"] = f"{kok / '.venv' / 'Scripts'};{ortam['PATH']}"
    r = subprocess.run(
        "npx playwright test e2e.spec.ts model.e2e.spec.ts --trace off --reporter=list",
        cwd=kok / "tezgah" / "arayuz",
        env=ortam,
        shell=True,
        capture_output=True,
        timeout=420,
    )
    metin = (r.stdout + r.stderr).decode("utf-8", "replace")
    (CIKTI / "e2e.txt").write_text(metin, "utf-8")
    print(metin[-6000:])
    not_al("Playwright freze + model senaryoları", r.returncode == 0, r.returncode)


def main():
    kok = dene("yeni (1)", False)
    kod, _ = bat(kok / "kurulum" / "kur.bat", "/sessiz")
    not_al("kur.bat ikinci kez", kod == 0, kod)
    kod, _ = bat(kok / "kurulum" / "guncelle.bat", "/sessiz")
    not_al("guncelle.bat", kod == 0, kod)
    proje = Path(os.environ["USERPROFILE"]) / "3D-CORE projeleri" / "x.3dc"
    proje.parent.mkdir(exist_ok=True)
    proje.write_text("x")
    bat(kok / "kurulum" / "kaldir.bat", stdin=b"E\r\n\r\n")
    temiz = not (kok / ".venv").exists() and not (MASA / "Tezgah.bat").exists()
    not_al("kaldir.bat", temiz and proje.exists() and (kok / "pyproject.toml").exists())
    print("\n==== ÖZET")
    for ad, t, ek in sonuc:
        print("OK  " if t else "HATA", ad, "|", ek[:300])


if __name__ == "__main__":
    sys.exit(main())
