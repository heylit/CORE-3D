// SPEC 62 §4, Karar 5 ve K10'un sürükleme kısmı — Model ekranında ölçü sürükleme, uçtan uca (Playwright, @slow).
// Yalnız onaylı SPEC 62 metnine ve iskeletin ekran sözleşmesine (src/surukle.ts başı: data-testid'ler, kanca,
// tuşlar) dayanır; ekran kodu okunmadan yazıldı. Palet ve zaman kaydırıcısı bu dosyada sınanmaz.
//
// Sayılar arayüzden türetilmez: fark sunucunun /surukle yanıtıyla, model GET /api/ekran/model/ ile karşılaştırılır.
// Fare testlerinde varılan değer bir adım toleransla denetlenir (piksel yuvarlaması); klavye testleri tamdır.
//
// Örnek model (SPEC 26 flanş): 4. adım "cep" (mesafe = "=cep_derinligi" = 8), 6. adım "delikler" (d = 6.6 düz sayı).

import { expect, test, type Locator, type Page, type Request, type Response } from "@playwright/test";
import "../src/kanca";

type Px = [number, number];

interface TutamakPx {
  adim: string;
  olcu: string;
  deger: number;
  px: Px;
  eksenPx: Px;
}

interface ModelKanca {
  hazir: boolean;
  arac(): string | null;
  gecmisK(): number;
  agBayt(): number;
  tutamaklar(): TutamakPx[];
  surukleniyor(): boolean;
}

interface Degisen {
  tur: "olcu" | "parametre";
  ad: string;
  eski: number;
  yeni: number;
}

interface SurukleYaniti {
  sira: number;
  model: Model;
  degisen: Degisen;
  fark: { dt: number; islemler: { anahtar: string; durum: string }[] } | null;
  plan_hata: string | null;
}

interface Model {
  ad: string;
  parametreler: Record<string, string | number>;
  adimlar: Record<string, unknown>[];
}

const MODEL = "/api/ekran/model/";
const KOMUT = "/api/ekran/komut/";
const CEP = 4;
const DELIKLER = 6;

// ------------------------------------------------------------------ yardımcılar

async function kanca<T>(page: Page, f: (k: ModelKanca) => T): Promise<T> {
  return page.evaluate(
    (kod) => {
      const k = (window.__tezgah as unknown as { model: ModelKanca }).model;
      return new Function("k", `return (${kod})(k)`)(k);
    },
    f.toString(),
  ) as Promise<T>;
}

const yolu = (r: Request | Response): string => new URL(r.url()).pathname;
const surukleMi = (r: Request | Response): boolean => yolu(r) === `${KOMUT}surukle`;
const putMu = (r: Request): boolean => r.method() === "PUT" && yolu(r) === MODEL;

async function modelOku(page: Page): Promise<Model> {
  const r = await page.request.get(MODEL);
  expect(r.status()).toBe(200);
  return r.json();
}

async function geriAlEtiketi(page: Page): Promise<string | null> {
  return (await (await page.request.get("/api/proje")).json()).geri_al;
}

/** Model ekranını açar ve geçmişte k. adımı seçer. */
async function ac(page: Page, k: number): Promise<void> {
  await page.goto("/#/model");
  await page.waitForFunction(
    () => ((window.__tezgah as Record<string, unknown> | undefined)?.model as { hazir?: boolean } | undefined)?.hazir === true,
    null,
    { timeout: 30_000 },
  );
  await adimSec(page, k);
}

async function adimSec(page: Page, k: number): Promise<void> {
  await page.locator(`[data-testid="gecmis-dilim"][data-k="${k}"]`).click();
  await expect.poll(() => kanca(page, (m) => m.gecmisK())).toBe(k);
}

function tutamak(page: Page, adim: string, olcu: string): Locator {
  return page.locator(`[data-testid="olcu-tutamak"][data-adim="${adim}"][data-olcu="${olcu}"]`);
}

const deger = async (t: Locator): Promise<number> => Number(await t.getAttribute("data-deger"));

/** `adim`ın kancadaki tek tutamağı: seçim ve görünüm oturana (iki okuma 0.05 px içinde kalana) kadar bekler. */
async function tutamakPx(page: Page, adim: string): Promise<TutamakPx> {
  let once: TutamakPx[] = [];
  await expect
    .poll(async () => {
      const simdi = await kanca(page, (k) => k.tutamaklar());
      const [a, b] = [once[0], simdi[0]];
      once = simdi;
      if (a?.adim !== adim || b?.adim !== adim) return false;
      return Math.hypot(a.px[0] - b.px[0], a.px[1] - b.px[1]) < 0.05;
    })
    .toBe(true);
  expect(once).toHaveLength(1);
  return once[0];
}

/** Tutamağı tutar ve ölçü mm kadar artacak biçimde eksen boyunca taşır; fare basılı kalır. */
async function tutVeTasi(page: Page, adim: string, mm: number): Promise<void> {
  const t = await tutamakPx(page, adim);
  expect(Math.hypot(...t.eksenPx), "eksen ekranda görünür boyda olmalı").toBeGreaterThan(1);
  await page.mouse.move(...t.px);
  await page.mouse.down();
  await page.mouse.move(t.px[0] + mm * t.eksenPx[0], t.px[1] + mm * t.eksenPx[1], { steps: 10 });
}

/** Adımın tam katı mı (kayan nokta payı 1e-9). */
function katMi(v: number, adim: number): boolean {
  return Math.abs(v / adim - Math.round(v / adim)) < 1e-9;
}

/** Panel, sunucunun `deger` için verdiği /surukle yanıtını gösteriyor. */
async function panelYanitlaAyni(page: Page, yanitlar: SurukleYaniti[], v: number): Promise<SurukleYaniti> {
  await expect.poll(() => yanitlar.at(-1)?.degisen.yeni).toBe(v);
  const J = yanitlar.at(-1)!;
  expect(J.fark, "flanşta plan kurulur").not.toBeNull();
  const panel = page.getByTestId("fark-paneli");
  await expect(panel).toBeVisible();
  await expect
    .poll(async () => Number(await panel.getByTestId("fark-sure").getAttribute("data-dt")))
    .toBeCloseTo(J.fark!.dt, 6);
  const beklenen = J.fark!.islemler.filter((i) => i.durum !== "ayni").map((i) => [i.durum, i.anahtar]);
  await expect
    .poll(() =>
      panel
        .getByTestId("fark-islem")
        .evaluateAll((e) => e.map((x) => [(x as HTMLElement).dataset.durum, (x as HTMLElement).dataset.anahtar])),
    )
    .toEqual(beklenen);
  await expect(panel.getByTestId("fark-hata")).toHaveCount(0);
  return J;
}

// ------------------------------------------------------------------ testler

test.describe("Ölçü sürükleme @slow", () => {
  let hatalar: string[];
  let putlar: Request[];
  let yanitlar: SurukleYaniti[]; // tamamlanan /surukle yanıtları, geliş sırasıyla

  test.beforeEach(async ({ page, request }) => {
    [hatalar, putlar, yanitlar] = [[], [], []];
    page.on("console", (m) => {
      if (m.type() === "error") hatalar.push(m.text());
    });
    page.on("pageerror", (e) => hatalar.push(String(e)));
    page.on("request", (r) => {
      if (putMu(r)) putlar.push(r);
    });
    page.on("response", async (r) => {
      if (!surukleMi(r) || r.status() !== 200) return;
      const J = (await r.json().catch(() => null)) as SurukleYaniti | null; // iptal edilen istekte gövde yok
      if (J?.fark !== undefined) yanitlar.push(J);
    });
    expect((await request.post("/api/sifirla")).status()).toBe(200);
  });

  test.afterEach(() => {
    expect(hatalar, "konsolda hata olmamalı").toEqual([]);
  });

  test("tutamak seçili adımın ölçüsünde durur", async ({ page }) => {
    await ac(page, CEP);
    const d = page.getByTestId("olcu-tutamak");
    await expect(d).toHaveCount(1);
    await expect(d).toHaveAttribute("data-adim", "cep");
    await expect(d).toHaveAttribute("data-olcu", "mesafe");
    await expect(d).not.toHaveAttribute("aria-disabled", "true");
    expect(await deger(d)).toBe(8);

    // Düğmenin merkezi kancadaki ekran izinde; değer aynı
    const t = await tutamakPx(page, "cep");
    expect([t.adim, t.olcu, t.deger]).toEqual(["cep", "mesafe", 8]);
    const k = (await d.boundingBox())!;
    expect(Math.hypot(k.x + k.width / 2 - t.px[0], k.y + k.height / 2 - t.px[1])).toBeLessThanOrEqual(1.5);
    // Cep aşağı doğru derinleşir: üstten bakan kamerada ölçü artınca iz sayfada aşağı kayar
    expect(t.eksenPx[1]).toBeGreaterThan(0);

    // Adım değişince tutamaklar değişir: plaka eskizinin iki boyu; ölçüsüz delik eskizinde yok
    await adimSec(page, 1);
    await expect(d).toHaveCount(2);
    expect(await d.evaluateAll((e) => e.map((x) => (x as HTMLElement).dataset.olcu))).toEqual(["olculer/4", "olculer/5"]);
    await adimSec(page, 5);
    await expect(d).toHaveCount(0);
  });

  test("araç seçiliyken ve eskiz açıkken tutamak yok", async ({ page }) => {
    await ac(page, CEP);
    const d = page.getByTestId("olcu-tutamak");
    await expect(d).toHaveCount(1);
    await page.getByTestId("eskiz-alani").hover();
    await page.keyboard.press("h");
    await expect.poll(() => kanca(page, (k) => k.arac())).toBe("delik");
    await expect(d).toHaveCount(0);
    await page.keyboard.press("Escape");
    await expect.poll(() => kanca(page, (k) => k.arac())).toBeNull();
    await expect(d).toHaveCount(1);
    await page.getByTestId("duzlem-xy").click();
    await expect(d).toHaveCount(0);
  });

  test("kamera dönünce tutamak ölçüsünü izler", async ({ page }) => {
    await ac(page, DELIKLER); // köşe deliği dönme merkezinden uzakta: iz belirgin kayar
    const once = await tutamakPx(page, "delikler");
    const a = (await page.getByTestId("eskiz-alani").boundingBox())!;
    const [x, y] = [a.x + a.width * 0.15, a.y + a.height * 0.75]; // parçanın ve tutamağın dışında
    await page.mouse.move(x, y);
    await page.mouse.down();
    await page.mouse.move(x + 90, y - 40, { steps: 6 });
    await page.mouse.up();
    const sonra = await tutamakPx(page, "delikler");
    expect(Math.hypot(sonra.px[0] - once.px[0], sonra.px[1] - once.px[1])).toBeGreaterThan(5);
    const k = (await tutamak(page, "delikler", "d").boundingBox())!;
    expect(Math.hypot(k.x + k.width / 2 - sonra.px[0], k.y + k.height / 2 - sonra.px[1])).toBeLessThanOrEqual(1.5);
    expect(putlar).toHaveLength(0);
  });

  test("sürükle, bırak, Ctrl Z", async ({ page }) => {
    await ac(page, CEP);
    const ilk = await modelOku(page);
    const etiket = await geriAlEtiketi(page);
    const d = tutamak(page, "cep", "mesafe");

    // Sürüklerken: canlı katı ve fark; sunucudaki model değişmez
    const agBekle = page.waitForResponse((r) => yolu(r) === `${KOMUT}surukle/ag`);
    await tutVeTasi(page, "cep", 2);
    await expect.poll(() => kanca(page, (k) => k.surukleniyor())).toBe(true);
    expect((await agBekle).status()).toBe(200);
    const v = await deger(d);
    expect(katMi(v, 0.5), `${v} 0.5'in katı olmalı`).toBe(true);
    expect(Math.abs(v - 10)).toBeLessThanOrEqual(0.5);
    const J = await panelYanitlaAyni(page, yanitlar, v);
    // Karar 5: bağlı ölçüde parametre değişir ve panel bunu adıyla yazar (eski → yeni)
    expect(J.degisen).toEqual({ tur: "parametre", ad: "cep_derinligi", eski: 8, yeni: v });
    const degisen = page.getByTestId("fark-paneli").getByTestId("fark-degisen");
    await expect(degisen).toContainText("cep_derinligi");
    await expect(degisen).toContainText(new RegExp(`8\\D+${String(v).replace(".", "[.,]")}`));
    expect(J.fark!.dt).toBeGreaterThan(0); // daha derin cep daha uzun sürer
    expect(putlar).toHaveLength(0);
    expect(await modelOku(page)).toEqual(ilk);

    // Bırakınca bir kez yazılır; adımdaki ifade durur, parametre değişir
    await page.mouse.up();
    await expect.poll(() => kanca(page, (k) => k.surukleniyor())).toBe(false);
    await expect.poll(async () => (await modelOku(page)).parametreler.cep_derinligi).toBe(v);
    expect(await modelOku(page)).toEqual({ ...ilk, parametreler: { ...ilk.parametreler, cep_derinligi: v } });
    expect(putlar).toHaveLength(1);
    expect(await geriAlEtiketi(page)).not.toBe(etiket);
    // Seçili adım ve panel kalır; tutamak yeni değerde
    expect(await kanca(page, (k) => k.gecmisK())).toBe(CEP);
    await expect(d).toHaveAttribute("data-deger", String(v));
    await expect(page.getByTestId("fark-paneli")).toBeVisible();
    await expect(degisen).toContainText("cep_derinligi");

    // Bütün sürükleme tek geri al kaydıdır
    await page.keyboard.press("Control+z");
    await expect.poll(() => modelOku(page)).toEqual(ilk);
    expect(await geriAlEtiketi(page)).toBe(etiket);
    await expect(page.getByTestId("fark-paneli")).toHaveCount(0); // başka bir değişiklikte kalkar
    await adimSec(page, CEP); // geri almadan sonra hangi adımın seçili kaldığı burada sınanmaz
    await expect(d).toHaveAttribute("data-deger", "8");
  });

  test("Esc vazgeçer, eski katı geri gelir", async ({ page }) => {
    await ac(page, DELIKLER);
    const ilk = await modelOku(page);
    const etiket = await geriAlEtiketi(page);
    const d = tutamak(page, "delikler", "d");
    await expect.poll(() => kanca(page, (k) => k.agBayt())).toBeGreaterThan(0);
    const bayt = await kanca(page, (k) => k.agBayt());

    // Çap büyüyünce silindirler daha çok üçgenle çizilir: önizlenen ağın boyu değişir
    await tutVeTasi(page, "delikler", 4);
    await expect.poll(() => deger(d)).toBeGreaterThan(8);
    await expect.poll(() => kanca(page, (k) => k.agBayt())).not.toBe(bayt);

    await page.keyboard.press("Escape");
    await expect.poll(() => kanca(page, (k) => k.surukleniyor())).toBe(false);
    await expect(d).toHaveAttribute("data-deger", "6.6");
    await expect.poll(() => kanca(page, (k) => k.agBayt())).toBe(bayt);
    await page.mouse.up(); // Esc'ten sonraki bırakma bir şey yazmaz
    await page.waitForTimeout(600); // gecikmeli istek kalmışsa ortaya çıksın
    expect(putlar).toHaveLength(0);
    expect(await modelOku(page)).toEqual(ilk);
    expect(await geriAlEtiketi(page)).toBe(etiket);
    expect(await kanca(page, (k) => k.agBayt())).toBe(bayt);
    await expect(d).toHaveAttribute("data-deger", "6.6");
  });

  for (const [tus, adim] of [
    ["Shift", 0.1],
    ["Control", 1],
  ] as const) {
    test(`${tus} ile ${adim} mm adım`, async ({ page }) => {
      await ac(page, CEP);
      const d = tutamak(page, "cep", "mesafe");
      const t = await tutamakPx(page, "cep");
      await page.keyboard.down(tus);
      await page.mouse.move(...t.px);
      await page.mouse.down();
      const gorulen = new Set<number>();
      for (let mm = 0.3; mm <= 3.01; mm += 0.3) {
        await page.mouse.move(t.px[0] + mm * t.eksenPx[0], t.px[1] + mm * t.eksenPx[1]);
        await expect.poll(async () => Math.abs((await deger(d)) - (8 + mm))).toBeLessThanOrEqual(adim / 2 + 0.3);
        gorulen.add(await deger(d));
      }
      for (const v of gorulen) expect(katMi(v, adim), `${v}, adım ${adim}`).toBe(true);
      // Shift gerçekten 0.5'ten ince: en az bir ara değer 0.5'in katı değil
      if (adim < 0.5) expect([...gorulen].some((v) => !katMi(v, 0.5))).toBe(true);
      await page.keyboard.press("Escape");
      await page.mouse.up();
      await page.keyboard.up(tus);
      expect(putlar).toHaveLength(0);
    });
  }

  test("klavye: oklar önizler, Enter yazar, Esc vazgeçer", async ({ page }) => {
    await ac(page, CEP);
    const ilk = await modelOku(page);
    const d = tutamak(page, "cep", "mesafe");
    await d.focus();
    await page.keyboard.press("ArrowUp");
    await expect(d).toHaveAttribute("data-deger", "8.5");
    await page.keyboard.press("ArrowUp");
    await expect(d).toHaveAttribute("data-deger", "9");
    await page.keyboard.press("ArrowDown");
    await expect(d).toHaveAttribute("data-deger", "8.5");
    await panelYanitlaAyni(page, yanitlar, 8.5);
    expect(putlar).toHaveLength(0);
    expect(await modelOku(page)).toEqual(ilk);
    await expect(d).toBeFocused(); // önizleme gelince odak kaybolmaz

    await page.keyboard.press("Enter");
    const yazilan = { ...ilk, parametreler: { ...ilk.parametreler, cep_derinligi: 8.5 } };
    await expect.poll(() => modelOku(page)).toEqual(yazilan);
    expect(putlar).toHaveLength(1);
    await expect(d).toHaveAttribute("data-deger", "8.5");

    await d.focus();
    await page.keyboard.press("ArrowDown");
    await expect(d).toHaveAttribute("data-deger", "8");
    await page.keyboard.press("Escape");
    await expect(d).toHaveAttribute("data-deger", "8.5");
    await page.waitForTimeout(600);
    expect(putlar).toHaveLength(1);
    expect(await modelOku(page)).toEqual(yazilan);

    await page.keyboard.press("Control+z");
    await expect.poll(() => modelOku(page)).toEqual(ilk);
  });

  test("düz sayı ölçüde adımın kendisi değişir", async ({ page }) => {
    await ac(page, DELIKLER);
    const ilk = await modelOku(page);
    const d = tutamak(page, "delikler", "d");
    await tutVeTasi(page, "delikler", 2);
    const v = await deger(d);
    expect(katMi(v, 0.5)).toBe(true); // 6.6 + 2 → 0.5'in katına
    const J = await panelYanitlaAyni(page, yanitlar, v);
    expect(J.degisen).toEqual({ tur: "olcu", ad: "delikler/d", eski: 6.6, yeni: v });
    await page.mouse.up();
    await expect.poll(async () => (await modelOku(page)).adimlar[DELIKLER - 1].d).toBe(v);
    expect((await modelOku(page)).parametreler).toEqual(ilk.parametreler);
    expect(putlar).toHaveLength(1);
  });

  test("fark paneli başka adım seçilince kalkar", async ({ page }) => {
    await ac(page, CEP);
    const d = tutamak(page, "cep", "mesafe");
    await d.focus();
    await page.keyboard.press("ArrowUp");
    await panelYanitlaAyni(page, yanitlar, 8.5);
    await page.keyboard.press("Enter");
    await expect.poll(() => putlar.length).toBe(1);
    await expect.poll(async () => (await modelOku(page)).parametreler.cep_derinligi).toBe(8.5);
    await expect(page.getByTestId("fark-paneli")).toBeVisible();
    await adimSec(page, 2);
    await expect(page.getByTestId("fark-paneli")).toHaveCount(0);
  });

  test("ifadeye bağlı ölçü kilitli", async ({ page, request }) => {
    const m = (await (await request.get(MODEL)).json()) as Model;
    m.adimlar[CEP - 1].mesafe = "=cep_derinligi/2";
    expect((await request.put(MODEL, { data: m })).status()).toBe(200);
    await ac(page, CEP);
    const istekler: string[] = [];
    page.on("request", (r) => {
      if (yolu(r).startsWith(`${KOMUT}surukle`)) istekler.push(r.url());
    });
    const d = tutamak(page, "cep", "mesafe");
    await expect(d).toHaveAttribute("aria-disabled", "true");
    await expect(d).toHaveAttribute("data-deger", "4");
    expect(((await d.getAttribute("title")) ?? "").trim(), "neden yazmalı").not.toBe("");
    await tutVeTasi(page, "cep", 2);
    expect(await kanca(page, (k) => k.surukleniyor())).toBe(false);
    await page.mouse.up();
    await d.focus();
    await page.keyboard.press("ArrowUp");
    await page.keyboard.press("Enter");
    await page.waitForTimeout(600);
    await expect(d).toHaveAttribute("data-deger", "4");
    expect(istekler).toEqual([]);
    expect(putlar).toHaveLength(0);
  });

  test("geciken eski yanıt yenisini ezmez", async ({ page }) => {
    await ac(page, CEP);
    // İlk /surukle yanıtı (8.5) 1.5 s bekletilir; bu arada 9'a geçilir.
    let ilkGonderildi = false;
    let ilkBitti = false;
    await page.route(`**${KOMUT}surukle`, async (route) => {
      if (ilkGonderildi) return route.continue();
      ilkGonderildi = true;
      const r = await route.fetch();
      await new Promise((f) => setTimeout(f, 1500));
      await route.fulfill({ response: r }).catch(() => undefined); // sayfa isteği iptal etmiş olabilir
      ilkBitti = true;
    });
    const d = tutamak(page, "cep", "mesafe");
    await d.focus();
    await page.keyboard.press("ArrowUp");
    await expect.poll(() => ilkGonderildi).toBe(true);
    await page.keyboard.press("ArrowUp");
    await expect(d).toHaveAttribute("data-deger", "9");
    await expect.poll(() => ilkBitti).toBe(true);
    await expect.poll(() => yanitlar.some((J) => J.degisen.yeni === 9)).toBe(true);
    await page.waitForTimeout(300); // eski yanıt işlenecekse işlensin
    const dogru = yanitlar.find((J) => J.degisen.yeni === 9)!;
    const panel = page.getByTestId("fark-paneli");
    await expect(panel.getByTestId("fark-degisen")).toContainText(/8\D+9/);
    expect(Number(await panel.getByTestId("fark-sure").getAttribute("data-dt"))).toBeCloseTo(dogru.fark!.dt, 6);
    await expect(d).toHaveAttribute("data-deger", "9");
    await page.keyboard.press("Escape");
  });

  test("plan yapılamazsa neden panelde yazar, bırakınca yine yazılır", async ({ page }) => {
    await ac(page, CEP);
    const neden = "Deneme nedeni: takım yok";
    await page.route(`**${KOMUT}surukle`, async (route) => {
      const r = await route.fetch();
      await route.fulfill({ response: r, json: { ...(await r.json()), fark: null, plan_hata: neden } }).catch(() => undefined);
    });
    const d = tutamak(page, "cep", "mesafe");
    await d.focus();
    await page.keyboard.press("ArrowUp");
    const panel = page.getByTestId("fark-paneli");
    await expect(panel.getByTestId("fark-hata")).toContainText(neden);
    await expect(panel.getByTestId("fark-degisen")).toContainText("cep_derinligi");
    await expect(panel.getByTestId("fark-islem")).toHaveCount(0);
    await page.keyboard.press("Enter");
    await expect.poll(async () => (await modelOku(page)).parametreler.cep_derinligi).toBe(8.5);
  });
});
