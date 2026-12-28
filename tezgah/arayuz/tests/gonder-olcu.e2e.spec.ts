// SPEC 63 / SPEC 30 — "Tezgâha gönder…" penceresinde eksen kursu, çekilme, takım boyu ve iş sıfırı (Playwright).
// Yalnızca yerelde (pre-push) çalışır. Testler yalnız SPEC'lerden ve pencere sözleşmesinden (proje dosyası
// gonder-ekrani/sozlesme-takim-boyu.md) yazıldı; pencerenin kodu okunmadı.
//
// gonder.e2e.spec.ts gibi: kendi sunucusunu geçici bir klasörde, ayrı kapıda açar; gönderme hedefi de o geçici
// klasörün altındadır. Gerçek tezgâh tanımlarına ve gönderim kaydına dokunulmaz.

import { expect, test, type Page } from "@playwright/test";
// @types/node bilerek bağımlılık değil (bkz. playwright.config.ts).
// @ts-ignore
import { spawn } from "node:child_process";
// @ts-ignore
import * as fs from "node:fs";
// @ts-ignore
import { tmpdir } from "node:os";
// @ts-ignore
import * as yol from "node:path";
// @ts-ignore
import { fileURLToPath } from "node:url";
import "../src/kanca";

declare const process: { env: Record<string, string | undefined> };

const KAPI = 8727; // 8725: ortak sunucu, 8726: gonder.e2e.spec.ts
const ADRES = `http://127.0.0.1:${KAPI}`;
const DEPO: string = fileURLToPath(new URL("../../..", import.meta.url));
const KURS = { x: [-400, 400], y: [-250, 250], z: [-500, 0] };
const KURS_ALANLARI = {
  "tezgah-x-min": "-400",
  "tezgah-x-max": "400",
  "tezgah-y-min": "-250",
  "tezgah-y-max": "250",
  "tezgah-z-min": "-500",
  "tezgah-z-max": "0",
};
const BOYLAR = { "gonder-boy-1": "120", "gonder-boy-2": "95.5", "gonder-boy-3": "140", "gonder-boy-4": "110" };
const SIFIR = { "gonder-sifir-x": "-200", "gonder-sifir-y": "-100", "gonder-sifir-z": "-450" };

test.use({ baseURL: ADRES });

test.describe("Tezgâha gönder: takım boyu ve iş sıfırı @slow", () => {
  let kok: string;
  let hedef: string; // tezgâhın okuduğu (geçici) klasör
  let sunucu: { kill(): void; exitCode: number | null };

  const hedeflerDosyasi = () => yol.join(kok, "yerel_parcalar", "dnc-hedefleri.json");
  const dosyalar = (): string[] => fs.readdirSync(hedef).sort();
  const tanimliAdlar = (): string[] =>
    fs.existsSync(hedeflerDosyasi())
      ? Object.keys(JSON.parse(fs.readFileSync(hedeflerDosyasi(), "utf-8")).tezgahlar).sort()
      : [];

  test.beforeAll(async () => {
    kok = fs.mkdtempSync(yol.join(tmpdir(), "tezgah-olcu-"));
    hedef = yol.join(kok, "hedef");
    let python = process.env.TEZGAH_PYTHON ?? "python";
    if (/[\\/]/.test(python)) python = yol.resolve(python);
    const secenek = { cwd: kok, env: { ...process.env, PYTHONPATH: DEPO }, stdio: "inherit" };
    sunucu = spawn(python, ["-m", "tezgah", "--port", String(KAPI), "--tarayici-yok"], secenek);
    await expect
      .poll(
        async () => {
          if (sunucu.exitCode !== null) throw new Error("test sunucusu açılamadı");
          return fetch(`${ADRES}/api/isler`).then(
            (r) => r.status,
            () => 0,
          );
        },
        { timeout: 45_000 },
      )
      .toBe(200);
  });

  test.afterAll(() => {
    sunucu?.kill();
    if (kok) fs.rmSync(kok, { recursive: true, force: true });
  });

  test.beforeEach(() => {
    fs.rmSync(yol.join(kok, "yerel_parcalar"), { recursive: true, force: true });
    fs.rmSync(hedef, { recursive: true, force: true });
    fs.mkdirSync(hedef);
  });

  async function tezgahEkle(page: Page, ad: string, kontrolor = "fanuc", ek: object = { kurs: KURS }): Promise<void> {
    const tool_slots = kontrolor === "grbl" ? null : 20;
    const r = await page.request.post("/api/ekran/freze/gonder/hedef", {
      data: { ad, kontrolor, klasor: hedef, rpm_max: 12000, feed_max: 10000, tool_slots, ...ek },
    });
    expect(r.status(), await r.text()).toBe(200);
  }

  async function pencereAc(page: Page): Promise<void> {
    await page.goto("/#/freze");
    await page.waitForFunction(() => window.__tezgah?.hazir === true, null, { timeout: 30_000 });
    await page.getByTestId("gcode-gonder").click();
    await expect(page.getByTestId("gonder-kutu")).toBeVisible();
  }

  /** Alanı doldurur ve odaktan çıkar (change olayı). */
  async function yaz(page: Page, testid: string, deger: string): Promise<void> {
    const el = page.getByTestId(testid);
    await el.fill(deger);
    await el.blur();
  }

  async function doldur(page: Page, alanlar: Record<string, string>): Promise<void> {
    for (const [testid, deger] of Object.entries(alanlar)) await yaz(page, testid, deger);
  }

  /** Alanlarda beklenen sayılar var mı ("95.5" ile "95.50" aynı sayılır). */
  async function sayilar(page: Page, alanlar: Record<string, string>): Promise<void> {
    for (const [testid, deger] of Object.entries(alanlar)) {
      await expect.poll(async () => Number((await page.getByTestId(testid).inputValue()) || NaN)).toBe(Number(deger));
    }
  }

  async function tezgahFormu(page: Page, kontrolor: string): Promise<void> {
    await page.getByTestId("tezgah-ad").fill("DIK-1");
    await page.getByTestId("tezgah-kontrolor").selectOption(kontrolor);
    await page.getByTestId("tezgah-klasor").fill(hedef);
    await page.getByTestId("tezgah-rpm").fill("12000");
    await page.getByTestId("tezgah-feed").fill("10000");
    await page.getByTestId("tezgah-yuva").fill("20");
  }

  test("kurslu tezgâh formdan eklenir; ölçüler girilince çekilmeli program gönderilir", async ({ page }) => {
    await pencereAc(page);
    await tezgahFormu(page, "fanuc");
    await doldur(page, { ...KURS_ALANLARI, "tezgah-cekilme": "0" });
    await page.getByTestId("tezgah-kaydet").click();
    await expect(page.getByTestId("gonder-tezgah")).toHaveValue("DIK-1");

    await yaz(page, "gonder-no", "12");
    await yaz(page, "gonder-operator", "operator1");
    await expect(page.getByTestId("gonder-olcu-eksik")).toBeVisible();
    await doldur(page, { ...BOYLAR, ...SIFIR });
    await expect(page.getByTestId("gonder-olcu-eksik")).toBeHidden();
    await expect(page.getByTestId("gonder-metin")).toContainText("G53 G0 Z0");
    expect(dosyalar()).toEqual([]);
    await page.getByTestId("gonder-onay").check();
    await page.getByTestId("gonder-onayla").click();
    await expect(page.getByTestId("gonder-sonuc")).toBeVisible();
    expect(dosyalar()).toEqual(["O0012"]);
    const program: string = fs.readFileSync(yol.join(hedef, "O0012"), "utf-8");
    expect(program.match(/G53 G0 Z0/g)).toHaveLength(4); // dört takım
  });

  for (const bos of Object.keys(KURS_ALANLARI)) {
    test(`kursun bir değeri boşsa (${bos}) tezgâh eklenmez`, async ({ page }) => {
      await pencereAc(page);
      await tezgahFormu(page, "fanuc");
      await doldur(page, { ...KURS_ALANLARI, [bos]: "" });
      await page.getByTestId("tezgah-kaydet").click();
      await expect(page.getByTestId("gonder-hata")).toBeVisible();
      await expect(page.getByTestId("gonder-hata")).not.toBeEmpty();
      await expect(page.getByTestId("tezgah-ad")).toHaveValue("DIK-1"); // form açık, yazılanlar duruyor
      expect(tanimliAdlar()).toEqual([]);
    });
  }

  test("çekilme alanı grbl ve sinumerik'te gizli, diğerlerinde görünür", async ({ page }) => {
    await pencereAc(page);
    for (const [k, gorunur] of [
      ["grbl", false],
      ["fanuc", true],
      ["sinumerik", false],
      ["haas", true],
      ["heidenhain", true],
    ] as const) {
      await page.getByTestId("tezgah-kontrolor").selectOption(k);
      await expect(page.getByTestId("tezgah-cekilme")).toBeVisible({ visible: gorunur });
    }
  });

  test("ölçü eksikken uyarı görünür ve gönderilemez", async ({ page }) => {
    await tezgahEkle(page, "DIK-1");
    await pencereAc(page);
    await yaz(page, "gonder-no", "12");
    await yaz(page, "gonder-operator", "operator1");
    const eksik = page.getByTestId("gonder-olcu-eksik");
    const onayla = page.getByTestId("gonder-onayla");
    const alanlar = Object.entries({ ...BOYLAR, ...SIFIR });
    // Son alan dolana kadar eksiktir.
    for (const [testid, deger] of alanlar) {
      await expect(eksik).toBeVisible();
      await expect(onayla).toBeDisabled();
      await yaz(page, testid, deger);
    }
    await expect(eksik).toBeHidden();
    await page.getByTestId("gonder-onay").check();
    await expect(onayla).toBeEnabled();
    // Tek bir ölçü silinince yeniden kapanır.
    await yaz(page, "gonder-boy-3", "");
    await expect(eksik).toBeVisible();
    await expect(onayla).toBeDisabled();
    expect(dosyalar()).toEqual([]);
  });

  test("ölçü değişince onay düşer", async ({ page }) => {
    await tezgahEkle(page, "DIK-1");
    await pencereAc(page);
    await yaz(page, "gonder-no", "12");
    await yaz(page, "gonder-operator", "operator1");
    await doldur(page, { ...BOYLAR, ...SIFIR });
    const onay = page.getByTestId("gonder-onay");
    const onayla = page.getByTestId("gonder-onayla");
    for (const [testid, deger] of [
      ["gonder-boy-2", "96"],
      ["gonder-sifir-z", "-449"],
    ]) {
      await onay.check();
      await expect(onayla).toBeEnabled();
      await yaz(page, testid, deger);
      await expect(onay).not.toBeChecked();
      await expect(onayla).toBeDisabled();
    }
    expect(dosyalar()).toEqual([]);
  });

  test("kurs dışına çıkan iş sıfırı hata gösterir ve gönderilemez", async ({ page }) => {
    await tezgahEkle(page, "DIK-1");
    await pencereAc(page);
    await yaz(page, "gonder-no", "12");
    await yaz(page, "gonder-operator", "operator1");
    await doldur(page, { ...BOYLAR, ...SIFIR, "gonder-sifir-x": "300" });
    await expect(page.getByTestId("gonder-hata")).toContainText("431"); // 131 + 300 > 400
    await expect(page.getByTestId("gonder-onayla")).toBeDisabled();
    await yaz(page, "gonder-sifir-x", "-200");
    await expect(page.getByTestId("gonder-hata")).toBeHidden();
    await page.getByTestId("gonder-onay").check();
    await expect(page.getByTestId("gonder-onayla")).toBeEnabled();
    expect(dosyalar()).toEqual([]);
  });

  test("kurssuz grbl yalnız takım boylarını ister", async ({ page }) => {
    await tezgahEkle(page, "ROUTER", "grbl", {});
    await pencereAc(page);
    await yaz(page, "gonder-ad", "CEP_1");
    await yaz(page, "gonder-operator", "operator1");
    await expect(page.getByTestId("gonder-olcu-eksik")).toBeVisible();
    await expect(page.getByTestId("gonder-sifir-x")).toBeHidden();
    await doldur(page, BOYLAR);
    await expect(page.getByTestId("gonder-olcu-eksik")).toBeHidden();
    await expect(page.getByTestId("gonder-metin")).toContainText(/G43\.1 Z-24\.5/); // 95.5 − 120
    await page.getByTestId("gonder-onay").check();
    await page.getByTestId("gonder-onayla").click();
    await expect(page.getByTestId("gonder-sonuc")).toBeVisible();
    expect(dosyalar()).toEqual(["CEP_1.nc"]);
  });

  test("kurssuz fanuc ölçü istemez", async ({ page }) => {
    await tezgahEkle(page, "DIK-1", "fanuc", {});
    await pencereAc(page);
    await yaz(page, "gonder-no", "12");
    await yaz(page, "gonder-operator", "operator1");
    await expect(page.getByTestId("gonder-metin")).toContainText("O0012");
    await expect(page.getByTestId("gonder-olcu-eksik")).toBeHidden();
    await expect(page.getByTestId("gonder-sifir-x")).toBeHidden();
    await page.getByTestId("gonder-onay").check();
    await expect(page.getByTestId("gonder-onayla")).toBeEnabled();
  });

  test("gönderimden sonra ölçüler aynı tezgâhta dolu, başka tezgâhta boş gelir", async ({ page }) => {
    await tezgahEkle(page, "DIK-1");
    await tezgahEkle(page, "DIK-2");
    await pencereAc(page);
    await page.getByTestId("gonder-tezgah").selectOption("DIK-1");
    await yaz(page, "gonder-no", "12");
    await yaz(page, "gonder-operator", "operator1");
    await doldur(page, { ...BOYLAR, ...SIFIR });
    await page.getByTestId("gonder-onay").check();
    await page.getByTestId("gonder-onayla").click();
    await expect(page.getByTestId("gonder-sonuc")).toBeVisible();
    await page.getByTestId("gonder-tamam").click();
    await expect(page.getByTestId("gonder-kutu")).toBeHidden();

    await page.getByTestId("gcode-gonder").click();
    await page.getByTestId("gonder-tezgah").selectOption("DIK-1");
    await sayilar(page, { ...BOYLAR, ...SIFIR });
    await expect(page.getByTestId("gonder-olcu-eksik")).toBeHidden();
    await expect(page.getByTestId("gonder-onay")).not.toBeChecked(); // ölçü hatırlanır, onay hatırlanmaz

    // Takım boyları tezgâhın kendi magazinine aittir.
    await page.getByTestId("gonder-tezgah").selectOption("DIK-2");
    await expect(page.getByTestId("gonder-olcu-eksik")).toBeVisible();
    await expect(page.getByTestId("gonder-boy-1")).toHaveValue("");
  });
});
