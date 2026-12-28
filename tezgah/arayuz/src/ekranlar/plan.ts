// SPEC 47a — Plan ekranı: otomatik CAM planı (SPEC 29). Özellik listesi (önce planlanamayanlar), takım
// kapatıp "Ne olurdu?" farkı, doğrulama ve freze / torna ekranında açma. Hesap yapmaz: her sayı sunucudan.
// SPEC 47d: kullanıcının STEP parçası, yön ve ham malzeme payları, G-code indirme.
// Sahneye yalnız "plan" katmanına çizer (parça ağı ya da özellik geometrisi).

import "./plan.css";

import * as THREE from "three";
import { toCreasedNormals } from "three/examples/jsm/utils/BufferGeometryUtils.js";
import { vurgula } from "../gcode";
import { sureYaz } from "../serit";
import type { Kontrol } from "../tipler";
import { type Fark, base64, farkRozetleri, gerekceMetni, ozellikSirala } from "./plan_yardim";
import type { EkranModulu, Kabuk, Komut } from "./tip";

const AD = "plan";
const HATA_RENGI = "#e3604d";
/** İşlem türü (PlannedOp.kind) → renk; freze ve torna ekranlarının renk ailesi. */
const TUR_RENGI: Record<string, string> = {
  yuz_alma: "#93a6ba",
  cep: "#d6a54e",
  cep_kalan: "#e3795d",
  delik: "#b98ae0",
  lamba: "#5cb8dc",
  alin: "#93a6ba",
  dis_kaba: "#d6a54e",
  dis_finis: "#5cb8dc",
  kanal: "#b98ae0",
};
const YEDEK_RENK = "#55c08f";
/** SPEC 27 özellik türü → okunur ad; sıra numarası adresten gelir. */
const TUR_ADI: Record<string, string> = {
  faces: "Yüzey",
  opens: "Açık bölge",
  pockets: "Cep",
  holes: "Delik",
  alt_yuz: "Alt yüz",
  alin: "Alın",
  dis: "Dış profil",
  ic: "İç profil",
  grooves: "Kanal",
  recesses: "Girinti",
};
const SECENEK_ADI: Record<string, string> = {
  n_max: "En yüksek devir (dev/dk)",
  rpm_max: "Devir sınırı G50 (dev/dk)",
  rest: "Kalan malzeme işlemleri",
  alt_bosluk: "Parça altı boşluk (mm)", // AT11 / AT2: paralel ya da feda plaka; boş → 0
};

const $ = <T extends HTMLElement = HTMLElement>(q: string) => document.querySelector<T>(q)!;

function ozellikAdi(adres: string): string {
  const m = /^([a-z_]+)(?:\[(\d+)\])?$/.exec(adres);
  if (!m) return adres;
  const ad = TUR_ADI[m[1]] ?? m[1];
  return m[2] === undefined ? ad : `${ad} ${Number(m[2]) + 1}`;
}

interface Ozellik {
  adres: string;
  tur: string;
  durum: "planlandi" | "planlanamadi";
  islemler: string[];
  kod?: string;
  geometri: Record<string, unknown>;
}

interface Takim {
  id: number;
  ad: string;
  tur: string;
  D: number | null;
  acik: boolean;
}

interface Plan {
  sema: number;
  ad: string;
  tur: "freze" | "torna";
  malzeme: string;
  baglamalar: { i: number; wcs: string; stok: Record<string, number | string> }[];
  ozellikler: Ozellik[];
  islemler: { name: string; kind: string; setup?: number; feature: string; tool_id: number; sure: number }[];
  planlanamayan: { adres: string; kod: string; detay: string; metin: string }[];
  notlar: { adres: string; kod: string; deger: number; detay: string; metin: string }[];
  takim_degisimi: number;
  takimlar: Takim[];
  secenekler: Record<string, number | boolean | null>;
  dogrulama: Record<string, unknown> | null;
  gcode: string[][];
  kontroller: Kontrol[];
}

/** Yüklenen parçanın yönü ve ham malzeme payları [mm]. */
interface Kurulum {
  tur: "freze" | "torna";
  yon: string;
  yan: number;
  ust: number;
  alt: number;
  olcu: [number, number, number];
  torna_uygun: boolean;
  torna_neden: string | null;
}

interface Program {
  dosya: string;
  satirlar: string[];
  dogrulandi: boolean;
}

interface Ornek {
  ad: string;
  tur: string;
  aciklama: string;
  hazir: boolean;
  /** Parça ağı var mı; yoksa plan özellik kaydındandır ve yalnız özellikler çizilir. */
  parca: boolean;
  neden: string | null;
  /** Yalnız kullanıcının yüklediği parçada. */
  kurulum?: Kurulum;
}

interface Durum {
  K: Kabuk | null;
  alan: HTMLElement | null;
  ornekler: Ornek[];
  ad: string;
  plan: Plan | null;
  fark: Fark | null;
  secili: string | null;
  mesgul: boolean;
  hata: string | null;
  sekme: "gcode" | "kanit";
  bag: number;
  lehce: string;
  /** AT11: indirilen freze programının soğutması (Karar K1: varsayılan M8). */
  sogutma: "yok" | "M8" | "M7";
}

const D: Durum = {
  K: null,
  alan: null,
  ornekler: [],
  ad: "",
  plan: null,
  fark: null,
  secili: null,
  mesgul: false,
  hata: null,
  sekme: "kanit",
  bag: 0,
  lehce: "",
  sogutma: "M8",
};

const YON_ADI: Record<Kurulum["tur"], [string, string][]> = {
  freze: ["+z", "-z", "+x", "-x", "+y", "-y"].map((y) => [y, `${y.toUpperCase().replace("-", "−")} yukarı`]),
  torna: [
    ["+z", "Bulunan yön"],
    ["-z", "Ters çevrilmiş"],
  ],
};
const PAY_ADI: Record<Kurulum["tur"], [("yan" | "ust" | "alt"), string][]> = {
  freze: [["yan", "Yan pay (mm)"], ["ust", "Üst pay (mm)"], ["alt", "Alt pay (mm)"]],
  torna: [["yan", "Yarıçap payı (mm)"], ["ust", "Ön pay (mm)"], ["alt", "Arka pay, bağlama (mm)"]],
};
const LEHCELER: Record<Kurulum["tur"], [string, string][]> = {
  freze: [["grbl", "GRBL"], ["fanuc", "Fanuc"]],
  torna: [["fanuc", "Fanuc"]],
};

function el<K extends keyof HTMLElementTagNameMap>(
  etiket: K,
  ozellik: Record<string, string> = {},
  ...cocuk: (Node | string)[]
): HTMLElementTagNameMap[K] {
  const e = document.createElement(etiket);
  for (const [k, v] of Object.entries(ozellik)) e.setAttribute(k, v);
  e.append(...cocuk);
  return e;
}

// ---------------------------------------------------------------- sunucu

/** Örneği yükler. Yeni örnekte kamera parçaya çerçevelenir; tazelemede görünüm korunur. */
async function yukle(ad: string, kameraKoru = false): Promise<void> {
  const K = D.K!;
  let P: Plan;
  try {
    P = await K.api.getJson<Plan>(`/${ad}`);
  } catch (e) {
    // Yüklenen parça planlanamıyorsa parça ve kurulumu ekranda kalır: yön değiştirilebilir.
    if (D.K === K && kurulumu(ad)) await plansiz(ad, kameraKoru);
    throw e;
  }
  if (D.K !== K) return; // bu arada ekran kapandı
  if (ad !== D.ad) D.bag = 0;
  D.ad = ad;
  D.plan = P;
  D.fark = null;
  if (!P.ozellikler.some((o) => o.adres === D.secili)) D.secili = null;
  await sahneCiz(kameraKoru);
  ciz();
}

const kurulumu = (ad: string): Kurulum | undefined => D.ornekler.find((o) => o.ad === ad)?.kurulum;

async function plansiz(ad: string, kameraKoru: boolean): Promise<void> {
  const K = D.K!;
  Object.assign(D, { ad, plan: null, fark: null, secili: null, bag: 0 });
  const ag = agMesh(await K.api.getIkili(`/${ad}/ag`));
  if (D.K !== K) return;
  const g = K.sahne.katman(AD);
  temizle(g);
  g.add(ag);
  if (!kameraKoru) cercevele(K, g);
  K.sahne.ciz();
}

/** Dosya yalnız Tezgah'ın kendi sunucusuna gider; projeye yazılmaz. */
function dosyaYukle(f: File): Promise<void> {
  return istek(async () => {
    const govde = { dosya: f.name, icerik: base64(new Uint8Array(await f.arrayBuffer())) };
    const o = await D.K!.api.postJson<Ornek>("/yukle", govde, "STEP yükle");
    await listele();
    await yukle(o.ad);
  });
}

function kurulumDegistir(alan: Partial<Kurulum>): Promise<void> {
  return istek(async () => {
    await D.K!.api.postJson<Ornek>(`/${D.ad}/kurulum`, alan, "Parça kurulumu");
    await listele();
    await yukle(D.ad, !("tur" in alan || "yon" in alan));
  });
}

async function listele(): Promise<void> {
  D.ornekler = (await D.K!.api.getJson<{ ornekler: Ornek[] }>("/ornekler")).ornekler;
}

function gcodeIndir(): Promise<void> {
  return istek(async () => {
    const q = new URLSearchParams();
    if (D.lehce) q.set("lehce", D.lehce);
    if (D.plan?.tur === "freze") q.set("sogutma", D.sogutma); // torna programında soğutma seçimi yok
    const s = q.toString();
    const p = await D.K!.api.getJson<Program>(`/${D.ad}/gcode/${D.bag}${s ? `?${s}` : ""}`);
    const adres = URL.createObjectURL(new Blob([`${p.satirlar.join("\n")}\n`], { type: "text/plain" }));
    el("a", { href: adres, download: p.dosya }).click();
    setTimeout(() => URL.revokeObjectURL(adres), 10_000);
  });
}

async function istek(f: () => Promise<void>): Promise<void> {
  if (D.mesgul) return;
  D.mesgul = true;
  D.hata = null;
  ciz();
  try {
    await f();
  } catch (e) {
    D.hata = e instanceof Error ? e.message : String(e);
  } finally {
    D.mesgul = false;
    ciz();
  }
}

function neOlurdu(govde: Record<string, unknown>, etiket: string): Promise<void> {
  return istek(async () => {
    const r = await D.K!.api.postJson<{ plan: Plan; fark: Fark }>(`/${D.ad}/ne_olurdu`, govde, etiket);
    D.plan = r.plan;
    D.fark = r.fark;
    if (!r.plan.ozellikler.some((o) => o.adres === D.secili)) D.secili = null;
  });
}

function takimDegistir(t: Takim): Promise<void> {
  const govde = t.acik ? { takim_kapat: [t.id] } : { takim_ac: [t.id] };
  return neOlurdu(govde, `${t.acik ? "Kapat" : "Aç"}: T${t.id} ${t.ad}`);
}

function dogrula(): Promise<void> {
  return istek(async () => {
    D.plan = await D.K!.api.postJson<Plan>(`/${D.ad}/dogrula`, {}, "Planı doğrula");
    D.sekme = "kanit";
  });
}

function ac(bag: number): Promise<void> {
  return istek(async () => {
    const r = await D.K!.api.postJson<{ adres: string }>(`/${D.ad}/ac`, { bag }, `Aç: bağlama ${bag + 1}`);
    D.K?.git(r.adres);
  });
}

// ---------------------------------------------------------------- sahne

function temizle(g: THREE.Group): void {
  for (const c of [...g.children]) {
    g.remove(c);
    c.traverse((o) => {
      const m = o as THREE.Mesh;
      m.geometry?.dispose();
      const mat = m.material as THREE.Material | THREE.Material[] | undefined;
      if (Array.isArray(mat)) for (const x of mat) x.dispose();
      else {
        (mat as THREE.SpriteMaterial | undefined)?.map?.dispose();
        mat?.dispose();
      }
    });
  }
}

function cizgi(p: THREE.Vector3[], renk: string, kesikli: boolean, kapali = true): THREE.Line {
  const g = new THREE.BufferGeometry().setFromPoints(kapali ? [...p, p[0]] : p);
  if (!kesikli) return new THREE.Line(g, new THREE.LineBasicMaterial({ color: renk }));
  const l = new THREE.Line(g, new THREE.LineDashedMaterial({ color: renk, dashSize: 2, gapSize: 1.5 }));
  l.computeLineDistances();
  return l;
}

/** Özelliğin rengi: ilk işleminin türü; planlanamayan kırmızı. */
function renk(oz: Ozellik): string {
  if (oz.durum === "planlanamadi") return HATA_RENGI;
  const op = D.plan?.islemler.find((i) => i.name === oz.islemler[0]);
  return op ? islemRengi(op.kind) : YEDEK_RENK;
}

const islemRengi = (tur: string): string => TUR_RENGI[tur] ?? YEDEK_RENK;

async function sahneCiz(kameraKoru: boolean): Promise<void> {
  const K = D.K!;
  const P = D.plan!;
  const parcali = D.ornekler.find((o) => o.ad === P.ad)?.parca ?? false;
  const ag = parcali ? agMesh(await K.api.getIkili(`/${P.ad}/ag`)) : null;
  if (D.K !== K) return;
  const g = K.sahne.katman(AD);
  temizle(g);
  g.add(stokCiz(P));
  if (ag) g.add(ag);
  ozellikCiz(g, P);
  if (!kameraKoru) cercevele(K, g);
  K.sahne.ciz();
}

/** Ham malzemenin sınırı: freze kutu, torna silindir (z ekseni). */
function stokCiz(P: Plan): THREE.LineSegments {
  const s = P.baglamalar[0].stok as Record<string, number>;
  let geo: THREE.BufferGeometry;
  if (P.tur === "torna") {
    geo = new THREE.CylinderGeometry(s.D / 2, s.D / 2, s.zmax - s.zmin, 48);
    geo.rotateX(Math.PI / 2);
    geo.translate(0, 0, (s.zmin + s.zmax) / 2);
  } else {
    geo = new THREE.BoxGeometry(s.x1 - s.x0, s.y1 - s.y0, s.z1 - s.z0);
    geo.translate((s.x0 + s.x1) / 2, (s.y0 + s.y1) / 2, (s.z0 + s.z1) / 2);
  }
  const kenar = new THREE.EdgesGeometry(geo, 30);
  geo.dispose();
  return new THREE.LineSegments(kenar, new THREE.LineBasicMaterial({ color: 0x5d6875 }));
}

function cercevele(K: Kabuk, g: THREE.Group): void {
  const kutu = new THREE.Box3().setFromObject(g);
  if (kutu.isEmpty()) return;
  const m = kutu.getCenter(new THREE.Vector3());
  const r = kutu.getSize(new THREE.Vector3()).length() * 1.9;
  K.sahne.kontrol.target.copy(m);
  K.sahne.kamera.position.set(m.x - r * 0.42, m.y - r * 0.72, m.z + r * 0.55);
  K.sahne.kontrol.update();
}

function agMesh(b: ArrayBuffer): THREE.Mesh {
  const [nv, nt] = new Uint32Array(b, 0, 2);
  const geo = new THREE.BufferGeometry();
  geo.setAttribute("position", new THREE.BufferAttribute(new Float32Array(b, 8, nv * 3), 3));
  geo.setIndex(new THREE.BufferAttribute(new Uint32Array(b, 8 + 12 * nv, nt * 3), 1));
  const mat = new THREE.MeshStandardMaterial({
    color: 0x9aa4b2,
    metalness: 0.3,
    roughness: 0.6,
    side: THREE.DoubleSide,
    polygonOffset: true, // yüzeyle aynı düzlemdeki özellik boyası öne çıksın
    polygonOffsetFactor: 2,
    polygonOffsetUnits: 2,
  });
  return new THREE.Mesh(toCreasedNormals(geo, Math.PI / 6), mat);
}

function boya(renk: string, secili: boolean): THREE.MeshBasicMaterial {
  return new THREE.MeshBasicMaterial({
    color: renk,
    transparent: true,
    opacity: secili ? 0.85 : 0.4,
    side: THREE.DoubleSide,
    depthWrite: false,
  });
}

/** Özellik haritası: alanlar tabanında boyalı, delikler silindir, torna profilleri kalın çizgi. */
function ozellikCiz(g: THREE.Group, P: Plan): void {
  const ust = new THREE.Group();
  ust.name = "ozellikler";
  for (const oz of P.ozellikler) {
    const G = oz.geometri;
    const r = renk(oz);
    const secili = oz.adres === D.secili;
    const kesikli = oz.durum === "planlanamadi";
    if (Array.isArray(G.dis)) {
      const dis = G.dis as number[][];
      const adalar = (G.adalar as number[][][]) ?? [];
      const alt = Number(G.z_alt);
      const at = (hat: number[][], z: number) => hat.map(([x, y]) => new THREE.Vector3(x, y, z));
      for (const hat of [dis, ...adalar]) {
        ust.add(cizgi(at(hat, alt), r, kesikli), cizgi(at(hat, Number(G.z_ust)), r, kesikli));
      }
      // Açık bölge ve yüzey bütün parçayı örter: yalnız seçilince boyanır.
      if (secili || oz.tur === "pockets") {
        const v2 = (hat: number[][]) => hat.map(([x, y]) => new THREE.Vector2(x, y));
        const sekil = new THREE.Shape(v2(dis));
        sekil.holes = adalar.map((a) => new THREE.Path(v2(a)));
        const m = new THREE.Mesh(new THREE.ShapeGeometry(sekil), boya(r, secili));
        m.position.z = alt + 0.05;
        ust.add(m);
      }
    } else if (Array.isArray(G.merkez)) {
      const o = new THREE.Vector3(...(G.merkez as [number, number, number]));
      const a = new THREE.Vector3(...(G.eksen as [number, number, number])).normalize();
      const L = Number(G.derinlik);
      const R = Number(G.D) / 2;
      const q = new THREE.Quaternion().setFromUnitVectors(new THREE.Vector3(0, 1, 0), a);
      const sil = new THREE.Mesh(new THREE.CylinderGeometry(R, R, L, 32, 1, true), boya(r, secili));
      sil.quaternion.copy(q);
      sil.position.copy(o).addScaledVector(a, L / 2);
      const daire = Array.from({ length: 32 }, (_, k) => {
        const t = (2 * Math.PI * k) / 32;
        return new THREE.Vector3(R * Math.cos(t), 0, R * Math.sin(t)).applyQuaternion(q).add(o);
      });
      ust.add(sil, cizgi(daire, r, kesikli));
    } else if (Array.isArray(G.profil)) {
      // torna: [x, z] → XZ yarı düzleminin iki yanı; parçanın üstünden görünsün diye derinlik denetimsiz
      for (const s of [1, -1]) {
        const p = (G.profil as number[][]).map(([x, z]) => new THREE.Vector3(s * x, 0, z));
        const l = cizgi(p, secili ? "#ffffff" : r, kesikli, false);
        (l.material as THREE.Material).depthTest = false;
        l.renderOrder = secili ? 2 : 1;
        ust.add(l);
      }
    }
    const artik = P.notlar.find((n) => n.adres === oz.adres && n.kod === "kose_artigi");
    if (artik && Array.isArray(G.dis)) {
      const kutu = new THREE.Box2().setFromPoints((G.dis as number[][]).map(([x, y]) => new THREE.Vector2(x, y)));
      const e = etiket(`köşe artığı ${artik.deger.toFixed(1)} mm³`);
      e.position.set(kutu.max.x, kutu.max.y, Number(G.z_ust) + 4);
      ust.add(e);
    }
  }
  g.add(ust);
}

/** Sahnede kameraya dönük metin. */
function etiket(metin: string): THREE.Sprite {
  const tv = document.createElement("canvas");
  const c = tv.getContext("2d")!;
  const yazi = "600 28px Archivo, system-ui, sans-serif";
  c.font = yazi;
  tv.width = Math.ceil(c.measureText(metin).width) + 24;
  tv.height = 44;
  c.fillStyle = "rgba(13, 17, 22, .88)";
  c.fillRect(0, 0, tv.width, tv.height);
  c.font = yazi;
  c.textBaseline = "middle";
  c.fillStyle = "#e6a43a";
  c.fillText(metin, 12, 23);
  const s = new THREE.Sprite(new THREE.SpriteMaterial({ map: new THREE.CanvasTexture(tv), depthTest: false }));
  s.scale.set((5 * tv.width) / tv.height, 5, 1);
  s.renderOrder = 3;
  return s;
}

// ---------------------------------------------------------------- paneller

function dugme(metin: string, basinca: () => void, ozellik: Record<string, string> = {}): HTMLButtonElement {
  const b = el("button", { type: "button", ...ozellik }, metin);
  b.addEventListener("click", basinca);
  return b;
}

function bolum(baslik: string, sag: string, ...cocuk: (Node | string)[]): HTMLElement {
  return el("section", { class: "bolum" }, el("h2", { class: "ust-baslik" }, baslik, el("span", {}, sag)), ...cocuk);
}

function kv(satirlar: [string, string][]): HTMLElement {
  return el("dl", { class: "kv" }, ...satirlar.flatMap(([a, b]) => [el("dt", {}, a), el("dd", {}, b)]));
}

const toplamSure = (P: Plan): number => P.islemler.reduce((s, x) => s + x.sure, 0);

function ozellikSatiri(P: Plan, oz: Ozellik): HTMLElement {
  const b = dugme("", () => sec(oz.adres), {
    class: "p-oz",
    "data-testid": "plan-ozellik",
    "data-adres": oz.adres,
    "data-durum": oz.durum,
    "data-odak": `oz-${oz.adres}`,
    "aria-pressed": String(oz.adres === D.secili),
  });
  b.style.setProperty("--r", renk(oz));
  b.append(el("b", {}, ozellikAdi(oz.adres)), el("code", {}, oz.adres));
  for (const p of P.planlanamayan.filter((x) => x.adres === oz.adres)) {
    b.append(el("span", { class: "p-neden" }, gerekceMetni(p.kod), el("code", {}, p.kod)));
  }
  for (const n of P.notlar.filter((x) => x.adres === oz.adres)) {
    b.append(el("span", { class: "p-not" }, `${gerekceMetni(n.kod)}: ${n.detay}`));
  }
  const cipler = el("span", { class: "p-cipler" });
  for (const ad of oz.islemler) {
    const c = el("span", { class: "p-cip" }, ad);
    c.style.setProperty("--c", islemRengi(P.islemler.find((i) => i.name === ad)?.kind ?? ""));
    cipler.append(c);
  }
  if (oz.islemler.length) b.append(cipler);
  return el("li", {}, b);
}

function solCiz(alan: HTMLElement): void {
  const P = D.plan;
  const secim = el("select", { class: "p-secim", "aria-label": "Plan parçası", "data-odak": "ornek", "data-testid": "plan-ornek" });
  for (const o of D.ornekler) {
    const ad = o.kurulum ? `Dosya: ${o.aciklama}` : o.ad;
    const s = el("option", { value: o.ad }, o.hazir ? ad : `${ad} (${o.neden})`);
    s.disabled = !o.hazir;
    s.selected = o.ad === D.ad;
    secim.append(s);
  }
  secim.disabled = D.mesgul;
  secim.addEventListener("change", () => void istek(() => yukle(secim.value)));
  const ornek = D.ornekler.find((o) => o.ad === D.ad);
  const k = ornek?.kurulum;
  const aciklama = k
    ? `${k.olcu.map((v) => v.toFixed(1)).join(" × ")} mm. Plan örnek alüminyum takımlarıyla kurulur; kendi takımlarınızla denetleyin.`
    : (ornek?.aciklama ?? "");
  const is = bolum("Otomatik plan", P?.tur ?? k?.tur ?? "", secim, yukleDugmesi(), el("p", { class: "p-aciklama" }, aciklama));
  if (D.hata) {
    is.append(el("div", { class: "hata-kutu", role: "alert" }, el("b", {}, "İşlem tamamlanamadı"), D.hata));
    if (k && P === null) is.append(el("p", { class: "p-aciklama" }, "Bu yönde plan kurulamadı. Aşağıdan başka bir yön deneyin."));
  }
  alan.append(is);
  if (k) alan.append(kurulumBolumu(k));
  if (P === null) return;
  const planli = P.ozellikler.filter((o) => o.durum === "planlandi").length;
  is.append(
    kv([
      ["Malzeme", P.malzeme],
      ["Bağlama", String(P.baglamalar.length)],
      ["İşlem", String(P.islemler.length)],
      ["Takım değişimi", String(P.takim_degisimi)],
      ["Planlanan özellik", `${planli} / ${P.ozellikler.length}`],
    ]),
    el(
      "div",
      { class: "cevrim" },
      el("div", {}, el("small", {}, "Kesme süresi"), el("span", { class: "buyuk" }, sureYaz(toplamSure(P)))),
    ),
  );
  const liste = el("ol", { class: "p-liste" }, ...ozellikSirala(P.ozellikler).map((oz) => ozellikSatiri(P, oz)));
  alan.append(bolum("Özellikler", String(P.ozellikler.length), liste));
}

function yukleDugmesi(): HTMLElement {
  const girdi = el("input", { type: "file", accept: ".step,.stp", "data-testid": "plan-dosya", hidden: "" });
  girdi.addEventListener("change", () => {
    const f = girdi.files?.[0];
    if (f) void dosyaYukle(f);
  });
  const b = dugme(D.mesgul ? "Hesaplanıyor…" : "STEP dosyası aç…", () => girdi.click(), {
    class: "p-yukle",
    "data-odak": "yukle",
    "data-testid": "plan-yukle",
  });
  b.disabled = D.mesgul;
  return el("div", {}, girdi, b);
}

function secici(ad: string, secenekler: [string, string][], deger: string, degisince: (v: string) => void): HTMLSelectElement {
  const s = el("select", { class: "p-secim", "data-kurulum": ad, "data-odak": `kur-${ad}` });
  for (const [v, metin] of secenekler) s.append(el("option", { value: v }, metin));
  s.value = deger;
  s.disabled = D.mesgul;
  s.addEventListener("change", () => degisince(s.value));
  return s;
}

function kurulumBolumu(k: Kurulum): HTMLElement {
  const satir = (metin: string, g: HTMLElement) => el("label", { class: "p-secenek" }, el("span", {}, metin), g);
  const turler: [string, string][] = [["freze", "Freze"], ["torna", k.torna_uygun ? "Torna" : "Torna (dönel parça değil)"]];
  const tur = secici("tur", turler, k.tur, (v) => void kurulumDegistir({ tur: v as Kurulum["tur"] }));
  tur.options[1].disabled = !k.torna_uygun;
  const b = bolum(
    "Yön ve ham malzeme",
    "",
    satir("İşlem", tur),
    satir("Yön", secici("yon", YON_ADI[k.tur], k.yon, (v) => void kurulumDegistir({ yon: v }))),
  );
  for (const [ad, metin] of PAY_ADI[k.tur]) {
    const g = el("input", { type: "number", min: "0", step: "0.5", "data-kurulum": ad, "data-odak": `kur-${ad}` });
    g.value = String(k[ad]);
    g.disabled = D.mesgul;
    g.addEventListener("change", () => {
      if (g.value === "") g.value = String(k[ad]);
      else void kurulumDegistir({ [ad]: Number(g.value) });
    });
    b.append(satir(metin, g));
  }
  const sifir = k.tur === "torna" ? "İş sıfırı: dönme ekseni, parçanın arka yüzü." : "İş sıfırı: parçanın sol ön alt köşesi.";
  b.append(el("p", { class: "p-aciklama" }, sifir));
  return b;
}

function takimBolumu(P: Plan): HTMLElement {
  const kutu = el("div", { class: "p-takimlar" });
  for (const t of P.takimlar) {
    const cb = el("input", { type: "checkbox", "data-takim": String(t.id), "data-odak": `takim-${t.id}` });
    cb.checked = t.acik;
    cb.disabled = D.mesgul;
    cb.addEventListener("change", () => void takimDegistir(t));
    const ad = `T${t.id} ${t.ad}`;
    kutu.append(el("label", { class: `p-takim${t.acik ? "" : " kapali"}`, title: ad }, cb, el("span", {}, ad)));
  }
  const b = bolum("Ne olurdu?", "takım ve seçenek", kutu);
  for (const [ad, metin] of Object.entries(SECENEK_ADI)) {
    if (!(ad in P.secenekler)) continue;
    const deger = P.secenekler[ad];
    const mantiksal = typeof deger === "boolean";
    const g = el("input", { type: mantiksal ? "checkbox" : "number", "data-secenek": ad, "data-odak": `sec-${ad}` });
    if (mantiksal) g.checked = deger;
    else {
      g.value = deger === null ? "" : String(deger);
      g.placeholder = ad === "alt_bosluk" ? "0" : "sınırsız";
    }
    g.disabled = D.mesgul;
    g.addEventListener("change", () => {
      const bos = ad === "alt_bosluk" ? 0 : null; // alt boşluğun "sınırsız"ı yok
      const yeni = mantiksal ? g.checked : g.value === "" ? bos : Number(g.value);
      void neOlurdu({ secenek: { [ad]: yeni } }, `${metin}: ${g.value || "sınırsız"}`);
    });
    b.append(el("label", { class: "p-secenek" }, el("span", {}, metin), g));
  }
  const kapali = P.takimlar.filter((t) => !t.acik).map((t) => t.id);
  if (kapali.length) {
    const s = dugme("Kapalı takımları geri aç", () => void neOlurdu({ takim_ac: kapali }, "Takımları geri aç"), { class: "p-sifirla" });
    s.disabled = D.mesgul;
    b.append(s);
  }
  if (D.fark) {
    const f = el("div", { class: "p-fark", role: "status", "data-testid": "plan-fark" }, el("b", {}, "Önceki plana göre"));
    for (const r of farkRozetleri(D.fark)) {
      f.append(el("span", { class: `rozet ${r.tur}`, "data-isaret": r.isaret, "data-testid": "fark-rozeti" }, r.metin));
    }
    b.append(f);
  }
  return b;
}

function eylemBolumu(P: Plan): HTMLElement {
  const kutu = el("div", { class: "p-eylem" });
  const dg = dugme(
    D.mesgul ? "Hesaplanıyor…" : P.dogrulama ? "Yeniden doğrula" : "Simülasyonla doğrula",
    () => void dogrula(),
    { class: P.dogrulama ? "" : "birincil", "data-odak": "dogrula", "data-testid": "plan-dogrula" },
  );
  kutu.append(dg);
  const hedef = P.tur === "torna" ? "Torna" : "Freze";
  for (const b of P.baglamalar) {
    kutu.append(
      dugme(`${hedef} ekranında aç: bağlama ${b.i + 1} (${b.wcs})`, () => void ac(b.i), {
        "data-odak": `ac-${b.i}`,
        "data-testid": "plan-ac",
        "data-bag": String(b.i),
      }),
    );
  }
  if (P.gcode.length) {
    const lehceler = LEHCELER[P.tur];
    if (!lehceler.some(([v]) => v === D.lehce)) D.lehce = lehceler[0][0];
    const program = P.gcode.length > 1 ? `: program ${Math.min(D.bag, P.gcode.length - 1) + 1}` : "";
    kutu.append(
      dugme(`G-code indir${program}${P.dogrulama?.ok ? "" : " (doğrulanmadı)"}`, () => void gcodeIndir(), {
        "data-odak": "indir",
        "data-testid": "plan-indir",
      }),
      el(
        "label",
        { class: "p-secenek" },
        el("span", {}, "Kontrol ünitesi"),
        secici("lehce", lehceler, D.lehce, (v) => { D.lehce = v; }),
      ),
    );
    if (P.tur === "freze") {
      // AT3: varsayılan GRBL derlemesinde M7 yok (sunucu reddeder); seçim GRBL'de M7'yi sunmaz
      const sogutmalar: [string, string][] = [["yok", "Yok"], ["M8", "M8 (sıvı)"]];
      if (D.lehce !== "grbl") sogutmalar.push(["M7", "M7 (sis)"]);
      else if (D.sogutma === "M7") D.sogutma = "M8";
      kutu.append(
        el(
          "label",
          { class: "p-secenek" },
          el("span", {}, "Soğutma"),
          secici("sogutma", sogutmalar, D.sogutma, (v) => { D.sogutma = v as Durum["sogutma"]; }),
        ),
      );
    }
    kutu.append(
      el("p", { class: "p-aciklama" }, "Takımlar ve kesme değerleri örnektir. Ekrandaki G-code freze için GRBL biçimindedir."),
    );
  }
  for (const d of kutu.querySelectorAll("button")) d.disabled = D.mesgul;
  return bolum("Sonraki adım", "", kutu);
}

function sekmelerCiz(K: Kabuk, P: Plan): void {
  const satir = P.gcode.reduce((n, g) => n + g.length, 0);
  const sorun = P.kontroller.filter((k) => k.durum !== "tamam").length;
  const sekme = (ad: Durum["sekme"], baslik: string, sayi: string) => {
    const b = dugme(baslik, () => { D.sekme = ad; ciz(); }, { role: "tab", "aria-selected": String(D.sekme === ad), "data-odak": `sekme-${ad}` });
    b.append(el("span", { class: "sayi" }, sayi));
    return b;
  };
  $("#sekmeler").replaceChildren(
    sekme("kanit", "Kanıtlar", sorun ? `${sorun} sorun` : "tamam"),
    sekme("gcode", "G-code", String(satir)),
  );
  if (D.sekme === "kanit") {
    K.kanitlar(P.kontroller);
    return;
  }
  const bolme = $("#bolme");
  D.bag = Math.min(D.bag, Math.max(P.gcode.length - 1, 0));
  bolme.replaceChildren();
  if (P.gcode.length > 1) {
    const bag = el("div", { class: "p-bag", role: "group", "aria-label": "Program" });
    P.gcode.forEach((_, i) => {
      const basili = { "aria-pressed": String(i === D.bag), "data-odak": `bag-${i}` };
      bag.append(dugme(`Program ${i + 1}`, () => { D.bag = i; ciz(); }, basili));
    });
    bolme.append(bag);
  }
  const gc = el("div", { class: "gc p-gc", "data-testid": "plan-gcode" });
  (P.gcode[D.bag] ?? []).forEach((s, i) => {
    const kod = el("span", {}, ...vurgula(s).map((j) => el("span", { class: `j-${j.tur}` }, j.metin)));
    gc.append(el("div", {}, el("span", { class: "n" }, String(i + 1)), kod));
  });
  bolme.append(gc);
}

function hudCiz(P: Plan): void {
  const oz = P.ozellikler.find((o) => o.adres === D.secili);
  $("#hudBaslik").replaceChildren(
    el("b", {}, oz ? ozellikAdi(oz.adres) : (D.ornekler.find((o) => o.ad === P.ad && o.kurulum)?.aciklama ?? P.ad)),
    el("span", {}, `${P.ad} · ${P.malzeme} · ${P.tur}`),
  );
  const lejant = el("div", { class: "lejant" });
  const kare = (r: string, ad: string) => {
    const i = el("span", { class: "kare-ornek" });
    i.style.background = r;
    lejant.append(i, ad);
  };
  for (const t of new Set(P.islemler.map((i) => i.kind))) kare(islemRengi(t), t.replaceAll("_", " "));
  if (P.planlanamayan.length) kare(HATA_RENGI, "planlanamadı");
  $("#hudKatman").replaceChildren(lejant);
  const kutu = (tur: string, baslik: string, metin: string) =>
    el("div", { class: `uyari-kutu ${tur}`, "data-testid": "plan-dogrulama" }, el("b", {}, baslik), metin);
  const hatali = P.kontroller.filter((k) => k.durum === "hata");
  const uyarili = P.kontroller.filter((k) => k.durum === "uyari");
  let durum: HTMLElement;
  if (P.dogrulama === null) {
    durum = kutu("", "Doğrulanmadı", "Simülasyon çalışmadan çarpışma ve çakma bilinmez.");
  } else if (hatali.length) {
    durum = kutu("hata", "Doğrulama hata buldu", hatali.map((k) => k.aciklama).join(" · "));
  } else if (uyarili.length) {
    durum = kutu("", "Çarpışma ve çakma yok", `Uyarı: ${uyarili.map((k) => k.baslik).join(", ")}`);
  } else durum = kutu("tamam", "Doğrulandı", "Çarpışma, çakma ve beklenmeyen kalan yok.");
  $("#hudUyari").replaceChildren(durum);
}

/** Alt şerit: işlemler sırayla, genişlik süreyle orantılı; tıklayınca işlediği özellik seçilir. */
function seritCiz(P: Plan): void {
  document.querySelector("#seritKap .p-serit")?.remove();
  const s = el("div", { class: "p-serit", role: "group", "aria-label": "İşlem sırası" });
  P.islemler.forEach((op, i) => {
    const oz = P.ozellikler.find((o) => o.islemler.includes(op.name));
    const secili = P.ozellikler.some((o) => o.adres === D.secili && o.islemler.includes(op.name));
    const b = dugme(op.kind.replaceAll("_", " "), () => oz && sec(oz.adres), {
      class: "p-klip",
      title: `${op.name} · ${sureYaz(op.sure)}`,
      "aria-pressed": String(secili),
      "data-odak": `klip-${i}`,
    });
    b.append(el("small", {}, `T${op.tool_id} · ${sureYaz(op.sure)}`));
    b.style.setProperty("--c", islemRengi(op.kind));
    b.style.setProperty("--s", String(op.sure));
    s.append(b);
  });
  $("#seritKap").append(s);
  $("#saat").textContent = `Kesme ${sureYaz(toplamSure(P))}`;
}

let sonOdak: string | null = null;

function ciz(): void {
  const { K, alan } = D;
  if (K === null || alan === null) return;
  // Paneller baştan kurulur: klavye odağı ve kaydırma yeri korunur.
  // Hesap sürerken girdiler kapalı olduğundan odak düşer; son odak iş bitince geri verilir.
  const etkin = document.activeElement as HTMLElement | null;
  if (etkin?.dataset.odak) sonOdak = etkin.dataset.odak;
  else if (etkin !== document.body) sonOdak = null;
  const muf = $("#mufettis");
  const yer = [alan.scrollTop, muf.scrollTop];
  alan.replaceChildren();
  solCiz(alan);
  Object.assign(K.kanca, { ad: D.ad, plan: D.plan, fark: D.fark, mesgul: D.mesgul, hata: D.hata, hazir: !D.mesgul });
  const P = D.plan;
  if (P !== null) {
    K.mufettis(el("div", {}, eylemBolumu(P), takimBolumu(P)));
    sekmelerCiz(K, P);
    hudCiz(P);
    seritCiz(P);
    const uyari = P.kontroller.filter((k) => k.durum !== "tamam").length;
    K.rozet(AD, uyari ? `${uyari} uyarı` : null);
    ozellikleriTazele(K, P);
  } else {
    // Plan yok: önceki parçanın takımları, G-code'u ve şeridi ekranda kalmasın
    K.mufettis(el("div", {}));
    for (const q of ["#sekmeler", "#bolme", "#hudBaslik", "#hudKatman", "#hudUyari"]) $(q).replaceChildren();
    document.querySelector("#seritKap .p-serit")?.remove();
    $("#saat").textContent = "";
    K.rozet(AD, null);
  }
  [alan.scrollTop, muf.scrollTop] = yer;
  if (sonOdak !== null) {
    document.querySelector<HTMLElement>(`[data-odak="${CSS.escape(sonOdak)}"]`)?.focus({ preventScroll: true });
  }
  if (!D.mesgul) sonOdak = null;
}

function ozellikleriTazele(K: Kabuk, P: Plan): void {
  const g = K.sahne.katman(AD);
  const eski = g.getObjectByName("ozellikler");
  if (!eski) return;
  g.remove(eski);
  temizle(eski as THREE.Group);
  ozellikCiz(g, P);
  K.sahne.ciz();
}

function sec(adres: string): void {
  D.secili = D.secili === adres ? null : adres;
  ciz();
}

function komutlar(): Komut[] {
  const K: Komut[] = [
    { kimlik: "plan.dogrula", baslik: "Planı doğrula", ekran: AD, calistir: () => dogrula() },
    {
      kimlik: "plan.rest",
      baslik: "Kalan malzeme işlemlerini aç / kapat",
      ekran: AD,
      calistir: () => neOlurdu({ secenek: { rest: !(D.plan?.secenekler.rest ?? true) } }, "Kalan malzeme"),
    },
  ];
  for (const o of D.ornekler.filter((x) => x.hazir)) {
    K.push({ kimlik: `plan.ornek.${o.ad}`, baslik: `Plan: ${o.aciklama}`, ekran: AD, calistir: () => istek(() => yukle(o.ad)) });
  }
  return K;
}

const ekran: EkranModulu = {
  ad: AD,
  baslik: "Plan",
  tus: "4",
  async ac(alan: HTMLElement, kabuk: Kabuk, secim?: string): Promise<void> {
    D.K = kabuk;
    D.alan = alan;
    D.mesgul = false;
    D.hata = null;
    // Planın oynatılacak zamanı yok: oynatma düğmesi yerine işlem şeridi durur.
    $("#oynat").hidden = true;
    $("#hiz").hidden = true;
    await listele();
    if (D.K !== kabuk) return;
    const istenen = new URLSearchParams(secim ?? "").get("ornek") ?? D.ad;
    const ilk = D.ornekler.find((o) => o.ad === istenen && o.hazir) ?? D.ornekler.find((o) => o.hazir);
    if (ilk?.kurulum) await istek(() => yukle(ilk.ad)); // hatası panelde: kurulum düzeltilebilir
    else if (ilk) await yukle(ilk.ad);
    else ciz();
  },
  kapat(): void {
    if (D.K) {
      temizle(D.K.sahne.katman(AD));
      D.K.sahne.katmanBirak(AD);
    }
    document.querySelector("#seritKap .p-serit")?.remove();
    $("#oynat").hidden = false;
    $("#hiz").hidden = false;
    D.alan?.replaceChildren();
    D.K = null;
    D.alan = null;
  },
  async tazele(): Promise<void> {
    if (!D.K || !D.ad) return;
    await listele();
    // Sıfırlama yüklenen parçaları siler: ilk örneğe dön
    const ad = D.ornekler.some((o) => o.ad === D.ad) ? D.ad : D.ornekler.find((o) => o.hazir)?.ad;
    if (ad) await istek(() => yukle(ad, ad === D.ad));
  },
  komutlar,
  sec,
};

export default ekran;
