// SPEC 61 K11 — imal edilebilirlik (DFM) panelinin saf yardımcıları (src/ekranlar/model_dfm.ts).
// Testler SPEC 61'den, dışa aktarılan imzalardan / belge yorumlarından ve /ag ikilisinin sunucudaki tanımından
// (tezgah/model_kopru.py ag_ikili) yazıldı; ozetMetni, agCoz ve yuzUcgenleri gövdeleri okunmadı.

import { describe, expect, it } from "vitest";
import { agCoz, type Bulgu, type ModelAgi, ozetMetni, yuzUcgenleri } from "../src/ekranlar/model_dfm";

function bulgu(derece: Bulgu["derece"]): Bulgu {
  return {
    tur: "ic_kose",
    derece,
    yuzler: [0],
    nokta: null,
    olculen: 2,
    sinir: 3,
    mesaj: "iç köşe R2",
    oneri: "R ≥ 3",
    kural: "ic_kose",
  };
}

describe("ozetMetni", () => {
  it("bulgu yoksa sorun bulunmadı", () => {
    expect(ozetMetni([])).toBe("Sorun bulunmadı");
  });

  it("üç derece de sayılır: hata, uyarı, bilgi sırasıyla", () => {
    const b = (["hata", "uyari", "uyari", "bilgi", "bilgi", "bilgi"] as const).map(bulgu);
    expect(ozetMetni(b)).toBe("1 hata · 2 uyarı · 3 bilgi");
  });

  it("sıra girdinin sırasına bağlı değil", () => {
    expect(ozetMetni((["bilgi", "uyari", "hata"] as const).map(bulgu))).toBe("1 hata · 1 uyarı · 1 bilgi");
  });

  it("sıfır olan derece yazılmaz", () => {
    expect(ozetMetni([bulgu("hata"), bulgu("bilgi")])).toBe("1 hata · 1 bilgi");
    expect(ozetMetni([bulgu("uyari")])).toBe("1 uyarı");
    expect(ozetMetni([bulgu("bilgi"), bulgu("bilgi")])).toBe("2 bilgi");
  });
});

/** ag_ikili: <III (sürüm = 1, n köşe, m üçgen) + 4 bayt boş; sonra her biri 8 bayta tamamlanan üç blok. */
function ikili(kose: number[], ucgen: number[], yuz: number[]): ArrayBuffer {
  const tamamla = (bayt: number) => Math.ceil(bayt / 8) * 8;
  const n = kose.length / 3;
  const m = yuz.length;
  const o1 = 16;
  const o2 = o1 + tamamla(12 * n);
  const o3 = o2 + tamamla(12 * m);
  const veri = new ArrayBuffer(o3 + tamamla(4 * m));
  const d = new DataView(veri);
  [1, n, m].forEach((v, i) => d.setUint32(4 * i, v, true));
  kose.forEach((v, i) => d.setFloat32(o1 + 4 * i, v, true));
  ucgen.forEach((v, i) => d.setInt32(o2 + 4 * i, v, true));
  yuz.forEach((v, i) => d.setInt32(o3 + 4 * i, v, true));
  return veri;
}

describe("agCoz", () => {
  // Değerler float32'de tam gösterilir (ikinin kuvvetlerinin toplamı), eşitlik yuvarlamasızdır.
  it("n ve m tekken blok sonu dolgusu atlanır", () => {
    // n = 3: 36 bayt → 40; m = 1: 12 bayt → 16; yüz bloğu 4 → 8
    const ag = agCoz(ikili([0, 0, 0, 10.5, 0, 0, 0, -7.25, 2], [0, 1, 2], [5]));
    expect(ag.kose).toBeInstanceOf(Float32Array);
    expect(Array.from(ag.kose)).toEqual([0, 0, 0, 10.5, 0, 0, 0, -7.25, 2]);
    expect(Array.from(ag.ucgen)).toEqual([0, 1, 2]);
    expect(Array.from(ag.yuz)).toEqual([5]);
  });

  it("n ve m çiftken dolgu yok", () => {
    const kose = [0, 0, 0, 1, 0, 0, 1, 1, 0, 0, 1, 0];
    const ag = agCoz(ikili(kose, [0, 1, 2, 0, 2, 3], [0, 3]));
    expect(Array.from(ag.kose)).toEqual(kose);
    expect(Array.from(ag.ucgen)).toEqual([0, 1, 2, 0, 2, 3]);
    expect(Array.from(ag.yuz)).toEqual([0, 3]);
  });

  it("n tek, m çift ve n çift, m tek", () => {
    const uc = [0, 0, 0, 1, 0, 0, 0, 1, 0];
    const a = agCoz(ikili(uc, [0, 1, 2, 2, 1, 0], [7, 8]));
    expect(Array.from(a.ucgen)).toEqual([0, 1, 2, 2, 1, 0]);
    expect(Array.from(a.yuz)).toEqual([7, 8]);
    const b = agCoz(ikili([...uc, 4, 4, 4], [1, 2, 3], [9]));
    expect(b.kose.length).toBe(12);
    expect(Array.from(b.ucgen)).toEqual([1, 2, 3]);
    expect(Array.from(b.yuz)).toEqual([9]);
  });

  it("eksik veri sessizce çözülmez", () => {
    const veri = ikili([0, 0, 0, 1, 0, 0, 0, 1, 0], [0, 1, 2], [0]);
    expect(() => agCoz(veri.slice(0, 40))).toThrow();
  });
});

describe("yuzUcgenleri", () => {
  // Yüz 0: üçgen 0 ve 2; yüz 1: üçgen 1; yüz 2: üçgen 3
  const ag: ModelAgi = {
    kose: new Float32Array(36),
    ucgen: Int32Array.from([0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11]),
    yuz: Int32Array.from([0, 1, 0, 2]),
  };
  /** Köşe indislerini üçlü üçlü ayırır, üçgen sırasından bağımsız karşılaştırma için sıralar. */
  const ucluler = (u: Uint32Array): string[] => {
    expect(u.length % 3).toBe(0);
    return Array.from({ length: u.length / 3 }, (_, i) => Array.from(u.slice(3 * i, 3 * i + 3)).join()).sort();
  };

  it("bir yüzün ayrık duran bütün üçgenleri, köşe yönü korunarak", () => {
    const u = yuzUcgenleri(ag, [0]);
    expect(u).toBeInstanceOf(Uint32Array);
    expect(ucluler(u)).toEqual(["0,1,2", "6,7,8"]);
  });

  it("birden çok yüz birleşir", () => {
    expect(ucluler(yuzUcgenleri(ag, [2, 1]))).toEqual(["3,4,5", "9,10,11"]);
  });

  it("yüz listesi boşsa ya da yüz ağda yoksa üçgen yok", () => {
    expect(yuzUcgenleri(ag, []).length).toBe(0);
    expect(yuzUcgenleri(ag, [42]).length).toBe(0);
  });
});
