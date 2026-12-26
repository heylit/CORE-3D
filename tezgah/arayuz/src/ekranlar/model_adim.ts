// SPEC 26 — Model müfettişindeki adım ve ölçü alanları (yalnız görünüm; değişiklik model.ts'e geri verilir).

import type { Adim, AdimRaporu, EskizJ, ModelJ } from "./model";

export const TUR_ADI: Record<string, string> = { eskiz: "Eskiz", ekstruzyon: "Ekstrüzyon", delik: "Delik" };

/** Kısıt türlerinin görünen adları. */
export const OLCU_ADI: Record<string, string> = {
  length: "Boy",
  radius: "Yarıçap",
  diameter: "Çap",
  distance: "Uzaklık",
  hdistance: "Yatay uzaklık",
  vdistance: "Dikey uzaklık",
  angle: "Açı",
  horizontal: "Yatay",
  vertical: "Dikey",
  coincident: "Çakışık",
  parallel: "Paralel",
  perpendicular: "Dik",
  equal: "Eşit",
  tangent: "Teğet",
  symmetric: "Simetrik",
  midpoint: "Orta nokta",
  point_on_line: "Çizgi üstünde",
  point_on_circle: "Çember üstünde",
};
const DEGERLI = new Set(["length", "radius", "diameter", "distance", "hdistance", "vdistance", "angle"]);

type YaziKutusu = (deger: string, uygula: (v: string) => void) => HTMLInputElement;

export function el<T extends keyof HTMLElementTagNameMap>(etiket: T, sinif?: string, metin?: string): HTMLElementTagNameMap[T] {
  const e = document.createElement(etiket);
  if (sinif) e.className = sinif;
  if (metin !== undefined) e.textContent = metin;
  return e;
}

function alan(etiket: string, oge: HTMLElement): HTMLLabelElement {
  const l = el("label", "m-alan");
  l.append(el("span", undefined, etiket), oge);
  return l;
}

/** Sayı taşıyan kısıtların sıraları. */
export function olcuTurleri(sk: EskizJ): number[] {
  return sk.constraints.flatMap((c, i) => (DEGERLI.has(c.type) ? [i] : []));
}

export function olcuListesi(
  sk: EskizJ,
  olculer: Record<string, unknown>,
  yaziKutusu: YaziKutusu,
  yaz: (i: number, deger: string) => void,
): HTMLElement {
  const kap = el("div", "m-olculer");
  for (const i of olcuTurleri(sk)) {
    const c = sk.constraints[i];
    kap.append(alan(`${OLCU_ADI[c.type]} ${c.refs.join(", ")}`, yaziKutusu(String(olculer[String(i)] ?? c.value ?? ""), (v) => yaz(i, v))));
  }
  return kap;
}

interface AdimIslemleri {
  yaziKutusu: YaziKutusu;
  degistir: (a: Adim) => void;
  eskizAc: () => void;
  sil: () => void;
  silDugmesi: (metin: string, soru: string, f: () => void) => HTMLButtonElement;
}

/** Geçmişte seçili adımın alanları: değer değişince adım yeni haliyle geri verilir. */
export function adimPaneli(m: ModelJ, i: number, r: AdimRaporu | null, is: AdimIslemleri): HTMLElement {
  const a = m.adimlar[i];
  const kap = el("section", "m-adim");
  kap.append(el("h3", undefined, `${a.islem === "kes" ? "Kesim" : (TUR_ADI[a.tur] ?? a.tur)}: ${a.kimlik}`));
  if (r?.hata) {
    const h = el("p", "m-mesaj", r.hata);
    h.setAttribute("role", "alert");
    kap.append(h);
  }
  const yaz = (anahtar: string, etiket: string) =>
    alan(etiket, is.yaziKutusu(String(a[anahtar] ?? ""), (v) => is.degistir({ ...a, [anahtar]: v })));
  const sec = (anahtar: string, etiket: string, secenekler: [string, string][]) => {
    const s = el("select");
    for (const [v, metin] of secenekler) {
      const o = el("option", undefined, metin);
      o.value = v;
      o.selected = a[anahtar] === v;
      s.append(o);
    }
    s.addEventListener("change", () => is.degistir({ ...a, [anahtar]: s.value }));
    return alan(etiket, s);
  };

  if (a.tur === "ekstruzyon") {
    const kes = a.islem === "kes";
    const boydan = kes && a.bitis === "boydan_boya";
    if (kes) kap.append(sec("bitis", "Bitiş", [["mesafe", "Mesafe kadar"], ["boydan_boya", "Boydan boya"]]));
    if (!boydan) kap.append(yaz("mesafe", kes ? "Derinlik" : "Mesafe"));
    const yonler: [string, string][] = [["ileri", "İleri"], ["geri", "Geri"]];
    if (!kes) yonler.push(["simetrik", "İki yana eşit"]);
    kap.append(sec("yon", "Yön", yonler));
  } else if (a.tur === "delik") {
    kap.append(yaz("d", "Çap"));
    const boydan = a.derinlik === null || a.derinlik === undefined;
    const s = el("select");
    for (const [v, metin] of [["evet", "Boydan boya"], ["hayir", "Kör"]]) {
      const o = el("option", undefined, metin);
      o.value = v;
      o.selected = (v === "evet") === boydan;
      s.append(o);
    }
    const derinlik = yaz("derinlik", "Derinlik");
    derinlik.hidden = boydan;
    s.addEventListener("change", () => {
      if (s.value === "evet") {
        if (!boydan) is.degistir({ ...a, derinlik: null });
        derinlik.hidden = true;
      } else {
        derinlik.hidden = false;
        derinlik.querySelector("input")!.focus();
      }
    });
    kap.append(alan("Bitiş", s), derinlik);
    kap.append(el("p", "m-soluk", `${(a.noktalar as string[]).length} delik`));
  } else if (a.tur === "eskiz") {
    const sk = a.eskiz as EskizJ;
    const olculer = (a.olculer as Record<string, unknown>) ?? {};
    if (olcuTurleri(sk).length)
      kap.append(
        olcuListesi(sk, olculer, is.yaziKutusu, (j, v) => is.degistir({ ...a, olculer: { ...olculer, [String(j)]: v } })),
      );
    const b = el("button", "m-dugme", "Eskizi düzenle");
    b.type = "button";
    b.addEventListener("click", is.eskizAc);
    kap.append(b);
  }
  if (typeof r?.dV === "number") {
    const isaret = r.dV < 0 ? "−" : "+";
    kap.append(el("p", "m-soluk", `Hacim farkı ${isaret}${Math.abs(r.dV).toLocaleString("tr-TR", { maximumFractionDigits: 1 })} mm³`));
  }
  const bagli = a.tur === "eskiz" ? m.adimlar.filter((x) => x.eskiz === a.kimlik).length : 0;
  kap.append(is.silDugmesi("Adımı sil", bagli ? `Bağlı ${bagli} adımla silinsin mi?` : "Silinsin mi?", is.sil));
  return kap;
}
