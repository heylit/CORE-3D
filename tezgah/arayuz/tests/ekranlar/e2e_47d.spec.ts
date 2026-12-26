// SPEC 47d K9 — kullanıcının STEP parçası Plan ekranında, uçtan uca (Playwright). Yalnızca yerelde çalışır
// (bkz. playwright.config.ts); testler tek sunucunun durumunu paylaşır: `--workers=1`.
//
// Dayandığı işaretler (SPEC 47d): data-testid `plan-dosya` (gizli dosya girdisi), `plan-yukle`, `plan-indir`;
// data-kurulum `tur`, `yon`, `yan`, `ust`, `alt`, `lehce` (girdi / seçim öğesinin kendisi); durum
// `window.__tezgah.plan`. Var olanlar: data-testid `plan-ozellik`, `plan-dogrula`.

import { expect, test, type Page } from "@playwright/test";
import "../../src/kanca";

// Uydurma K1 parçası: 80×50×15 blok, cep + Ø8 delik (çalışma klasörü tezgah/arayuz)
const DOSYA = "../../tests/tezgah/ekranlar/veri/k1_blok.step";
const YUKLE = "/api/ekran/plan/yukle";

interface Durum {
  ad: string | null;
  hata: unknown;
  mesgul: boolean;
  hazir: boolean;
  tur: string | null;
  stok: Record<string, number> | null;
  dogrulandi: boolean | null;
  islem: number;
}

async function durum(page: Page): Promise<Durum> {
  return page.evaluate(() => {
    const D = window.__tezgah?.plan as Record<string, any> | undefined;
    const P = D?.plan ?? null;
    return {
      ad: D?.ad ?? null,
      hata: D?.hata ?? null,
      mesgul: D?.mesgul ?? true,
      hazir: D?.hazir ?? false,
      tur: P?.tur ?? null,
      stok: P?.baglamalar[0]?.stok ?? null,
      dogrulandi: P?.dogrulama?.ok ?? null,
      islem: P?.islemler.length ?? 0,
    };
  });
}

/** Ekran boştayken durum; `kosul` sağlanana dek bekler. */
async function bekle(page: Page, kosul: (d: Durum) => boolean, neden: string, timeout = 30_000): Promise<Durum> {
  await expect
    .poll(
      async () => {
        const d = await durum(page);
        return d.hazir && !d.mesgul && kosul(d);
      },
      { message: neden, timeout },
    )
    .toBe(true);
  return durum(page);
}

const kurulum = (page: Page, ad: string) => page.locator(`[data-kurulum="${ad}"]`);

test.describe("Plan ekranına STEP yükleme @slow", () => {
  test.setTimeout(120_000);
  let istekler: { url: string; yontem: string; govde: string | null }[];
  let sayfaHatalari: string[];

  test.beforeEach(async ({ page, request }) => {
    expect((await request.post("/api/sifirla")).ok()).toBe(true);
    istekler = [];
    sayfaHatalari = [];
    page.on("request", (r) => istekler.push({ url: r.url(), yontem: r.method(), govde: r.postData() }));
    page.on("pageerror", (e) => sayfaHatalari.push(String(e)));
    await page.goto("/#/plan");
    await bekle(page, (d) => d.ad !== null, "Plan ekranı açılmalı");
  });

  test.afterEach(async ({ request }) => {
    expect(sayfaHatalari, "sayfada yakalanmamış hata olmamalı").toEqual([]);
    await request.post("/api/sifirla");
  });

  test("dosya seçilir, plan çizilir, pay değişir, doğrulanır, G-code iner; içerik dışarı çıkmaz", async ({
    page,
    baseURL,
  }) => {
    await expect(page.getByTestId("plan-yukle")).toBeVisible();
    await expect(page.getByTestId("plan-dosya")).toBeHidden();
    await page.getByTestId("plan-dosya").setInputFiles(DOSYA);

    // Yüklenen parça seçilir ve planı çizilir
    let d = await bekle(page, (x) => (x.ad ?? "").startsWith("parcam_"), "yüklenen parça açılmalı");
    const ad = d.ad!;
    expect(d.hata).toBeNull();
    expect(d.tur).toBe("freze");
    expect(d.islem).toBeGreaterThan(0);
    expect(d.stok!.x0).toBeCloseTo(-2, 6);
    expect(d.stok!.x1).toBeCloseTo(82, 6);
    expect(await page.getByTestId("plan-ozellik").count()).toBeGreaterThan(0);
    expect(await page.evaluate(() => window.__tezgah!.katmanlar())).toContain("plan");
    for (const k of ["tur", "yon", "yan", "ust", "alt", "lehce"]) await expect(kurulum(page, k)).toBeVisible();
    await expect(kurulum(page, "yan")).toHaveValue("2");
    await expect(kurulum(page, "alt")).toHaveValue("3");

    // Pay değişince ham malzeme değişir
    await kurulum(page, "yan").fill("4");
    await kurulum(page, "yan").press("Tab");
    d = await bekle(page, (x) => Math.abs((x.stok?.x0 ?? 0) + 4) < 1e-6, "yan pay 4 mm olmalı");
    expect(d.ad).toBe(ad);
    expect(d.stok!.x1).toBeCloseTo(84, 6);

    // Doğrulanmadan inen dosyanın adı bunu söyler
    let inen = page.waitForEvent("download");
    await page.getByTestId("plan-indir").first().click();
    expect((await inen).suggestedFilename()).toMatch(/-1-dogrulanmadi\.nc$/);

    await page.getByTestId("plan-dogrula").click();
    await bekle(page, (x) => x.dogrulandi === true, "doğrulama tamam olmalı", 60_000);
    inen = page.waitForEvent("download");
    await page.getByTestId("plan-indir").first().click();
    const dosya = await inen;
    expect(dosya.suggestedFilename()).toMatch(/-1\.nc$/);
    expect(dosya.suggestedFilename()).not.toContain("dogrulanmadi");
    expect(await dosya.failure()).toBeNull();

    // Gizlilik: başka sunucuya yalnız sayfanın yazı tipleri gibi gövdesiz GET gider, parçadan iz taşımaz;
    // dosya içeriği yalnız aynı sunucunun /yukle gövdesinde
    const kok = new URL(baseURL!).origin;
    const disari = istekler.filter((i) => /^(https?|wss?):/.test(i.url) && new URL(i.url).origin !== kok);
    expect(disari.filter((i) => i.yontem !== "GET" || i.govde !== null || /k1_blok|parcam_/.test(i.url))).toEqual([]);
    const yukler = istekler.filter((i) => new URL(i.url).pathname === YUKLE);
    expect(yukler.length).toBe(1);
    expect(yukler[0].yontem).toBe("POST");
    expect(new URL(yukler[0].url).origin).toBe(kok);
    const icerik = JSON.parse(yukler[0].govde!).icerik as string;
    expect(atob(icerik).startsWith("ISO-10303-21;")).toBe(true);
    const parca = icerik.slice(0, 200);
    const tasiyan = istekler.filter((i) => i.govde?.includes(parca) || i.govde?.includes("ISO-10303-21"));
    expect(tasiyan).toEqual([yukler[0]]);
  });

  test("lehçe seçimi inen programı değiştirir", async ({ page }) => {
    await page.getByTestId("plan-dosya").setInputFiles(DOSYA);
    await bekle(page, (x) => (x.ad ?? "").startsWith("parcam_"), "yüklenen parça açılmalı");
    await kurulum(page, "lehce").selectOption("fanuc");
    const inen = page.waitForEvent("download");
    const yanit = page.waitForResponse((r) => /\/gcode\/0(\?|$)/.test(r.url()));
    await page.getByTestId("plan-indir").first().click();
    const r = await yanit;
    expect(new URL(r.url()).searchParams.get("lehce")).toBe("fanuc");
    expect((await r.json()).satirlar).toContain("O0001");
    expect((await inen).suggestedFilename()).toMatch(/\.nc$/);
  });

  test("okunamayan dosya hatayı gösterir, açık plan yerinde kalır; doğru dosya sonra yüklenir", async ({ page }) => {
    const once = await durum(page);
    await page.evaluate(() => {
      const girdi = document.querySelector<HTMLInputElement>('[data-testid="plan-dosya"]')!;
      const dt = new DataTransfer();
      dt.items.add(new File(["bu bir STEP dosyasi degil"], "bozuk.step"));
      girdi.files = dt.files;
      girdi.dispatchEvent(new Event("input", { bubbles: true }));
      girdi.dispatchEvent(new Event("change", { bubbles: true }));
    });
    const d = await bekle(page, (x) => x.hata !== null, "hata gösterilmeli");
    expect(d.ad).toBe(once.ad);
    expect(d.islem).toBe(once.islem);

    await page.getByTestId("plan-dosya").setInputFiles(DOSYA);
    await bekle(page, (x) => (x.ad ?? "").startsWith("parcam_") && x.hata === null, "ikinci dosya açılmalı");
  });
});
