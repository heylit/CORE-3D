// SPEC 61 K11 — Model ekranının imal edilebilirlik (DFM) paneli uçtan uca (Playwright, @slow; yalnız yerelde).
// Testler SPEC 61'den (K11, Karar 1 ve 2) ve GET /api/ekran/model/dfm sözleşmesinden yazıldı; panelin istek,
// çizim ve seçim gövdeleri okunmadı. Beklenen metinler sunucu yanıtından ya da SPEC eşiklerinden gelir.
//
// Testin dayandığı DOM işaretleri (data-testid):
//   dfm-paneli   müfettişteki panel;  dfm-durum  özet satırı ("1 hata · 4 bilgi", beklerken "denetleniyor")
//   dfm-bulgu    her bulgunun düğmesi; seçili olan aria-pressed="true"
//
// Örnek model (/api/sifirla): 100 × 70 × 12 flanş, keskin köşeli 8 mm kör cep, 4 × Ø6.6 boydan boya delik.

import { expect, test, type Page, type Response } from "@playwright/test";
import "../src/kanca";

const ON = "/api/ekran/model";
const DFM = `${ON}/dfm`;

interface Bulgu {
  tur: string;
  derece: "hata" | "uyari" | "bilgi";
  yuzler: number[];
  nokta: [number, number, number] | null;
  olculen: number;
  sinir: number;
  mesaj: string;
  oneri: string;
  kural: string;
}

interface Rapor {
  bulgular: Bulgu[];
  tamam: boolean;
  sure_s: number;
  uyarilar: string[];
}

function rapor(mesaj: string | null, ek: Partial<Rapor> = {}): Rapor {
  const b: Bulgu = {
    tur: "ic_kose",
    derece: "hata",
    yuzler: [10],
    nokta: null,
    olculen: 0,
    sinir: 3,
    mesaj: mesaj ?? "",
    oneri: "R ≥ 3",
    kural: "ic_kose",
  };
  return { bulgular: mesaj === null ? [] : [b], tamam: true, sure_s: 0.01, uyarilar: [], ...ek };
}

function dfmYaniti(r: Response): boolean {
  return new URL(r.url()).pathname === DFM;
}

async function ac(page: Page): Promise<void> {
  await page.goto("/#/model");
  await page.waitForFunction(
    () => ((window.__tezgah as Record<string, unknown> | undefined)?.model as { hazir?: boolean } | undefined)?.hazir === true,
    null,
    { timeout: 30_000 },
  );
}

async function parametreYaz(page: Page, ad: string, deger: string): Promise<void> {
  const girdi = page.getByTestId("parametre-tablosu").locator(`[data-testid="model-parametre"][data-ad="${ad}"]`);
  await girdi.fill(deger);
  await girdi.press("Enter");
}

/**
 * Panel bu bulguları aynı sırada, mesaj ve önerisiyle listeler. İlk harf karşılaştırılmaz: panel cümleyi büyük
 * harfle başlatabilir (SPEC 61 yazımı belirlemez).
 */
async function listeAyni(page: Page, bulgular: Bulgu[]): Promise<void> {
  const satirlar = page.getByTestId("dfm-paneli").getByTestId("dfm-bulgu");
  await expect(satirlar).toHaveCount(bulgular.length);
  for (const [i, b] of bulgular.entries()) {
    await expect(satirlar.nth(i)).toContainText(b.mesaj.slice(1));
    if (b.oneri) await expect(satirlar.nth(i)).toContainText(b.oneri.slice(1));
  }
}

test.describe("Model ekranı DFM paneli @slow", () => {
  test.beforeEach(async ({ request }) => {
    expect((await request.post("/api/sifirla")).status()).toBe(200);
  });

  // Sunucunun durumu testler arasında ortaktır: değiştirilen model sonraki dosyaya kalmasın.
  test.afterEach(async ({ request }) => {
    await request.post("/api/sifirla");
  });

  test("bulgular listelenir: mesaj, öneri, özet, örnek kütüphane uyarısı", async ({ page }) => {
    const bekle = page.waitForResponse(dfmYaniti);
    await ac(page);
    const y = await bekle;
    expect(y.status()).toBe(200);
    const J = (await y.json()) as Rapor;
    // Cep köşesi keskin → 1 hata; kütüphanede Ø6.6 matkap yok → delik başına 1 bilgi (SPEC 61 §1, §3)
    expect(J.bulgular.map((b) => `${b.tur}/${b.derece}`)).toEqual(["ic_kose/hata", ...Array(4).fill("delik/bilgi")]);

    await listeAyni(page, J.bulgular);
    await expect(page.getByTestId("dfm-durum")).toContainText("1 hata · 4 bilgi");
    await expect(page.getByTestId("dfm-paneli")).toContainText(/örnek kütüphaneyle denetlendi/i); // Karar 2
  });

  test("bulguya tıklanınca seçilir ve yüzleri sahnede boyanır", async ({ page }) => {
    await ac(page);
    const satirlar = page.getByTestId("dfm-bulgu");
    await expect(satirlar).toHaveCount(5);
    const secili = page.locator('[data-testid="dfm-bulgu"][aria-pressed="true"]');
    await expect(secili).toHaveCount(0);

    const tuval = page.locator("canvas").first();
    const goruntu = async () => (await tuval.screenshot()).toString("base64");
    const bos = await goruntu();
    expect(await goruntu(), "seçim yokken sahne durağan olmalı").toBe(bos);

    await satirlar.nth(0).click();
    await expect(satirlar.nth(0)).toHaveAttribute("aria-pressed", "true");
    await expect(secili).toHaveCount(1);
    await expect.poll(goruntu, { message: "cep yüzleri boyanmalı" }).not.toBe(bos);
    const cep = await goruntu();

    // Başka bulgu (silindirik delik yüzü): seçim taşınır, tek seçili kalır
    await satirlar.nth(1).click();
    await expect(satirlar.nth(1)).toHaveAttribute("aria-pressed", "true");
    await expect(secili).toHaveCount(1);
    await expect.poll(goruntu, { message: "vurgu deliğe taşınmalı" }).not.toBe(cep);

    // Aynı bulguya yeniden tıklanınca seçim ve boya kalkar
    await satirlar.nth(1).click();
    await expect(secili).toHaveCount(0);
    await page.mouse.move(0, 0);
    await expect.poll(goruntu, { message: "boya kalkmalı" }).toBe(bos);
  });

  test("model değişince bulgular yenilenir, eski seçim düşer", async ({ page }) => {
    await ac(page);
    const satirlar = page.getByTestId("dfm-bulgu");
    await expect(satirlar).toHaveCount(5);
    await satirlar.nth(0).click();
    await expect(satirlar.nth(0)).toHaveAttribute("aria-pressed", "true");

    // Kalınlık 12 → 120: h/d = 120 / 6.6 = 18.2 → 10 < h/d < 20, her delikte "derin delik" uyarısı (SPEC 61 §3)
    const bekle = page.waitForResponse(dfmYaniti);
    await parametreYaz(page, "kalinlik", "120");
    const J = (await (await bekle).json()) as Rapor;
    expect(J.tamam).toBe(true);
    const derin = J.bulgular.filter((b) => b.tur === "delik" && b.derece === "uyari");
    expect(derin).toHaveLength(4);

    await listeAyni(page, J.bulgular);
    await expect(page.getByTestId("dfm-durum")).toContainText("4 uyarı");
    await expect(page.locator('[data-testid="dfm-bulgu"][aria-pressed="true"]')).toHaveCount(0);
  });

  test("geç gelen eski yanıt yeni modelin bulgularını ezmez", async ({ page }) => {
    let n = 0;
    let birak = (): void => {};
    const kapi = new Promise<void>((r) => (birak = r));
    await page.route(`**${DFM}*`, async (yol) => {
      const ilk = ++n === 1;
      if (ilk) await kapi;
      // İptal edilmiş isteğe yanıt verilemez; o durumda eski yanıt zaten hiç ulaşmaz.
      await yol.fulfill({ json: rapor(ilk ? "Eski modelin bulgusu" : "Yeni modelin bulgusu") }).catch(() => {});
    });
    await ac(page);
    await expect.poll(() => n).toBe(1);
    await parametreYaz(page, "genislik", "110");
    const paneli = page.getByTestId("dfm-paneli");
    await expect(paneli).toContainText("Yeni modelin bulgusu");
    birak();
    await page.waitForTimeout(500); // eski yanıtın işlenmesi için süre; olmaması beklenen olay
    await expect(paneli).toContainText("Yeni modelin bulgusu");
    await expect(paneli).not.toContainText("Eski modelin bulgusu");
  });

  test("kısmi yanıtta denetleniyor görünür, tam denetim arka planda gelir", async ({ page }) => {
    let birak = (): void => {};
    const kapi = new Promise<void>((r) => (birak = r));
    await page.route(`**${DFM}*`, async (yol) => {
      const tam = new URL(yol.request().url()).searchParams.get("tam") === "true";
      if (tam) await kapi;
      await yol.fulfill({ json: tam ? rapor("Tam denetimin bulgusu") : rapor("Kısmi bulgu", { tamam: false }) });
    });
    await ac(page);
    const paneli = page.getByTestId("dfm-paneli");
    await expect(paneli).toContainText("Kısmi bulgu"); // kısmi bulgular beklemeden gösterilir
    await expect(page.getByTestId("dfm-durum")).toContainText(/denetleniyor/i);
    birak();
    await expect(paneli).toContainText("Tam denetimin bulgusu");
    await expect(paneli).not.toContainText("Kısmi bulgu");
    await expect(page.getByTestId("dfm-durum")).not.toContainText(/denetleniyor/i);
    await expect(page.getByTestId("dfm-durum")).toContainText("1 hata");
  });

  test("bulgu yoksa sorun bulunmadı; denetim hata verirse sorun yokmuş gibi görünmez", async ({ page }) => {
    let hata = false;
    await page.route(`**${DFM}*`, (yol) =>
      hata ? yol.fulfill({ status: 500, json: { detail: "denetim çöktü" } }) : yol.fulfill({ json: rapor(null) }),
    );
    await ac(page);
    const durum = page.getByTestId("dfm-durum");
    await expect(durum).toContainText("Sorun bulunmadı");
    await expect(page.getByTestId("dfm-bulgu")).toHaveCount(0);

    hata = true;
    const bekle = page.waitForResponse(dfmYaniti);
    await parametreYaz(page, "genislik", "110");
    expect((await bekle).status()).toBe(500);
    await expect(durum).not.toContainText(/denetleniyor/i);
    await expect(page.getByTestId("dfm-paneli")).not.toContainText("Sorun bulunmadı");
  });
});
