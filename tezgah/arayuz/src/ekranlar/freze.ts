// SPEC 24 — freze ekranı (A3: main.ts'deki freze'ye özgü kod). İş yığını, müfettiş, G-code / kanıt
// sekmeleri, HUD, oynatma ve komutlar. Sahneye yalnız "freze" katmanına çizer.

import "./freze.css";
import { SunucuHatasi, isAl, noktalarAl, parametreGonder, simAl } from "../api";
import { hareketSatir, satirUcNoktasi } from "../gcode";
import { GcodePaneli, type IsSatiri, PARAMETRE, isAdi, islemRengi, kanitlarCiz, mufettisCiz, sayi, solCiz } from "../paneller";
import type { Katman } from "../sahne";
import { sureYaz } from "../serit";
import type { Is, Nokta3, Noktalar, SimVeri } from "../tipler";
import { hareketKonum } from "../yol";
import { idxAt } from "../zaman";
import { gonderPenceresi } from "./gonder";
import type { EkranModulu, Kabuk, Komut } from "./tip";

const AD = "freze";
const $ = <T extends HTMLElement = HTMLElement>(s: string) => document.querySelector<T>(s)!;
const HIZLAR = [1, 5, 20, 60];

interface Durum {
  ad: string;
  isler: IsSatiri[];
  is?: Is;
  nk?: Noktalar;
  sim: SimVeri | null;
  hareketSatiri: Int32Array;
  renkler: string[];
  t: number;
  oynuyor: boolean;
  hiz: number;
  secili: number;
  sekme: "gcode" | "kanit";
  katman: Katman;
  uzerindeSatir: number;
  fark: number | null;
  hata: string | null;
  dro: Nokta3;
  hazir: boolean;
  mesgul: boolean;
  /** Sunucunun kabul ettiği, sahnesi henüz yüklenmekte olan iş (kanca bunu raporlar). */
  gelenIs: Is | null;
  /** Hesap sürerken gelen parametre değişiklikleri (işlem:anahtar → son değer); sırayla uygulanır. */
  bekleyen: Map<string, { islem: number; anahtar: string; deger: number }>;
  simHatasi: string | null;
}

const D: Durum = {
  ad: "",
  isler: [],
  sim: null,
  hareketSatiri: new Int32Array(0),
  renkler: [],
  t: 0,
  oynuyor: false,
  hiz: 20,
  secili: 0,
  sekme: "gcode",
  katman: "islem",
  uzerindeSatir: -1,
  fark: null,
  hata: null,
  dro: [0, 0, 0],
  hazir: false,
  mesgul: false,
  gelenIs: null,
  bekleyen: new Map(),
  simHatasi: null,
};

let K: Kabuk | null = null;
let gcode: GcodePaneli | null = null;
let onceki: number | null = null;
const temizlik: (() => void)[] = [];

function kabuk(): Kabuk {
  if (!K) throw new Error("freze ekranı açık değil");
  return K;
}

// --------------------------------------------------------------------- yükleme

let yukleme = 0; // yarışan yüklemelerde yalnız sonuncusu ekrana gelir

async function isleriCek(): Promise<void> {
  D.isler = (await kabuk().api.getJson<{ isler: IsSatiri[] }>("isler")).isler;
  if (!D.isler.length) throw new Error("Sunucuda iş yok");
}

function hataMetni(e: unknown): string {
  return e instanceof Error ? e.message : String(e);
}

async function yukle(ad: string, kameraKoru = false, hazirIs?: Is): Promise<void> {
  const no = ++yukleme;
  D.mesgul = true;
  let simHatasi: string | null = null;
  let is: Is, nk: Noktalar, sim: SimVeri | null;
  try {
    [is, nk, sim] = await Promise.all([
      hazirIs ?? isAl(ad),
      noktalarAl(ad),
      simAl(ad).catch((e) => {
        simHatasi = hataMetni(e);
        return null;
      }),
    ]);
  } catch (e) {
    if (no === yukleme) D.mesgul = false;
    throw e;
  }
  if (!K || no !== yukleme) return; // yükleme sürerken ekran kapandı ya da başka iş istendi
  D.simHatasi = simHatasi;
  if (ad !== D.ad) {
    D.t = 0;
    D.secili = 0;
    D.fark = null;
    D.hata = null;
    D.bekleyen.clear();
  }
  D.ad = ad;
  D.is = is;
  D.nk = nk;
  D.sim = sim;
  D.renkler = is.islemler.map(islemRengi);
  D.hareketSatiri = hareketSatir(is.satir_hareket, is.hareketler.length);
  D.t = Math.min(D.t, is.sure.toplam);
  D.secili = Math.max(0, Math.min(D.secili, is.islemler.length - 1));
  K.sahne.isKur(is, nk, sim, D.renkler, kameraKoru);
  const hatalar = is.kontroller.filter((k) => k.durum === "hata").map((k) => kontrolNoktasi(k.aciklama));
  K.serit.kur(is, nk, D.renkler, hatalar.filter((k): k is number => k !== null));
  if (D.sekme === "gcode") gcode!.kur(is);
  else kanitlarCiz($("#bolme"), is.kontroller);
  D.mesgul = false;
  panelleriCiz();
  guncelle(true);
  const uyari = is.kontroller.filter((k) => k.durum !== "tamam").length;
  K.rozet(AD, uyari ? `${uyari} uyarı` : null);
  D.gelenIs = null;
  D.hazir = true;
}

/** Başka işe geçer; açılamazsa eskisi ekranda kalır ve nedeni yazılır. */
async function isDegistir(ad: string): Promise<void> {
  if (ad === D.ad) return;
  try {
    oynat(false);
    if (!D.isler.some((i) => i.ad === ad)) await isleriCek();
    if (!D.isler.some((i) => i.ad === ad)) throw new Error(`İş bulunamadı: ${ad}`);
    await yukle(ad);
  } catch (e) {
    D.hata = hataMetni(e);
    if (K && D.is) panelleriCiz();
  }
}

/** Açık işin "isler" bölümündeki sırası; null: parametreleri buradan değiştirilemez. */
function ornekSirasi(): number | null {
  return D.isler.find((i) => i.ad === D.ad)?.ornek ?? null;
}

function kontrolNoktasi(aciklama: string): number | null {
  const m = /nokta (\d+)/.exec(aciklama);
  return m ? Number(m[1]) : null;
}

// --------------------------------------------------------------------- çizim

function panelleriCiz(): void {
  const is = D.is!;
  solCiz(
    $("#sol"),
    D.isler,
    (ad) => kabuk().git(`#/${AD}?is=${encodeURIComponent(ad)}`),
    is,
    D.nk!,
    D.secili,
    D.fark,
    islemSec,
  );
  mufettisYenile();
  sekmeleriCiz();
  hudCiz();
}

function mufettisYenile(): void {
  const kilit =
    ornekSirasi() === null
      ? "Bu iş Model ekranındaki parçadan üretildi. Kesme değerleri otomatik seçildi ve burada değiştirilemez; parçayı Model ekranında değiştirip yeniden gönderin."
      : null;
  mufettisCiz($("#mufettis"), D.is!, D.secili, D.hata, parametreDegistir, kilit, D.mesgul);
}

function sekmeleriCiz(): void {
  const is = D.is!;
  const hata = is.kontroller.filter((k) => k.durum !== "tamam").length;
  const s = $("#sekmeler");
  s.innerHTML = `<button role="tab" data-sekme="gcode" aria-selected="${D.sekme === "gcode"}">G-code <span class="sayi">${is.gcode.length}</span></button>
    <button role="tab" data-sekme="kanit" aria-selected="${D.sekme === "kanit"}">Kanıtlar <span class="sayi">${hata ? `${hata} ⚠` : "✓"}</span></button>`;
  s.querySelectorAll<HTMLButtonElement>("button").forEach((b) =>
    b.addEventListener("click", () => sekmeSec(b.dataset.sekme as Durum["sekme"])),
  );
}

function sekmeSec(sekme: Durum["sekme"]): void {
  D.sekme = sekme;
  sekmeleriCiz();
  if (sekme === "gcode") gcode!.kur(D.is!);
  else kanitlarCiz($("#bolme"), D.is!.kontroller);
  guncelle(true);
}

function hudCiz(): void {
  const is = D.is!;
  const isl = is.islemler[D.secili];
  $("#hudBaslik").innerHTML = `<b>${isl ? isl.ad : is.ad}</b><span>${isAdi(D.isler.find((i) => i.ad === is.ad) ?? { ad: is.ad, ornek: 0 })} · ${is.kurulum.malzeme} · ${is.kurulum.wcs}</span>`;
  const katmanlar: [Katman, string][] = [
    ["islem", "İşlem"],
    ["yuk", "Takım yükü"],
  ];
  $("#hudKatman").innerHTML = `<div class="parca" role="group" aria-label="Katman">${katmanlar
    .map(([k, ad]) => `<button data-katman="${k}" aria-pressed="${D.katman === k}">${ad}</button>`)
    .join("")}</div>${D.katman === "yuk" ? `<div class="lejant">düşük <span class="rampa"></span> yüksek</div>` : ""}`;
  $("#hudKatman")
    .querySelectorAll<HTMLButtonElement>("button")
    .forEach((b) => b.addEventListener("click", () => katmanSec(b.dataset.katman as Katman)));
  const sorun = is.kontroller.filter((k) => k.durum !== "tamam");
  const kutular = sorun.map((k) => `<div class="uyari-kutu ${k.durum}"><b>${k.baslik}</b>${k.aciklama}</div>`);
  const uyari = $("#hudUyari");
  uyari.innerHTML = kutular.length
    ? kutular.join("")
    : `<div class="uyari-kutu tamam"><b>Kanıtlar tamam</b>${is.kontroller.length} kontrol, ihlal yok</div>`;
  if (D.simHatasi !== null) {
    const d = document.createElement("div");
    d.className = "uyari-kutu uyari";
    const b = document.createElement("b");
    b.textContent = "Talaş simülasyonu gösterilemiyor";
    d.append(b, D.simHatasi);
    uyari.prepend(d);
  }
}

function katmanSec(k: Katman): void {
  D.katman = k;
  kabuk().sahne.renkKatmani(k);
  hudCiz();
  guncelle(true);
}

/** t anına göre takım, yüzey, DRO, saat, G-code vurgusu. */
function guncelle(zorla = false): void {
  const is = D.is;
  const nk = D.nk;
  if (!is || !nk || !K) return;
  const k = idxAt(D.t, nk.zaman);
  // görsel ara değer: k ile k+1 arasında, hareket yaysa yay üstünde
  let p: Nokta3 = [nk.konum[3 * k], nk.konum[3 * k + 1], nk.konum[3 * k + 2]];
  let islem = nk.islem[k];
  if (k + 1 < nk.n && nk.zaman[k + 1] > nk.zaman[k]) {
    const u = (D.t - nk.zaman[k]) / (nk.zaman[k + 1] - nk.zaman[k]);
    const hk = nk.hareket[k + 1];
    islem = nk.islem[k + 1];
    if (hk >= 0) p = hareketKonum(is.hareketler[hk], u);
    else {
      const q = k + 1;
      p = [0, 1, 2].map((i) => nk.konum[3 * k + i] + (nk.konum[3 * q + i] - nk.konum[3 * k + i]) * u) as Nokta3;
    }
  }
  D.dro = p;
  K.sahne.takimKonum(p, islem);
  K.sahne.ilerleme(k);
  K.serit.zaman(D.t);
  const satir = k + 1 < nk.n && nk.satir[k + 1] >= 0 ? nk.satir[k + 1] : nk.satir[k];
  if (D.sekme === "gcode") gcode!.vurgula(satir, D.oynuyor || zorla);
  const hk = nk.hareket[Math.min(k + 1, nk.n - 1)];
  const F = hk >= 0 ? is.hareketler[hk].F : null;
  $("#hudDro").innerHTML = `<div class="dro" data-test="dro">
    <div><i>X</i><span>${sayi(p[0])}</span></div><div><i>Y</i><span>${sayi(p[1])}</span></div><div><i>Z</i><span>${sayi(p[2])}</span></div>
    <div class="alt">${satir >= 0 ? `satır ${satir + 1}` : "—"} · ${F === null ? "G0 hızlı" : `F${F}`} · T${is.islemler[islem]?.takim.T ?? "-"}</div></div>`;
  $("#saat").innerHTML = `${sureYaz(D.t)} <span>/ ${sureYaz(is.sure.toplam)}</span>`;
}

function zamanAyarla(t: number, durdur: boolean): void {
  if (!D.is) return;
  if (durdur) oynat(false);
  D.t = Math.min(Math.max(t, 0), D.is.sure.toplam);
  guncelle();
}

// --------------------------------------------------------------------- etkileşim

function islemSec(i: number): void {
  D.secili = i;
  D.hata = null;
  const isl = D.is!.islemler[i];
  zamanAyarla(isl.t0, true);
  panelleriCiz();
}

function satirUstunde(satir: number): void {
  if (!D.is || !K) return;
  D.uzerindeSatir = satir;
  gcode!.ustundeki(satir);
  const is = D.is;
  const p = satir >= 0 ? satirUcNoktasi(satir, is.satir_hareket, is.hareketler) : null;
  const ar = satir >= 0 ? is.satir_hareket[satir] : null;
  K.sahne.hayalet(p, ar ? is.hareketler[ar[1]].islem : 0);
}

function satiraGit(satir: number): void {
  const is = D.is!;
  const nk = D.nk!;
  const ar = is.satir_hareket[satir];
  if (!ar) return;
  // satırın son hareketinin bittiği nokta
  for (let k = 0; k < nk.n; k++) {
    if (nk.hareket[k] === ar[1]) {
      zamanAyarla(nk.zaman[k], true);
      return;
    }
  }
}

async function parametreDegistir(anahtar: string, deger: number): Promise<void> {
  const istek = { islem: D.secili, anahtar, deger };
  D.bekleyen.set(`${istek.islem}:${anahtar}`, istek);
  if (D.mesgul) return; // süren hesap bitince uygulanır
  while (K && D.bekleyen.size) {
    const [kimlik, siradaki] = D.bekleyen.entries().next().value!;
    D.bekleyen.delete(kimlik);
    await parametreUygula(siradaki.islem, siradaki.anahtar, siradaki.deger);
  }
}

async function parametreUygula(islem: number, anahtar: string, deger: number): Promise<void> {
  D.mesgul = true;
  const bekle = window.setTimeout(() => K && D.mesgul && mufettisYenile(), 250); // kısa hesapta yazı titremesin
  try {
    const y = await parametreGonder(D.ad, islem, anahtar, deger);
    D.fark = y.sure_farki;
    D.hata = null;
    D.gelenIs = y.is;
    await yukle(D.ad, true, y.is);
  } catch (e) {
    D.hata = e instanceof SunucuHatasi ? e.message : String(e);
    D.gelenIs = null;
    D.mesgul = false;
    if (K && D.is) mufettisYenile();
  } finally {
    window.clearTimeout(bekle);
  }
}

// --------------------------------------------------------------------- G-code dosyası

/** AT11: indirilen / kopyalanan programın soğutması (Karar K1: atölyede varsayılan M8). */
type Sogutma = "yok" | "M8" | "M7";
let sogutma: Sogutma = "M8";
const SOGUTMA_ADI: [Sogutma, string][] = [["yok", "Soğutma: yok"], ["M8", "Soğutma: M8 (sıvı)"], ["M7", "Soğutma: M7 (sis)"]];

/** İndirilecek program: sunucu seçili soğutmayla yazar (`GET /api/ekran/freze/{ad}/gcode?sogutma=`). */
async function gcodeMetni(is: Is): Promise<string> {
  const p = await kabuk().api.getJson<{ satirlar: string[] }>(`${encodeURIComponent(is.ad)}/gcode?sogutma=${sogutma}`);
  return `${p.satirlar.join("\n")}\n`;
}

/** AT11 K1: gerçekçi çevrim süresi (ana sayı) ve simülasyon süresi; profil yoksa açıkça söylenir. */
function sureSatiri(is: Is): HTMLElement {
  const p = document.createElement("p");
  p.className = "gc-sure";
  p.dataset.testid = "sure-gercekci";
  const g = is.sure_gercekci;
  p.innerHTML =
    g === null || g === undefined
      ? `Çevrim süresi: <b>profil zaman verisi yok</b> · simülasyon ${sureYaz(is.sure.toplam)}`
      : `Çevrim süresi <b>${sureYaz(g)}</b> (ivme, takım değişimi dahil) · simülasyon ${sureYaz(is.sure.toplam)}`;
  return p;
}

/** Boy telafisi (G43 / G43.1 / Sinumerik D; G41 / G42 D'si yarıçaptır) verilmeyen takımlar; tek takımlı programda takım boyu parça sıfırına girer. */
function telafisizTakimlar(is: Is): string[] {
  const takimlar = new Map<string, boolean>();
  let t: string | null = null;
  for (const { metin } of is.gcode) {
    const kod = metin.replace(/\(.*?\)|;.*$/g, "");
    const m = /\bT(\d+)\b/.exec(kod); // GRBL takım değişimini M6 olmadan yazar
    if (m) takimlar.set((t = `T${m[1]}`), false);
    if (t && (/\bG43(\.1)?\b/.test(kod) || (/\bD\d+\b/.test(kod) && !/\bG4[12]\b/.test(kod)))) takimlar.set(t, true);
  }
  return takimlar.size > 1 ? [...takimlar].filter(([, var_]) => !var_).map(([ad]) => ad) : [];
}

/** SPEC 63: açık işi tezgâhın klasörüne gönderme penceresi. */
function tezgahaGonder(): void {
  if (!D.is || D.mesgul) return; // hesap sürerken eski program gönderilmesin
  oynat(false);
  gonderPenceresi(D.ad, isAdi(D.isler.find((i) => i.ad === D.ad) ?? { ad: D.ad, ornek: 0 }), kabuk().api);
}

/** G-code listesinin üstündeki gönder / indir / kopyala çubuğu. */
function gcodeCubugu(is: Is): HTMLElement {
  const kap = document.createElement("div");
  kap.className = "gc-arac";
  const hatali = is.kontroller.filter((k) => k.durum === "hata");
  const not = document.createElement("p");
  const varsayilan = hatali.length
    ? `Kanıtlarda ${hatali.length} hata var: ${hatali.map((k) => k.baslik).join(", ")}. Program tezgâha hazır değil.`
    : "Tezgâhta ilk çalıştırmayı parça üstünde, havada ve tek satır kipinde yapın.";
  not.textContent = varsayilan;
  not.classList.toggle("hata", hatali.length > 0);
  not.setAttribute("aria-live", "polite");
  const dugme = (metin: string, testid: string, f: () => void) => {
    const b = document.createElement("button");
    b.type = "button";
    b.className = "dugme";
    b.textContent = metin;
    b.dataset.testid = testid;
    b.addEventListener("click", f);
    return b;
  };
  let onay = false; // hatalı program için ikinci tıklama
  const indir = dugme("İndir (.nc)", "gcode-indir", async () => {
    if (hatali.length && !onay) {
      onay = true;
      indir.textContent = "Yine de indir";
      return;
    }
    let metin: string;
    try {
      metin = await gcodeMetni(is);
    } catch (e) {
      not.textContent = `Program alınamadı: ${e instanceof Error ? e.message : String(e)}`;
      not.classList.add("hata");
      return;
    }
    const adres = URL.createObjectURL(new Blob([metin], { type: "text/plain" }));
    const a = document.createElement("a");
    a.href = adres;
    a.download = `${is.ad}.nc`;
    a.click();
    window.setTimeout(() => URL.revokeObjectURL(adres), 1000);
  });
  const kopyala = dugme("Kopyala", "gcode-kopyala", async () => {
    try {
      await navigator.clipboard.writeText(await gcodeMetni(is));
      kopyala.textContent = "Kopyalandı";
    } catch {
      kopyala.textContent = "Kopyalanamadı";
    }
    window.setTimeout(() => (kopyala.textContent = "Kopyala"), 2000);
  });
  const telafisiz = telafisizTakimlar(is);
  if (telafisiz.length) {
    indir.disabled = kopyala.disabled = true;
    not.textContent = `Program verilmiyor: ${telafisiz.join(", ")} için takım boyu telafisi yok. Takım değişiminden sonra Z yanlış olur.`;
    not.classList.add("hata");
  }
  const gonder = dugme("Tezgâha gönder…", "gcode-gonder", tezgahaGonder);
  gonder.classList.add("birincil");
  const sec = document.createElement("select");
  sec.className = "dugme";
  sec.dataset.testid = "gcode-sogutma";
  sec.setAttribute("aria-label", "Soğutma");
  for (const [v, metin] of SOGUTMA_ADI) sec.append(new Option(metin, v));
  sec.value = sogutma;
  sec.addEventListener("change", () => (sogutma = sec.value as Sogutma));
  kap.append(gonder, indir, kopyala, sec, sureSatiri(is), not);
  return kap;
}

const OYNAT_SVG = `<svg viewBox="0 0 16 16" fill="currentColor" aria-hidden="true"><path d="M4 2.5v11l9-5.5z"/></svg>`;
const DURAKLAT_SVG = `<svg viewBox="0 0 16 16" fill="currentColor" aria-hidden="true"><path d="M3.5 2.5h3v11h-3zM9.5 2.5h3v11h-3z"/></svg>`;

function oynat(acik: boolean): void {
  if (acik && D.is && D.t >= D.is.sure.toplam) D.t = 0;
  D.oynuyor = acik;
  const b = $("#oynat");
  b.innerHTML = acik ? DURAKLAT_SVG : OYNAT_SVG;
  b.setAttribute("aria-label", acik ? "Duraklat (Boşluk)" : "Oynat (Boşluk)");
}

function hizCiz(): void {
  const h = $("#hiz");
  h.innerHTML = HIZLAR.map((v) => `<button data-hiz="${v}" aria-pressed="${D.hiz === v}">×${v}</button>`).join("");
  h.querySelectorAll<HTMLButtonElement>("button").forEach((b) =>
    b.addEventListener("click", () => {
      D.hiz = Number(b.dataset.hiz);
      hizCiz();
    }),
  );
}

function adim(yon: 1 | -1): void {
  const nk = D.nk;
  if (!nk) return;
  const k = idxAt(D.t, nk.zaman);
  let j = Math.min(Math.max(k + yon, 0), nk.n - 1);
  while (j > 0 && j < nk.n - 1 && nk.zaman[j] === nk.zaman[k]) j += yon;
  zamanAyarla(nk.zaman[j], true);
}

function tus(e: KeyboardEvent): void {
  if (e.ctrlKey || e.metaKey || e.altKey) return;
  if (e.key === "Escape") {
    satirUstunde(-1);
    return;
  }
  const hedef = e.target as HTMLElement;
  if (hedef.matches("input, textarea, select") || hedef.isContentEditable) return;
  if (e.key === " ") {
    if (hedef.matches("button")) return; // odaklı düğmenin kendi Boşluk davranışı
    e.preventDefault();
    oynat(!D.oynuyor);
  } else if (e.key === "ArrowRight") {
    e.preventDefault();
    adim(1);
  } else if (e.key === "ArrowLeft") {
    e.preventDefault();
    adim(-1);
  } else if (e.key === "Home") zamanAyarla(0, true);
  else if (e.key === "End" && D.is) zamanAyarla(D.is.sure.toplam, true);
}

function dinle(el: EventTarget, tur: string, f: (e: Event) => void): void {
  el.addEventListener(tur, f);
  temizlik.push(() => el.removeEventListener(tur, f));
}

// --------------------------------------------------------------------- komutlar

/** Parametre anahtarı → palette yazılabilecek eş anlamlılar (ör. "çap 12"). */
const ESANLAMLI: Record<string, string[]> = {
  D: ["çap", "cap", "takım", "takim", "d"],
  ap: ["paso", "derinlik", "ap"],
  F: ["ilerleme", "f"],
  rpm: ["devir", "s", "rpm"],
  stepover: ["adım", "adim", "stepover"],
  q: ["gagalama", "q"],
};

function komutlar(): Komut[] {
  const is = D.is;
  if (!is) return [];
  const isl = is.islemler[D.secili];
  const ornek = ornekSirasi();
  const parametre: Komut[] = isl && ornek !== null
    ? Object.keys(isl.parametreler)
        .filter((a) => a in ESANLAMLI)
        .map((a) => ({
          kimlik: `freze.parametre.${a}`,
          baslik: `${PARAMETRE[a]?.ad ?? a} (${isl.ad} · şu an ${isl.parametreler[a]})`,
          anahtar_kelimeler: ESANLAMLI[a],
          desen: `${ESANLAMLI[a][0]} <sayı>`,
          calistir: (sayi?: number) => (sayi === undefined ? undefined : parametreDegistir(a, sayi)),
          yama: (sayi: number) => [
            { bolum: "isler", isaretci: `/ornekler/${ornek}/parametreler/${D.secili}/${a}`, deger: sayi },
          ],
        }))
    : [];
  return [
    ...parametre,
    ...D.isler
      .filter((i) => i.ad !== D.ad)
      .map((i) => ({
        kimlik: `freze.is.${i.ad}`,
        baslik: `İş aç: ${isAdi(i)}`,
        anahtar_kelimeler: [i.ad],
        calistir: () => kabuk().git(`#/${AD}?is=${encodeURIComponent(i.ad)}`),
      })),
    { kimlik: "freze.oynat", baslik: D.oynuyor ? "Duraklat" : "Oynat", anahtar_kelimeler: ["boşluk"], calistir: () => oynat(!D.oynuyor) },
    { kimlik: "freze.basa", baslik: "Başa dön", anahtar_kelimeler: ["home"], calistir: () => zamanAyarla(0, true) },
    { kimlik: "freze.sona", baslik: "Sona git", anahtar_kelimeler: ["end", "son yüzey"], calistir: () => zamanAyarla(is.sure.toplam, true) },
    { kimlik: "freze.katman.islem", baslik: "Katman: işlem", anahtar_kelimeler: ["yüzey işlem rengiyle"], calistir: () => katmanSec("islem") },
    { kimlik: "freze.katman.yuk", baslik: "Katman: takım yükü", anahtar_kelimeler: ["talaş kaldırma hızı"], calistir: () => katmanSec("yuk") },
    { kimlik: "freze.gcode", baslik: "G-code", anahtar_kelimeler: ["sekme"], calistir: () => sekmeSec("gcode") },
    { kimlik: "freze.gonder", baslik: "Tezgâha gönder", anahtar_kelimeler: ["dnc", "usb", "program yolla"], calistir: tezgahaGonder },
    { kimlik: "freze.kanit", baslik: "Kanıtlar", anahtar_kelimeler: ["sekme"], calistir: () => sekmeSec("kanit") },
    ...is.islemler.map((i) => ({
      kimlik: `freze.islem.${i.i}`,
      baslik: `İşlem: ${i.ad}`,
      anahtar_kelimeler: [i.anahtar, `${sureYaz(i.t0)} · T${i.takim.T}`],
      calistir: () => islemSec(i.i),
    })),
  ];
}

// --------------------------------------------------------------------- EkranModulu

function secimIs(secim?: string): string | null {
  return secim ? new URLSearchParams(secim).get("is") : null;
}

/** İstenen iş, yoksa son açık iş, yoksa listenin ilki. */
function acilacakIs(istenen: string | null): string {
  const var_ = (ad: string | null) => ad !== null && D.isler.some((i) => i.ad === ad);
  return var_(istenen) ? istenen! : var_(D.ad) ? D.ad : D.isler[0].ad;
}

const freze: EkranModulu = {
  ad: AD,
  baslik: "Freze",
  tus: "1",

  async ac(_alan: HTMLElement, k: Kabuk, secim?: string): Promise<void> {
    K = k;
    D.hazir = false;
    gcode ??= new GcodePaneli($("#bolme"), satirUstunde, satiraGit, gcodeCubugu);
    k.sahne.isKatmani(k.sahne.katman(AD));
    k.sahne.renkKatmani(D.katman);
    k.serit.dinle((t) => zamanAyarla(t, true));
    // Getter kopyalansın diye defineProperties (Object.assign değeri kopyalar).
    const kancaAlanlari = {
      get hazir() {
        return D.hazir && !D.mesgul;
      },
      hayaletKonum: () => (K ? K.sahne.hayaletKonum() : null),
      dro: () => [...D.dro] as Nokta3,
      zaman: () => D.t,
      gcodeSatirSayisi: () => (D.gelenIs ?? D.is)?.gcode.length ?? 0,
      toplamSure: () => (D.gelenIs ?? D.is)?.sure.toplam ?? 0,
      yuzey: () => (K ? K.sahne.yuzey() : null),
    };
    Object.defineProperties(k.kanca, Object.getOwnPropertyDescriptors(kancaAlanlari));
    hizCiz();
    oynat(false);
    dinle($("#oynat"), "click", () => oynat(!D.oynuyor));
    dinle(document, "keydown", (e) => tus(e as KeyboardEvent));
    await isleriCek();
    if (!K) return;
    await yukle(acilacakIs(secimIs(secim)));
  },

  kapat(): void {
    oynat(false);
    for (const f of temizlik.splice(0)) f();
    if (K) {
      K.sahne.hayalet(null, 0);
      K.sahne.katmanBirak(AD);
      K.serit.bosalt();
    }
    K = null;
    D.hazir = false;
    D.mesgul = false;
    D.bekleyen.clear();
    yukleme++;
    onceki = null;
  },

  async tazele(): Promise<void> {
    if (!K || !D.ad) return;
    await isleriCek();
    const ad = acilacakIs(null);
    await yukle(ad, ad === D.ad);
  },

  komutlar,

  sec(oge: string): void {
    const i = Number(oge);
    if (D.isler.some((x) => x.ad === oge) || !Number.isInteger(i)) void isDegistir(oge);
    else if (D.is && Number.isInteger(i) && i >= 0 && i < D.is.islemler.length) islemSec(i);
  },

  kare(t: number): void {
    const dt = onceki === null ? 0 : Math.min(t - onceki, 0.1);
    onceki = t;
    if (D.oynuyor && D.is) {
      D.t += dt * D.hiz;
      if (D.t >= D.is.sure.toplam) {
        D.t = D.is.sure.toplam;
        oynat(false);
      }
      guncelle();
    }
  },
};

export default freze;
