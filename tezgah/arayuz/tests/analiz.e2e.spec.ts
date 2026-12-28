// SPEC 47c / 67a — Analiz ekranında eleman derecesi seçimi (Playwright). Yalnızca yerelde çalışır (bkz. e2e.spec.ts).
//
// Dayanılan işaretler: "Eleman derecesi" etiketli liste (2: 10 düğümlü tet10, 1: 4 düğümlü tet4), "Eleman boyu, mm"
// kutusu, "Yeniden ör" düğmesi ve `window.__tezgah.analiz` kancası: { hazir, analiz(): Analiz | null, hata() }.
// Sayılar arayüzden değil sunucu yanıtından okunur; ekranda aynı sayının göründüğü ayrıca sınanır.

import { expect, test, type Page } from "@playwright/test";
import "../src/kanca";

interface Ag {
  h: number;
  order: number;
  dugum: number;
  eleman: number;
}
interface AnalizOzeti {
  ag: Ag;
  cozum: { u_max: number } | null;
}
interface AnalizKanca {
  hazir: boolean;
  analiz(): AnalizOzeti | null;
  hata(): string | null;
}

const UC = "/api/ekran/analiz/konsol_kiris";

async function hazir(page: Page): Promise<void> {
  await page.waitForFunction(
    () => (window.__tezgah as unknown as { analiz?: AnalizKanca } | undefined)?.analiz?.hazir === true,
    null,
    { timeout: 30_000 },
  );
}

async function ekrandaki(page: Page): Promise<AnalizOzeti> {
  return page.evaluate(() => (window.__tezgah as unknown as { analiz: AnalizKanca }).analiz.analiz()!);
}

async function sunucudaki(page: Page): Promise<AnalizOzeti> {
  return (await page.request.get(UC)).json();
}

test.describe("Analiz eleman seçimi @slow", () => {
  let hatalar: string[];

  test.beforeEach(async ({ page, request }) => {
    hatalar = [];
    page.on("console", (m) => {
      if (m.type() === "error") hatalar.push(m.text());
    });
    page.on("pageerror", (e) => hatalar.push(String(e)));
    expect((await request.post("/api/sifirla")).status()).toBe(200);
    await page.goto("/#/analiz?ornek=konsol_kiris");
    await hazir(page);
  });

  test.afterEach(async ({ request }) => {
    await request.post("/api/sifirla");
    expect(hatalar, "konsolda hata olmamalı").toEqual([]);
  });

  test("tet10 ile açılır; seçim ağı değiştirir, çözümü düşürür ve yeniden örmede korunur", async ({ page }) => {
    const eleman = page.getByLabel("Eleman derecesi");
    await expect(eleman).toHaveValue("2");
    const ilk = await sunucudaki(page);
    expect(ilk.ag.order).toBe(2);
    await expect(page.getByText(`${ilk.ag.dugum} düğüm`)).toBeVisible();

    // çözüm varken derece değişirse eski çözüm kalmaz
    expect((await page.request.post(`${UC}/coz`)).status()).toBe(200);
    await page.reload();
    await hazir(page);
    expect((await ekrandaki(page)).cozum).not.toBeNull();

    // 4 düğümlü: istekte order = 1, aynı h; ekran ve sunucu aynı yeni ağı gösterir
    const istek = page.waitForRequest((r) => r.method() === "POST" && r.url().endsWith(`${UC}/ag`));
    await eleman.selectOption("1");
    expect((await istek).postDataJSON()).toEqual({ h: ilk.ag.h, order: 1 });
    await expect.poll(async () => (await ekrandaki(page)).ag.order).toBe(1);
    await hazir(page);
    const kaba = await sunucudaki(page);
    expect(kaba.ag.order).toBe(1);
    expect(kaba.ag.dugum).toBeLessThan(ilk.ag.dugum);
    expect((await ekrandaki(page)).ag).toEqual(kaba.ag);
    expect((await ekrandaki(page)).cozum).toBeNull();
    await expect(eleman).toHaveValue("1");
    await expect(page.getByText(`${kaba.ag.dugum} düğüm`)).toBeVisible();

    // "Yeniden ör" seçili dereceyi korur
    const h2 = ilk.ag.h * 1.5;
    await page.getByLabel("Eleman boyu, mm").fill(String(h2));
    await page.getByRole("button", { name: "Yeniden ör" }).click();
    await expect.poll(async () => (await ekrandaki(page)).ag.h).toBe(h2);
    await hazir(page);
    expect((await sunucudaki(page)).ag.order).toBe(1);
    await expect(eleman).toHaveValue("1");

    // geri tet10: ilk ağın aynısı
    await page.getByLabel("Eleman boyu, mm").fill(String(ilk.ag.h));
    await page.getByRole("button", { name: "Yeniden ör" }).click();
    await expect.poll(async () => (await ekrandaki(page)).ag.h).toBe(ilk.ag.h);
    await hazir(page);
    await eleman.selectOption("2");
    await expect.poll(async () => (await ekrandaki(page)).ag.order).toBe(2);
    await hazir(page);
    expect((await sunucudaki(page)).ag).toEqual(ilk.ag);
    await expect(eleman).toHaveValue("2");
  });
});
