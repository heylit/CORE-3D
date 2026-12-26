// SPEC 62 §4, Karar 5 ve K9'un sürükleme kısmı — ölçü sürüklemenin saf parçaları (src/surukle.ts).
// Yalnız onaylı SPEC 62 metnine ve iskeletin arayüz açıklamalarına dayanır; uygulama gövdeleri okunmadı.
// Beklenen eksen konumları analitik geometridendir: iki doğrunun en yakın noktaları.

import { describe, expect, it } from "vitest";
import { adimla, eksenKonumu, geciktir, GECIKME_MS, SiraSayaci, surukleAdimi, type Zamanlayici } from "../src/surukle";

// ------------------------------------------------------------------ geciktir

/** Elle ilerletilen saat: `ilerle(ms)` süresi dolan zamanlayıcıları sırayla çalıştırır. */
class SahteSaat implements Zamanlayici {
  t = 0;
  private sayac = 0;
  bekleyen = new Map<number, { an: number; f: () => void }>();
  kur(f: () => void, ms: number): number {
    this.bekleyen.set(++this.sayac, { an: this.t + ms, f });
    return this.sayac;
  }
  sil(k: number): void {
    this.bekleyen.delete(k);
  }
  ilerle(ms: number): void {
    const son = this.t + ms;
    for (;;) {
      const [ilk] = [...this.bekleyen].filter(([, z]) => z.an <= son).sort((a, b) => a[1].an - b[1].an);
      if (!ilk) break;
      this.bekleyen.delete(ilk[0]);
      this.t = ilk[1].an;
      ilk[1].f();
    }
    this.t = son;
  }
}

function kur(ms?: number) {
  const saat = new SahteSaat();
  const cagrilar: number[] = [];
  const g = geciktir<number>((x) => void cagrilar.push(x), ms, saat);
  return { saat, cagrilar, g };
}

describe("geciktir", () => {
  it("varsayılan gecikme 150 ms (SPEC 62 §4)", () => {
    expect(GECIKME_MS).toBe(150);
    const { saat, cagrilar, g } = kur();
    g.cagir(1);
    saat.ilerle(149);
    expect(cagrilar).toEqual([]);
    saat.ilerle(1);
    expect(cagrilar).toEqual([1]);
  });

  it("yalnız son argümanla, son çağrıdan ms sonra bir kez", () => {
    const { saat, cagrilar, g } = kur(100);
    for (const x of [1, 2, 3]) {
      g.cagir(x);
      saat.ilerle(60); // her çağrı bekleyeni iptal eder
    }
    expect(cagrilar).toEqual([]);
    saat.ilerle(39);
    expect(cagrilar).toEqual([]);
    saat.ilerle(1);
    expect(cagrilar).toEqual([3]);
    saat.ilerle(1000);
    expect(cagrilar).toEqual([3]);
  });

  it("çalıştıktan sonra yeniden kullanılır", () => {
    const { saat, cagrilar, g } = kur(100);
    g.cagir(1);
    saat.ilerle(100);
    g.cagir(2);
    saat.ilerle(100);
    expect(cagrilar).toEqual([1, 2]);
  });

  it("bekliyor bayrağı", () => {
    const { saat, g } = kur(100);
    expect(g.bekliyor).toBe(false);
    g.cagir(1);
    expect(g.bekliyor).toBe(true);
    saat.ilerle(100);
    expect(g.bekliyor).toBe(false);
  });

  it("hemen(): bekleyeni beklemeden bir kez çalıştırır", () => {
    const { saat, cagrilar, g } = kur(100);
    g.cagir(1);
    g.cagir(2);
    g.hemen();
    expect(cagrilar).toEqual([2]);
    expect(g.bekliyor).toBe(false);
    saat.ilerle(1000);
    expect(cagrilar).toEqual([2]);
  });

  it("hemen(): bekleyen yoksa bir şey yapmaz", () => {
    const { saat, cagrilar, g } = kur(100);
    g.hemen();
    expect(cagrilar).toEqual([]);
    g.cagir(1);
    saat.ilerle(100);
    g.hemen();
    expect(cagrilar).toEqual([1]);
  });

  it("iptal(): bekleyen çalışmaz; sonraki çağrı çalışır", () => {
    const { saat, cagrilar, g } = kur(100);
    g.cagir(1);
    g.iptal();
    expect(g.bekliyor).toBe(false);
    g.hemen();
    saat.ilerle(1000);
    expect(cagrilar).toEqual([]);
    g.cagir(2);
    saat.ilerle(100);
    expect(cagrilar).toEqual([2]);
  });

  it("undefined ve 0 da geçerli argümandır", () => {
    const saat = new SahteSaat();
    const cagrilar: unknown[] = [];
    const g = geciktir<unknown>((x) => void cagrilar.push(x), 100, saat);
    g.cagir(undefined);
    expect(g.bekliyor).toBe(true);
    g.hemen();
    g.cagir(0);
    g.hemen();
    expect(cagrilar).toEqual([undefined, 0]);
  });

  it("f içinden yeniden çağrı kaybolmaz", () => {
    const saat = new SahteSaat();
    const cagrilar: number[] = [];
    const g = geciktir<number>(
      (x) => {
        cagrilar.push(x);
        if (x < 3) g.cagir(x + 1);
      },
      100,
      saat,
    );
    g.cagir(1);
    saat.ilerle(300);
    expect(cagrilar).toEqual([1, 2, 3]);
    expect(g.bekliyor).toBe(false);
  });
});

// ------------------------------------------------------------------ SiraSayaci (K9)

describe("SiraSayaci", () => {
  it("numaralar kesin artar", () => {
    const s = new SiraSayaci();
    const n = [s.yeni(), s.yeni(), s.yeni()];
    expect(n[1]).toBeGreaterThan(n[0]);
    expect(n[2]).toBeGreaterThan(n[1]);
  });

  it("yalnız en son verilen geçerli: sıra dışı gelen eski yanıt atılır", () => {
    const s = new SiraSayaci();
    const a = s.yeni();
    expect(s.gecerli(a)).toBe(true);
    const b = s.yeni();
    // yanıtlar b, a sırasıyla geldi
    expect(s.gecerli(b)).toBe(true);
    expect(s.gecerli(a)).toBe(false);
    expect(s.gecerli(b)).toBe(true); // sorgu durumu değiştirmez
    expect(s.gecerli(b + 1)).toBe(false);
  });

  it("sayaçlar birbirinden bağımsız", () => {
    const s = new SiraSayaci();
    const a = s.yeni();
    new SiraSayaci().yeni();
    expect(s.gecerli(a)).toBe(true);
  });
});

// ------------------------------------------------------------------ adım (Karar 5)

describe("surukleAdimi", () => {
  it.each([
    [false, false, 0.5],
    [true, false, 0.1],
    [false, true, 1],
    [true, true, 0.1],
  ])("shift %s, ctrl %s → %s mm", (shift, ctrl, adim) => {
    expect(surukleAdimi({ shift, ctrl })).toBe(adim);
  });
});

describe("adimla", () => {
  it.each([
    [8.2, 0.5, 8],
    [8.3, 0.5, 8.5],
    [8.74, 0.5, 8.5],
    [8.26, 0.1, 8.3],
    [8.4, 1, 8],
    [8.6, 1, 9],
    [8, 0.5, 8],
  ])("%s, adım %s → %s", (d, adim, beklenen) => {
    expect(adimla(d, adim)).toBe(beklenen);
  });

  it("kayan nokta kuyruğu yok: 0.1'in her katı en kısa ondalık yazımıyla aynı", () => {
    expect(adimla(0.3, 0.1)).toBe(0.3); // 3 * 0.1 = 0.30000000000000004
    for (let i = 1; i <= 5000; i++) expect(adimla(i * 0.1, 0.1)).toBe(Number((i / 10).toFixed(1)));
  });

  it("en az bir adım: sıfıra ve eksiye inmez", () => {
    for (const adim of [0.1, 0.5, 1]) {
      for (const d of [adim * 0.2, 0, -0.3, -40]) expect(adimla(d, adim)).toBe(adim);
    }
  });
});

// ------------------------------------------------------------------ eksenKonumu

type V3 = [number, number, number];
const topla = (a: V3, b: V3, k: number): V3 => [a[0] + k * b[0], a[1] + k * b[1], a[2] + k * b[2]];
const X: V3 = [1, 0, 0];
const Z: V3 = [0, 0, 1];

describe("eksenKonumu", () => {
  it("ekseni kesen ışın: kesişim noktası", () => {
    // Işın (10, 0, 5)'ten −x yönünde; z eksenini s = 5'te keser. |d| ≠ 1 sonucu değiştirmez.
    expect(eksenKonumu([10, 0, 5], [-1, 0, 0], [0, 0, 0], Z)).toBeCloseTo(5, 12);
    expect(eksenKonumu([10, 0, 5], [-7, 0, 0], [0, 0, 0], Z)).toBeCloseTo(5, 12);
    expect(eksenKonumu([10, 0, 5], [-1e-3, 0, 0], [0, 0, 0], Z)).toBeCloseTo(5, 12);
  });

  it("s tabandan ölçülür ve yön işaretini taşır", () => {
    expect(eksenKonumu([10, 0, 5], [-1, 0, 0], [0, 0, 2], Z)).toBeCloseTo(3, 12);
    expect(eksenKonumu([10, 0, 5], [-1, 0, 0], [0, 0, 12], [0, 0, -1])).toBeCloseTo(7, 12);
    expect(eksenKonumu([10, 0, 5], [-1, 0, 0], [0, 0, 12], Z)).toBeCloseTo(-7, 12);
  });

  it("aykırı doğrular: ortak dikmenin ayağı", () => {
    // Eksen x; ışın x = 4 düzleminde, z = 3 yüksekliğinde +y yönünde → en yakın s = 4.
    expect(eksenKonumu([4, -50, 3], [0, 1, 0], [0, 0, 0], X)).toBeCloseTo(4, 12);
  });

  it("genel durum: kurulan ortak dikmeden geri bulunur", () => {
    // yon ⟂ n ve d ⟂ n seçilirse, eksende s noktası + h·n ışının üstündedir → cevap s.
    const taban: V3 = [3, -2, 7];
    const yon: V3 = [2 / 3, 2 / 3, 1 / 3];
    const n: V3 = [1, -1, 0]; // yon · n = 0
    for (const s of [-12.5, 0, 0.1, 30]) {
      for (const d of [[1, 1, -5], [-2, -2, 0.5]] as V3[]) {
        const o = topla(topla(topla(taban, yon, s), n, 4), d, -20); // d · n = 0
        expect(eksenKonumu(o, d, taban, yon)).toBeCloseTo(s, 9);
      }
    }
  });

  it("paralel ışın (sin açı < 1e-3) null; biraz üstünde sayı", () => {
    expect(eksenKonumu([5, 0, 100], [0, 0, -1], [0, 0, 0], Z)).toBeNull();
    expect(eksenKonumu([5, 0, 100], [0, 0, 40], [0, 0, 0], Z)).toBeNull();
    expect(eksenKonumu([5, 0, 100], [0.5e-3, 0, -1], [0, 0, 0], Z)).toBeNull();
    // Açı sınırı d'nin boyundan bağımsızdır.
    expect(eksenKonumu([5, 0, 100], [0.5, 0, -1000], [0, 0, 0], Z)).toBeNull();
    // sin ≈ 2e-3: ışın x = 5'ten 2500 mm sonra ekseni z = 100 − 2500'de keser.
    expect(eksenKonumu([5, 0, 100], [-2e-3, 0, -1], [0, 0, 0], Z)).toBeCloseTo(-2400, 5);
  });
});
