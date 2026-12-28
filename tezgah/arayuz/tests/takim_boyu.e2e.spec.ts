// Takım boyu güvenliği ve her ekranda parametre komutu — uçtan uca (Playwright). Yalnızca yerelde çalışır.
//
// 1. Freze ekranı: GRBL'de takım tablosu yoktur (SPEC 30). Birden çok takımlı ve G43.1 telafisi olmayan GRBL
//    programında ikinci takım boy farkı kadar yanlış derine iner; indir ve kopyala düğmeleri kapalıdır, nedeni
//    yazar. Tek takımda, telafili programda ve takım boyunu `G43 H` ile veren dillerde düğmeler açıktır.
// 2. Komut paleti (SPEC 37): montaja bağlı "L 9.5" komutu Montaj dışındaki ekranlarda da çalışır.
//
// Freze örnekleri sunucunun kendi köprüsüyle (tezgah/kopru.py) üretilir ve flanş işinin yanıtı yerine verilir:
// arayüz gerçek `is_json` çıktısını görür, testin uydurduğu bir biçimi değil.
//
// Testin dayandığı DOM işaretleri (data-testid): gcode-indir, gcode-kopyala (neden aynı çubukta yazar),
// komut-paleti, palet-girdi, etki-karti.

// @ts-ignore — @types/node bağımlılık olarak eklenmedi (bkz. playwright.config.ts)
import { execFileSync } from "node:child_process";
// @ts-ignore — aynı neden
import { readFileSync } from "node:fs";
import { expect, test, type Page } from "@playwright/test";
import type { EtkiSatiri } from "../src/ekranlar/kabuk";
import type { Is } from "../src/tipler";
import "../src/kanca";

declare const process: { env: Record<string, string | undefined> };
declare const Buffer: { from(metin: string, kodlama: "base64"): unknown };

const FLANS = "flans-plakasi";

interface Uretilen {
  is: Is;
  noktalar: string; // base64
  sim: string; // base64
}

/** Flanş işinden türetilen işler: {ad: IsTanimi}. Flanşta dört işlem, dört takım vardır; dil GRBL. */
const TURET = `
import base64, json
from dataclasses import replace
from cam.gcode import FANUC, GRBL
from tezgah.isler import ornek_is
from tezgah.kopru import is_json, noktalar_ikili, sim_ikili

t = replace(ornek_is("${FLANS}"), dialect=GRBL)
T = [i.op.tool.id for i in t.islemler]
assert len(set(T)) > 1
isler = {
    "telafisiz": lambda: t,
    "tek_takim": lambda: replace(t, islemler=t.islemler[:1]),
    "tek_takim_iki_islem": lambda: replace(t, islemler=[t.islemler[0], t.islemler[0]]),
    "fanuc": lambda: replace(t, dialect=FANUC),
    "telafili": lambda: replace(t, boy_ofsetleri={n: 2.5 * k for k, n in enumerate(T)}),
}
import sys
x = isler[sys.argv[1]]()
b = lambda v: base64.b64encode(v).decode()
print(json.dumps({"is": is_json(x), "noktalar": b(noktalar_ikili(x)), "sim": b(sim_ikili(x))}))
`;

function uret(ad: string): Uretilen {
  const cikti = execFileSync(process.env.TEZGAH_PYTHON ?? "python", ["-c", TURET, ad], {
    cwd: "../..",
    encoding: "utf8",
    maxBuffer: 1 << 28,
  });
  return JSON.parse(cikti) as Uretilen;
}

/** Freze ekranını, flanş işinin yerine verilen işle açar. */
async function frezeAc(page: Page, u: Uretilen): Promise<void> {
  const ikili = (b64: string) => ({
    contentType: "application/octet-stream",
    body: Buffer.from(b64, "base64") as never,
  });
  await page.route(`**/api/is/${FLANS}`, (r) => r.fulfill({ json: u.is }));
  await page.route(`**/api/is/${FLANS}/noktalar`, (r) => r.fulfill(ikili(u.noktalar)));
  await page.route(`**/api/is/${FLANS}/sim`, (r) => r.fulfill(ikili(u.sim)));
  await page.goto("/#/freze");
  await page.waitForFunction(() => window.__tezgah?.hazir === true, null, { timeout: 30_000 });
  expect(await page.evaluate(() => window.__tezgah!.gcodeSatirSayisi())).toBe(u.is.gcode.length);
}

const metin = (is: Is) => is.gcode.map((s) => s.metin).join("\n");

test.describe("Takım boyu güvenliği: indir ve kopyala @slow", () => {
  test.beforeEach(async ({ request }) => {
    expect((await request.post("/api/sifirla")).status()).toBe(200);
  });

  test("çok takımlı, telafisiz GRBL programı indirilemez ve kopyalanamaz; nedeni yazar", async ({ page }) => {
    const u = uret("telafisiz");
    expect(metin(u.is)).not.toContain("G43");
    await frezeAc(page, u);
    const indir = page.getByTestId("gcode-indir");
    const kopyala = page.getByTestId("gcode-kopyala");
    await expect(indir).toBeVisible();
    await expect(indir).toBeDisabled();
    await expect(kopyala).toBeDisabled();
    // Neden görünür metindir (yalnız title değil) ve takım boyunu söyler
    await expect(indir.locator("..").getByText(/takım boy|boy telafi/i).first()).toBeVisible();

    let indirme = 0;
    page.on("download", () => indirme++);
    await indir.click({ force: true });
    await indir.click({ force: true }); // "yine de indir" yolu da yok
    await page.waitForTimeout(500);
    expect(indirme).toBe(0);
  });

  for (const [ad, baslik] of [
    ["tek_takim", "tek takımlı GRBL"],
    ["tek_takim_iki_islem", "tek takımlı, iki işlemli GRBL"],
    ["telafili", "çok takımlı, G43.1 telafili GRBL"],
    ["fanuc", "çok takımlı Fanuc (G43 H)"],
  ]) {
    test(`${baslik} programı indirilir ve kopyalanır`, async ({ page, context }) => {
      const u = uret(ad);
      if (ad === "telafili") expect(metin(u.is)).toMatch(/G43\.1/);
      await context.grantPermissions(["clipboard-read", "clipboard-write"]);
      await frezeAc(page, u);
      const indir = page.getByTestId("gcode-indir");
      const kopyala = page.getByTestId("gcode-kopyala");
      await expect(indir).toBeEnabled();
      await expect(kopyala).toBeEnabled();

      const bekle = page.waitForEvent("download");
      await indir.click();
      const dosya = await (await bekle).path();
      expect(readFileSync(dosya, "utf8").trimEnd()).toBe(metin(u.is).trimEnd());

      await kopyala.click();
      await expect
        .poll(async () => (await page.evaluate(() => navigator.clipboard.readText())).trimEnd())
        .toBe(metin(u.is).trimEnd());
    });
  }
});

test.describe("Montaj parametresi her ekranda @slow", () => {
  const MIL = "kademeli_mil";

  for (const ekran of ["freze", "torna", "cok_eksen", "analiz", "model"]) {
    test(`"L 9.5" ${ekran} ekranında önizlenir ve uygulanır`, async ({ page, request }) => {
      const ornek = async () =>
        expect((await request.post("/api/proje/ornek/yatak_grubu")).status()).toBe(200);
      const mil = async () => (await request.get(`/api/ekran/torna/is/${MIL}`)).json();
      const gecmis = async () => (await (await request.get("/api/proje/gecmis")).json()).kayitlar.length;

      // Beklenen iş: aynı değişiklik doğrudan proje ucundan (SPEC 37 K14)
      await ornek();
      const once = await mil();
      const r = await request.post("/api/proje/degistir", {
        data: {
          etiket: "L 9.5",
          yamalar: [{ bolum: "torna_isleri", isaretci: `/${MIL}/parametreler/L`, deger: 9.5 }],
          onizle: false,
        },
      });
      expect(r.status()).toBe(200);
      const beklenen = await mil();
      expect(beklenen).not.toEqual(once);

      await ornek();
      expect(await mil()).toEqual(once);
      const n = await gecmis();
      await page.goto(`/#/${ekran}`);
      await page.waitForFunction(
        (e) => location.hash.startsWith(`#/${e}`) && window.__tezgah?.hazir === true,
        ekran,
        { timeout: 30_000 },
      );

      await page.keyboard.press("Control+k");
      await expect(page.getByTestId("komut-paleti")).toBeVisible();
      const onizleme = page.waitForResponse(
        (y) => y.url().endsWith("/api/proje/degistir") && y.request().postDataJSON()?.onizle === true && y.ok(),
        { timeout: 10_000 },
      );
      await page.getByTestId("palet-girdi").fill("L 9.5");
      const etki = (await (await onizleme).json()).etki as EtkiSatiri[];
      const torna = etki.find((x) => x.bolum === "torna_isleri");
      expect(Object.keys(torna?.fark ?? {}).length).toBeGreaterThan(0);
      await expect(page.getByTestId("etki-karti")).toBeVisible();
      expect(await gecmis()).toBe(n); // önizleme yazmaz

      await page.keyboard.press("Enter");
      await expect.poll(gecmis).toBe(n + 1);
      expect(await mil()).toEqual(beklenen);
    });
  }
});
