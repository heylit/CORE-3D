// SPEC 65b eki — WebGL bağlam kaybı, Görünüm paneli ve parçaların kadraja sığması (Playwright, @slow). Yalnızca
// yerelde, pre-push'ta çalışır (CI'da yok). Testler specs/65b-pbr-gorunum.md'den ve şu üç beklentiden yazıldı;
// uygulama gövdeleri okunmadı:
//   B1  Freze, Model ve Görünüm'de WebGL bağlamı düşüp geri gelince 3B alan kullanıcı bir şey yapmadan yeniden
//       çizilir. Görünüm'de ortam yansıması da geri gelir.
//   B2  Görünüm'ün sağ panelinde her parçanın malzemesi ve bitim tanımlı yüzü yazar. Mod düğmelerinde
//       aria-pressed etkin modu gösterir, komut paletinden geçişte de.
//   B3  Parçalar 400 ve 1440 px genişlikte kesilmeden görünür.
//
// Çizim kanca bayrağından değil piksellerden okunur: canvas dışındaki her şey gizlenip ekran görüntüsü alınır.
//
// Varsayımlar (metinde açık değil):
//   - Sağ panel #sag, 3B alan "#gorunum canvas" (index.html); mod düğmeleri ve kanca gorunum.spec.ts'teki gibi.
//   - Panelde bir parçanın bilgisi adından sonra, sıradaki parça adından önce yazar (liste ya da tablo olabilir).
//   - Palette mod adı yazılınca o modun komutu çıkar ("… ekranına geç" komutları mod komutu sayılmaz).
//   - Görünüm'de sahne zemini düz renktir ve parçalar dışında bir şey çizilmez (gorunum.spec.ts K7 ile aynı).

import { expect, test, type Page } from "@playwright/test";
import { ACESFilmicToneMapping } from "three";
import "../src/kanca";

type Kutu = [number, number, number, number];
type Mod = "gercekci" | "teknik" | "analiz";

interface Kanca {
  mod(): Mod;
  malzemeler(bilesen: string): unknown[];
  ortamVar(): boolean;
  tonEsleme(): number;
  ekranKutusu(bilesen: string): Kutu | null;
}

interface Resim {
  w: number;
  h: number;
  d: number[];
}

const TUVAL = "#gorunum canvas";
const UYGULANMAMIS = 'SPEC 65b: "gorunum" ekranı henüz yok (uygulanmamış)';
const MODLAR: Mod[] = ["gercekci", "teknik", "analiz"];

/** Örnek montaj (SPEC 65b K4): ad ve malzemenin panelde aranan biçimi (küçük harfe çevrilmiş metinde). */
const PARCALAR = [
  { bilesen: "govde", ad: /g[öo]vde/, malzeme: /c45|1\.0503/ },
  { bilesen: "kapak", ad: /kapak/, malzeme: /6061/ },
  { bilesen: "blok", ad: /blok/, malzeme: /pom/ },
];

/** Ekran yoksa testi beklenen hata olarak işaretler ve hemen düşürür (gorunum.spec.ts ile aynı). */
async function uygulanmamissaDus(page: Page): Promise<void> {
  const liste: { ad: string }[] = (await (await page.request.get("/api/ekranlar")).json()).ekranlar;
  const var_ = liste.some((e) => e.ad === "gorunum");
  test.fail(!var_, UYGULANMAMIS);
  if (!var_) throw new Error(UYGULANMAMIS);
}

async function ac(page: Page, ekran: string): Promise<void> {
  await page.goto(`/#/${ekran}`);
  await page.waitForFunction(
    (ad) => {
      const t = window.__tezgah;
      if (t?.hazir !== true) return false;
      if (ad === "model") return (t.model as { hazir?: boolean } | undefined)?.hazir === true;
      if (ad === "gorunum") {
        try {
          return (t.gorunum as Kanca).malzemeler("govde").length > 0;
        } catch {
          return false; // örnek montaj henüz yüklenmedi: kanca bileşeni tanımıyor
        }
      }
      return true;
    },
    ekran,
    { timeout: 30_000 },
  );
}

/** window.__tezgah.gorunum.<yontem>(...argumanlar) */
async function kanca<Y extends keyof Kanca>(
  page: Page,
  yontem: Y,
  ...argumanlar: Parameters<Kanca[Y]>
): Promise<ReturnType<Kanca[Y]>> {
  return page.evaluate(
    ([y, a]) => (window.__tezgah!.gorunum as Record<string, (...x: unknown[]) => unknown>)[y as string](...(a as unknown[])),
    [yontem, argumanlar] as const,
  ) as Promise<ReturnType<Kanca[Y]>>;
}

/** Yalnız 3B tuval görünür kalır; yerleşim değişmez (visibility). */
async function yalnizTuval(page: Page): Promise<void> {
  await page.addStyleTag({
    content: `body * { visibility: hidden !important } ${TUVAL} { visibility: visible !important }`,
  });
}

async function ekranGoruntusu(page: Page): Promise<string> {
  return (await page.locator(TUVAL).screenshot()).toString("base64");
}

async function resim(page: Page, png?: string): Promise<Resim> {
  png ??= await ekranGoruntusu(page);
  return page.evaluate(async (b64) => {
    const img = new Image();
    img.src = `data:image/png;base64,${b64}`;
    await img.decode();
    const c = document.createElement("canvas");
    c.width = img.width;
    c.height = img.height;
    const ctx = c.getContext("2d")!;
    ctx.drawImage(img, 0, 0);
    return { w: c.width, h: c.height, d: Array.from(ctx.getImageData(0, 0, c.width, c.height).data) };
  }, png);
}

/** Görüntü durulana (iki ardışık kare aynı olana) kadar bekler: yükleme ve kamera geçişleri biter. */
async function durgunResim(page: Page): Promise<Resim> {
  let once = await ekranGoruntusu(page);
  for (let i = 0; i < 40; i++) {
    await page.waitForTimeout(250);
    const simdi = await ekranGoruntusu(page);
    if (once === simdi) return resim(page, simdi);
    once = simdi;
  }
  throw new Error("3B alan durulmadı (40 karşılaştırma)");
}

function pikselFarkli(a: number[], i: number, b: number[], j: number, esik: number): boolean {
  return Math.max(Math.abs(a[i] - b[j]), Math.abs(a[i + 1] - b[j + 1]), Math.abs(a[i + 2] - b[j + 2])) > esik;
}

/** Farklı piksellerin oranı; eşik sıkıştırma ve dithering payıdır. */
function farkOrani(a: Resim, b: Resim, esik = 6): number {
  if (a.w !== b.w || a.h !== b.h) return 1;
  let n = 0;
  for (let i = 0; i < a.d.length; i += 4) if (pikselFarkli(a.d, i, b.d, i, esik)) n++;
  return n / (a.w * a.h);
}

/** Tuval kesirli pikselde başlayabilir (ör. y = 183,9); görüntünün en dış pikselleri komşu öğeyle karışır. */
const PAY = 2;

/** Zeminden (sol üst köşe rengi) farklı piksellerin sıra numaraları; en dıştaki PAY piksel sayılmaz. */
function parcaPikselleri(r: Resim): number[] {
  const p: number[] = [];
  const zemin = 4 * (PAY * r.w + PAY);
  for (let y = PAY; y < r.h - PAY; y++) {
    for (let x = PAY; x < r.w - PAY; x++) {
      const i = y * r.w + x;
      if (pikselFarkli(r.d, 4 * i, r.d, zemin, 6)) p.push(i);
    }
  }
  return p;
}

async function baglamiDusur(page: Page): Promise<void> {
  await page.evaluate(async (secici) => {
    const c = document.querySelector<HTMLCanvasElement>(secici)!;
    const gl = (c.getContext("webgl2") ?? c.getContext("webgl")) as WebGLRenderingContext;
    const ek = gl.getExtension("WEBGL_lose_context");
    if (!ek) throw new Error("WEBGL_lose_context yok");
    (window as unknown as { __ek: WEBGL_lose_context }).__ek = ek;
    const dustu = new Promise((r) => c.addEventListener("webglcontextlost", r, { once: true }));
    ek.loseContext();
    await dustu;
  }, TUVAL);
}

async function baglamiGeriVer(page: Page): Promise<void> {
  await page.evaluate(async (secici) => {
    const c = document.querySelector<HTMLCanvasElement>(secici)!;
    const geldi = new Promise((r) => c.addEventListener("webglcontextrestored", r, { once: true }));
    (window as unknown as { __ek: WEBGL_lose_context }).__ek.restoreContext();
    await geldi;
  }, TUVAL);
}

/** aria-pressed="true" olan mod düğmelerinin data-mod değerleri. */
async function basiliModlar(page: Page): Promise<(string | null)[]> {
  return page
    .locator('[data-testid="gorunum-modu"][aria-pressed="true"]')
    .evaluateAll((el) => el.map((e) => (e as HTMLElement).dataset.mod ?? null));
}

async function modBekle(page: Page, mod: Mod): Promise<void> {
  await expect.poll(() => kanca(page, "mod")).toBe(mod);
  await expect.poll(() => basiliModlar(page), "aria-pressed yalnız etkin modda").toEqual([mod]);
  // Basılı olmayanlar da durumunu açıkça söyler ("false"); öznitelik eksikse düğme geçiş düğmesi sayılmaz.
  await expect(page.locator('[data-testid="gorunum-modu"][aria-pressed="false"]')).toHaveCount(MODLAR.length - 1);
}

async function paletleModSec(page: Page, yazi: string, ad: RegExp): Promise<void> {
  await page.keyboard.press("Control+k");
  await page.getByTestId("palet-girdi").fill(yazi);
  await page
    .getByTestId("komut-paleti")
    .getByRole("option")
    .filter({ hasText: ad })
    .filter({ hasNotText: /ekran/i })
    .first()
    .click();
}

test.describe("SPEC 65b bağlam kaybı, panel ve kadraj @slow", () => {
  test.describe.configure({ timeout: 120_000 }); // yazılım GPU'sunda ekran görüntüleri yavaş
  let hatalar: string[];

  test.beforeEach(({ page }) => {
    hatalar = [];
    page.on("console", (m) => {
      if (m.type() === "error") hatalar.push(m.text());
    });
    page.on("pageerror", (e) => hatalar.push(String(e)));
  });

  test.afterEach(() => {
    expect(hatalar, "konsolda hata olmamalı").toEqual([]);
  });

  for (const ekran of ["freze", "model", "gorunum"]) {
    test(`B1 ${ekran}: bağlam geri gelince 3B alan kendiliğinden çizilir`, async ({ page }) => {
      if (ekran === "gorunum") await uygulanmamissaDus(page);
      await ac(page, ekran);
      await yalnizTuval(page);
      const once = await durgunResim(page);

      await baglamiDusur(page);
      // Ön koşul: bağlam düşünce alan gerçekten boşalır; yoksa aşağıdaki karşılaştırma bir şey sınamaz.
      await expect.poll(async () => farkOrani(once, await resim(page)), "bağlam düşünce alan boş").toBeGreaterThan(0.02);

      await baglamiGeriVer(page);
      // Fare, klavye ya da boyut değişikliği yok. Aynı kamera, aynı sahne: görüntü önceki kareyle aynı olmalı.
      // Görünüm'de ortam haritası geri gelmezse metal parçalar kararır, fark %1'i aşar.
      await expect
        .poll(async () => farkOrani(once, await resim(page), 12), { message: "alan yeniden çizildi", timeout: 10_000 })
        .toBeLessThan(0.01);

      if (ekran === "gorunum") {
        expect(await kanca(page, "mod")).toBe("gercekci");
        expect(await kanca(page, "ortamVar")).toBe(true);
        expect(await kanca(page, "tonEsleme")).toBe(ACESFilmicToneMapping);
      }
    });
  }

  test("B2 sağ panelde her parçanın malzemesi ve bitim tanımlı yüzü yazar", async ({ page }) => {
    await uygulanmamissaDus(page);
    await ac(page, "gorunum");
    const panel = page.locator("#sag");
    await expect(panel).toBeVisible();

    // Panel metni parça adlarından bölünür; bir adın ardından sıradaki ada kadar olan metin o parçanındır.
    const bolumler = async (): Promise<Record<string, string>> => {
      const metin = (await panel.innerText()).toLocaleLowerCase("tr");
      const sonuc: Record<string, string> = {};
      let etkin: string | null = null;
      for (const s of metin.split(/(g[öo]vde|kapak|blok)/)) {
        const parca = PARCALAR.find((p) => new RegExp(`^${p.ad.source}$`).test(s));
        if (parca) etkin = parca.bilesen;
        else if (etkin) sonuc[etkin] = (sonuc[etkin] ?? "") + s;
      }
      return sonuc;
    };

    for (const p of PARCALAR) {
      await expect.poll(async () => (await bolumler())[p.bilesen] ?? "", `${p.bilesen}: malzemesi`).toMatch(p.malzeme);
      const t = (await bolumler())[p.bilesen];
      for (const o of PARCALAR.filter((x) => x !== p)) expect(t, `${p.bilesen}: yalnız kendi malzemesi`).not.toMatch(o.malzeme);
      if (p.bilesen === "kapak") {
        expect(t, "kapağın eloksal yüzü yazar").toMatch(/eloksal/);
        expect(t, "bitimin bir yüze ait olduğu yazar").toMatch(/yüz/);
      } else {
        expect(t, `${p.bilesen}: bitim tanımlı yüzü yok`).not.toMatch(/eloksal/);
      }
    }
  });

  test("B2 aria-pressed etkin modu gösterir: açılış, düğme, komut paleti", async ({ page }) => {
    await uygulanmamissaDus(page);
    await ac(page, "gorunum");
    await modBekle(page, "gercekci");

    for (const mod of ["analiz", "teknik", "gercekci"] as const) {
      await page.locator(`[data-testid="gorunum-modu"][data-mod="${mod}"]`).click();
      await modBekle(page, mod);
    }

    await paletleModSec(page, "teknik", /teknik/i);
    await modBekle(page, "teknik");
    await paletleModSec(page, "analiz", /analiz/i);
    await modBekle(page, "analiz");
    await paletleModSec(page, "gerçekçi", /gerçekçi/i);
    await modBekle(page, "gercekci");
  });

  for (const genislik of [400, 1440]) {
    test(`B3 parçalar ${genislik} px genişlikte kesilmeden görünür`, async ({ page }) => {
      await uygulanmamissaDus(page);
      await page.setViewportSize({ width: genislik, height: 900 });
      await ac(page, "gorunum");
      const tuval = page.locator(TUVAL);
      await tuval.scrollIntoViewIfNeeded();
      const kap = (await tuval.boundingBox())!;
      expect(kap.x, "tuval soldan taşmaz").toBeGreaterThanOrEqual(-0.5);
      expect(kap.x + kap.width, "tuval sağdan taşmaz").toBeLessThanOrEqual(genislik + 0.5);

      await page.addStyleTag({ content: "#ipucu { visibility: hidden !important }" }); // kendiliğinden sönen balon
      await durgunResim(page);
      const arayuzle = await resim(page);
      await yalnizTuval(page);
      const cizim = await durgunResim(page);
      expect([arayuzle.w, arayuzle.h]).toEqual([cizim.w, cizim.h]);

      // Her parçanın izdüşümü tuvalin içinde
      for (const { bilesen } of PARCALAR) {
        const k = await kanca(page, "ekranKutusu", bilesen);
        expect(k, `${bilesen} görünür`).not.toBeNull();
        const [x0, y0, x1, y1] = k!;
        expect(x1 - x0, bilesen).toBeGreaterThan(5);
        expect(y1 - y0, bilesen).toBeGreaterThan(5);
        expect(x0, `${bilesen} solda kesilmez`).toBeGreaterThanOrEqual(0);
        expect(y0, `${bilesen} üstte kesilmez`).toBeGreaterThanOrEqual(0);
        expect(x1, `${bilesen} sağda kesilmez`).toBeLessThanOrEqual(kap.width);
        expect(y1, `${bilesen} altta kesilmez`).toBeLessThanOrEqual(kap.height);
      }

      // Kancadan bağımsız: çizilen parça pikselleri tuvalin kenarına değmez
      const parca = parcaPikselleri(cizim);
      expect(parca.length, "parçalar çizildi").toBeGreaterThan(1000);
      const kenar = parca.filter((i) => {
        const x = i % cizim.w;
        const y = Math.floor(i / cizim.w);
        return x === PAY || y === PAY || x === cizim.w - 1 - PAY || y === cizim.h - 1 - PAY;
      });
      expect(kenar.length, "tuval kenarında parça pikseli yok").toBe(0);

      // Panel, düğme ya da başlık parçaların üstünü örtmez
      const ortulu = parca.filter((i) => pikselFarkli(arayuzle.d, 4 * i, cizim.d, 4 * i, 12)).length;
      expect(ortulu / parca.length, "arayüz parçaların üstünü örtmez").toBeLessThan(0.02);
    });
  }
});
