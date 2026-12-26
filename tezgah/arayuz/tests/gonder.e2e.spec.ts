// SPEC 63 — "Tezgâha gönder…" penceresi uçtan uca (Playwright). Yalnızca yerelde (pre-push) çalışır.
// Testler yalnız SPEC 63'ten ve pencere sözleşmesinden (proje dosyası gonder-ekrani/sozlesme.md) yazıldı;
// pencerenin kodu okunmadı.
//
// `yerel_parcalar/` sunucunun çalışma klasörüne görelidir. Geliştiricinin gerçek tezgâh tanımlarına ve gönderim
// kaydına dokunmamak için bu dosya kendi sunucusunu geçici bir klasörde, ayrı kapıda açar; gönderme hedefi de
// o geçici klasörün altındadır.

import { expect, test, type Page } from "@playwright/test";
// @types/node bilerek bağımlılık değil (bkz. playwright.config.ts).
// @ts-ignore
import { spawn, spawnSync } from "node:child_process";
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

const KAPI = 8726;
const ADRES = `http://127.0.0.1:${KAPI}`;
const DEPO: string = fileURLToPath(new URL("../../..", import.meta.url));
const BASKA_PROGRAM = "%\r\nO0012\r\nM30\r\n%\r\n";

test.use({ baseURL: ADRES });

test.describe("Tezgâha gönder penceresi @slow", () => {
  let kok: string;
  let hedef: string; // tezgâhın okuduğu (geçici) klasör
  let sunucu: { kill(): void; exitCode: number | null };

  const hedeflerDosyasi = () => yol.join(kok, "yerel_parcalar", "dnc-hedefleri.json");
  const kayitDosyasi = () => yol.join(kok, "yerel_parcalar", "gonderim-kaydi.jsonl");
  const dosyalar = (): string[] => fs.readdirSync(hedef).sort();
  const tanimliAdlar = (): string[] =>
    fs.existsSync(hedeflerDosyasi())
      ? Object.keys(JSON.parse(fs.readFileSync(hedeflerDosyasi(), "utf-8")).tezgahlar).sort()
      : [];

  test.beforeAll(async () => {
    kok = fs.mkdtempSync(yol.join(tmpdir(), "tezgah-gonder-"));
    hedef = yol.join(kok, "hedef");
    let python = process.env.TEZGAH_PYTHON ?? "python";
    if (/[\\/]/.test(python)) python = yol.resolve(python);
    const secenek = { cwd: kok, env: { ...process.env, PYTHONPATH: DEPO }, stdio: "inherit" };
    // Doğrulanmış profil yalnız dosyadan gelebilir (ekrandan eklenen hep doğrulanmamıştır).
    const kod = [
      "from cam.model import MachineProfile",
      "from cam.post import save_machine",
      "save_machine(MachineProfile(name='TEST-FANUC', controller='fanuc', rpm_max=30000.0, feed_max=20000.0,",
      "    program_no_range=(1, 9999), tool_slots=20, verified=True), 'dogrulanmis.json')",
    ].join("\n");
    expect(spawnSync(python, ["-c", kod], secenek).status).toBe(0);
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

  async function tezgahEkle(page: Page, ad: string, kontrolor: string): Promise<void> {
    const r = await page.request.post("/api/ekran/freze/gonder/hedef", {
      data: { ad, kontrolor, klasor: hedef, rpm_max: 12000, feed_max: 10000, tool_slots: 20 },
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

  /** Program numarasını yazar ve o numaranın önizlemesini bekler (fanuc: O + 4 hane). */
  async function noYaz(page: Page, no: number): Promise<void> {
    await yaz(page, "gonder-no", String(no));
    await expect(page.getByTestId("gonder-metin")).toContainText(`O${String(no).padStart(4, "0")}`);
  }

  test("tezgâh yoksa form açılır; eklenen tezgâha gönderilir", async ({ page }) => {
    await pencereAc(page);
    await expect(page.getByTestId("tezgah-ad")).toBeVisible();
    await expect(page.getByTestId("gonder-onayla")).toBeHidden();

    await page.getByTestId("tezgah-ad").fill("dik-1");
    await page.getByTestId("tezgah-kontrolor").selectOption("fanuc");
    await page.getByTestId("tezgah-klasor").fill(hedef);
    await page.getByTestId("tezgah-rpm").fill("12000");
    await page.getByTestId("tezgah-feed").fill("10000");
    await page.getByTestId("tezgah-yuva").fill("20");
    await page.getByTestId("tezgah-kaydet").click();

    await expect(page.getByTestId("gonder-tezgah")).toBeVisible();
    await expect(page.getByTestId("gonder-tezgah")).toHaveValue("DIK-1");
    expect(tanimliAdlar()).toEqual(["DIK-1"]);

    await noYaz(page, 12);
    await expect(page.getByTestId("gonder-dogrulanmamis")).toBeVisible();
    await expect(page.getByTestId("gonder-dogrulanmamis")).toContainText("DOĞRULANMAMIŞ PROFİL");
    expect(dosyalar()).toEqual([]); // onaydan önce klasöre dokunulmaz
    await yaz(page, "gonder-operator", "operator1");
    await page.getByTestId("gonder-onay").check();
    await page.getByTestId("gonder-onayla").click();

    await expect(page.getByTestId("gonder-sonuc")).toBeVisible();
    await expect(page.getByTestId("gonder-sonuc")).toContainText("O0012");
    expect(dosyalar()).toEqual(["O0012"]);
    const kayit = JSON.parse(fs.readFileSync(kayitDosyasi(), "utf-8").trim());
    expect(kayit.operator).toBe("operator1");
    expect(kayit.program.program_no).toBe(12);
    expect(kayit.dogrulanmis).toBe(false);

    await page.getByTestId("gonder-tamam").click();
    await expect(page.getByTestId("gonder-kutu")).toBeHidden();
  });

  test("hatalı tezgâh formu hata gösterir, tanım yazılmaz", async ({ page }) => {
    await pencereAc(page);
    await page.getByTestId("tezgah-ad").fill("DIK-1");
    await page.getByTestId("tezgah-kontrolor").selectOption("fanuc");
    await page.getByTestId("tezgah-klasor").fill(yol.join(kok, "olmayan"));
    await page.getByTestId("tezgah-rpm").fill("12000");
    await page.getByTestId("tezgah-feed").fill("10000");
    await page.getByTestId("tezgah-kaydet").click();
    await expect(page.getByTestId("gonder-hata")).toBeVisible();
    await expect(page.getByTestId("gonder-hata")).not.toBeEmpty();
    await expect(page.getByTestId("tezgah-ad")).toHaveValue("DIK-1"); // yazılanlar kaybolmaz
    expect(tanimliAdlar()).toEqual([]);
  });

  test("onayla düğmesi operatör ve onay ister", async ({ page }) => {
    await tezgahEkle(page, "DIK-1", "fanuc");
    await pencereAc(page);
    await noYaz(page, 12);
    const onayla = page.getByTestId("gonder-onayla");
    const onay = page.getByTestId("gonder-onay");
    await yaz(page, "gonder-operator", "");
    await expect(onayla).toBeDisabled();
    await onay.check();
    await expect(onayla).toBeDisabled(); // operatör boş
    await yaz(page, "gonder-operator", "operator1");
    await expect(onayla).toBeEnabled();
    await onay.uncheck();
    await expect(onayla).toBeDisabled(); // onay yok
    expect(dosyalar()).toEqual([]);
  });

  test("tezgâh, numara ya da ad değişince onay düşer", async ({ page }) => {
    await tezgahEkle(page, "DIK-1", "fanuc");
    await tezgahEkle(page, "SIN-1", "sinumerik");
    await pencereAc(page);
    await page.getByTestId("gonder-tezgah").selectOption("DIK-1");
    await noYaz(page, 12);
    await yaz(page, "gonder-operator", "operator1");
    const onay = page.getByTestId("gonder-onay");
    const onayla = page.getByTestId("gonder-onayla");

    await onay.check();
    await expect(onayla).toBeEnabled();
    await noYaz(page, 13);
    await expect(onay).not.toBeChecked();
    await expect(onayla).toBeDisabled();

    await onay.check();
    await page.getByTestId("gonder-tezgah").selectOption("SIN-1");
    await expect(onay).not.toBeChecked();
    await expect(onayla).toBeDisabled();

    await yaz(page, "gonder-ad", "CEP_1");
    await onay.check();
    await expect(onayla).toBeEnabled();
    await yaz(page, "gonder-ad", "CEP_2");
    await expect(onay).not.toBeChecked();
    await expect(onayla).toBeDisabled();

    await onay.check();
    await onayla.click();
    await expect(page.getByTestId("gonder-sonuc")).toBeVisible();
    expect(dosyalar()).toEqual(["CEP_2.MPF"]);
  });

  test("dosya adı alanı fanuc ve haas'ta gizli, diğerlerinde görünür", async ({ page }) => {
    for (const k of ["fanuc", "haas", "grbl", "sinumerik", "heidenhain"]) await tezgahEkle(page, k.toUpperCase(), k);
    await pencereAc(page);
    for (const [ad, gorunur] of [
      ["GRBL", true],
      ["FANUC", false],
      ["SINUMERIK", true],
      ["HAAS", false],
      ["HEIDENHAIN", true],
    ] as const) {
      await page.getByTestId("gonder-tezgah").selectOption(ad);
      await expect(page.getByTestId("gonder-ad")).toBeVisible({ visible: gorunur });
    }
  });

  test("doğrulanmış profilde uyarı görünmez", async ({ page }) => {
    fs.mkdirSync(yol.join(kok, "yerel_parcalar"));
    const tezgahlar = { "DIK-2": { klasor: hedef, profil: yol.join(kok, "dogrulanmis.json") } };
    fs.writeFileSync(hedeflerDosyasi(), JSON.stringify({ tezgahlar }));
    await pencereAc(page);
    await noYaz(page, 12);
    await expect(page.getByTestId("gonder-dogrulanmamis")).toBeHidden();
    await expect(page.getByText("DOĞRULANMAMIŞ PROFİL")).toBeHidden();
  });

  test("hedefte farklı dosya varsa üzerine yazma işareti ve gerekçe istenir", async ({ page }) => {
    await tezgahEkle(page, "DIK-1", "fanuc");
    fs.writeFileSync(yol.join(hedef, "O0012"), BASKA_PROGRAM);
    await pencereAc(page);
    await noYaz(page, 12);
    await yaz(page, "gonder-operator", "operator1");
    const onayla = page.getByTestId("gonder-onayla");
    await expect(page.getByTestId("gonder-ezme")).toBeVisible();
    await page.getByTestId("gonder-onay").check();
    await expect(onayla).toBeDisabled();
    await page.getByTestId("gonder-ezme").check();
    await expect(onayla).toBeDisabled(); // gerekçe boş
    await yaz(page, "gonder-gerekce", "rev B");
    await expect(onayla).toBeEnabled();
    await page.getByTestId("gonder-ezme").uncheck();
    await expect(onayla).toBeDisabled(); // gerekçe tek başına yetmez
    expect(fs.readFileSync(yol.join(hedef, "O0012"), "utf-8")).toBe(BASKA_PROGRAM);

    await page.getByTestId("gonder-ezme").check();
    await onayla.click();
    await expect(page.getByTestId("gonder-sonuc")).toBeVisible();
    expect(fs.readFileSync(yol.join(hedef, "O0012"), "utf-8")).not.toBe(BASKA_PROGRAM);
    const yedek = yol.join(hedef, ".3dcore-yedek");
    const [eski] = fs.readdirSync(yedek);
    expect(fs.readFileSync(yol.join(yedek, eski), "utf-8")).toBe(BASKA_PROGRAM);
    const kayit = JSON.parse(fs.readFileSync(kayitDosyasi(), "utf-8").trim());
    expect([kayit.sonuc, kayit.gerekce]).toEqual(["ezildi", "rev B"]);
  });

  test("önizlenen programın özeti gönderilir; sunucu reddederse hata görünür", async ({ page }) => {
    await tezgahEkle(page, "DIK-1", "fanuc");
    await pencereAc(page);
    await noYaz(page, 12);
    const onizleme = await page.request.get("/api/ekran/freze/flans-plakasi/gonder/onizle", {
      params: { tezgah: "DIK-1", program_no: 12 },
    });
    const { ozet } = await onizleme.json();
    let govde: Record<string, unknown> = {};
    await page.route("**/api/ekran/freze/*/gonder", (r) => {
      govde = r.request().postDataJSON();
      return r.fulfill({ status: 422, json: { detail: "Program önizlemeden sonra değişti" } });
    });
    await yaz(page, "gonder-operator", "operator1");
    await page.getByTestId("gonder-onay").check();
    await page.getByTestId("gonder-onayla").click();
    await expect(page.getByTestId("gonder-hata")).toContainText("Program önizlemeden sonra değişti");
    await expect(page.getByTestId("gonder-sonuc")).toBeHidden();
    expect(govde).toMatchObject({ tezgah: "DIK-1", operator: "operator1", program_no: 12, ozet });
  });

  test("ön koşul hatası gösterilir ve gönderilemez", async ({ page }) => {
    await tezgahEkle(page, "DIK-1", "fanuc");
    await pencereAc(page);
    await noYaz(page, 12);
    await yaz(page, "gonder-operator", "operator1");
    await yaz(page, "gonder-no", "99999"); // Ö3: Fanuc aralığının dışında
    await expect(page.getByTestId("gonder-hata")).toContainText("99999");
    await expect(page.getByTestId("gonder-onayla")).toBeDisabled();
    expect(dosyalar()).toEqual([]);
  });

  test("tezgâh ikinci tıklamada silinir; gönderilmiş dosya kalır", async ({ page }) => {
    await tezgahEkle(page, "DIK-1", "fanuc");
    await tezgahEkle(page, "DIK-2", "fanuc");
    fs.writeFileSync(yol.join(hedef, "O0012"), BASKA_PROGRAM);
    await pencereAc(page);
    await page.getByTestId("gonder-tezgah").selectOption("DIK-1");
    await page.getByTestId("tezgah-sil").click();
    await expect(page.getByTestId("tezgah-sil")).toBeVisible();
    expect(tanimliAdlar()).toEqual(["DIK-1", "DIK-2"]);
    await page.getByTestId("tezgah-sil").click();
    await expect.poll(tanimliAdlar).toEqual(["DIK-2"]);
    await expect(page.getByTestId("gonder-tezgah")).toHaveValue("DIK-2");
    expect(fs.readFileSync(yol.join(hedef, "O0012"), "utf-8")).toBe(BASKA_PROGRAM);
  });

  test("tezgâh ekle / vazgeç tanımı değiştirmez; kapat pencereyi kapatır", async ({ page }) => {
    await tezgahEkle(page, "DIK-1", "fanuc");
    await pencereAc(page);
    await page.getByTestId("tezgah-ekle").click();
    await page.getByTestId("tezgah-ad").fill("DIK-9");
    await page.getByTestId("tezgah-vazgec").click();
    await expect(page.getByTestId("tezgah-ad")).toBeHidden();
    await expect(page.getByTestId("gonder-tezgah")).toHaveValue("DIK-1");
    expect(tanimliAdlar()).toEqual(["DIK-1"]);
    await page.getByTestId("gonder-kapat").click();
    await expect(page.getByTestId("gonder-kutu")).toBeHidden();
  });

  test("geçmiş önceki gönderimi gösterir", async ({ page }) => {
    await tezgahEkle(page, "DIK-1", "fanuc");
    const r = await page.request.post("/api/ekran/freze/flans-plakasi/gonder", {
      data: { tezgah: "DIK-1", operator: "operator7", program_no: 12 },
    });
    expect(r.status(), await r.text()).toBe(200);
    await pencereAc(page);
    await expect(page.getByTestId("gonder-gecmis")).toContainText("operator7");
  });
});
