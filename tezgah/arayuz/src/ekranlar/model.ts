// SPEC 26 — "Model" ekranı (A3 kaydı): eskiz katmanı, serbestlik haritası, çelişki kartı, ekstrüzyon,
// parametre tablosu ve geçmiş şeridi. Uçlar /api/ekran/model/ altındadır (SPEC 26 Ek A). Saf hesaplar ../eskiz.ts'te.
// Arayüz mühendislik sayısı hesaplamaz: çözüm, hacim ve ağ sunucudan gelir; burada yalnız imleç düzleme oturtulur.

import * as THREE from "three";
import { type Duzlem, isinDuzlemUv, type Nokta2, yakalamaOnerileri } from "../eskiz";
import { degisiklikBildir } from "../api";
import type { Kontrol, Nokta3 } from "../tipler";
import "./model.css";
import { DfmPaneli } from "./model_dfm";
import { OLCU_ADI, TUR_ADI, adimPaneli, el, olcuListesi, olcuTurleri } from "./model_adim";
import { OlcuTutamaklari } from "./model_surukle";
import type { EkranModulu, Kabuk, Komut } from "./tip";

const AD = "model";
const ON = `/api/ekran/${AD}/`;
const $ = <T extends HTMLElement = HTMLElement>(s: string) => document.querySelector<T>(s)!;
const SECIM_PX = 10; // ölçü aracında kenara tıklama eşiği
const NOKTA_PX = 9; // sürükleme için noktaya tıklama eşiği

// --------------------------------------------------------------------- sunucu biçimleri

type Arac = "cizgi" | "dikdortgen" | "daire" | "yay" | "olcu" | "sil" | "ekstruzyon" | "delik" | null;

export interface NoktaJ {
  x: number;
  y: number;
  fixed: boolean;
}
export type OgeJ =
  | { tur: "line"; p0: string; p1: string; construction: boolean }
  | { tur: "circle"; center: string; r: number; construction: boolean }
  | { tur: "arc"; center: string; start: string; end: string; construction: boolean };
export interface KisitJ {
  type: string;
  refs: string[];
  value: number | null;
  side: number;
  internal: boolean;
}
export interface EskizJ {
  sema: number;
  plane: Duzlem;
  points: Record<string, NoktaJ>;
  entities: Record<string, OgeJ>;
  constraints: KisitJ[];
}
interface Cozum {
  points: Record<string, Nokta2>;
  radii: Record<string, number>;
  sides: Record<string, number>;
  dof: number;
  freedom: Record<string, number>;
  redundant: number[];
}
export interface Adim {
  kimlik: string;
  tur: string;
  [k: string]: unknown;
}
export interface ModelJ {
  sema: number;
  ad: string;
  parametreler: Record<string, string | number>;
  adimlar: Adim[];
}
export interface AdimRaporu {
  kimlik: string;
  tur: string;
  hata: string | null;
  dof: number | null;
  dV: number | null;
}
export interface Rapor {
  adimlar: AdimRaporu[];
  kontroller: Kontrol[];
  hata: { kimlik: string; hata: string; celiski: number[] } | null;
}

class Hata extends Error {
  constructor(
    readonly durum: number,
    readonly detay: unknown,
  ) {
    super(typeof detay === "string" ? detay : ((detay as { hata?: string })?.hata ?? `HTTP ${durum}`));
  }
}

async function istek<T>(
  yontem: string,
  yol: string,
  govde?: unknown,
  iptal?: AbortSignal,
  basliklar: Record<string, string> = {},
): Promise<T> {
  const r = await fetch(ON + yol, {
    method: yontem,
    headers: govde === undefined ? basliklar : { "Content-Type": "application/json", ...basliklar },
    body: govde === undefined ? undefined : JSON.stringify(govde),
    signal: iptal,
  });
  if (!r.ok) {
    let detay: unknown = `${r.status} ${r.statusText}`;
    try {
      detay = (await r.json()).detail;
    } catch {
      /* gövde JSON değil */
    }
    throw new Hata(r.status, detay);
  }
  return (await r.json()) as T;
}

// --------------------------------------------------------------------- durum

interface Celiski {
  aday: EskizJ;
  olculer: Record<string, string>;
  kisitlar: number[];
  hata: string;
}

interface Surukle {
  nokta: string;
  taban: EskizJ;
  hedef: Nokta2 | null;
  ucta: AbortController | null;
}

/** Eskizin kendi geri al kaydı (proje geçmişine eskiz bitince tek kayıt girer). */
interface EskizAni {
  eskiz: EskizJ;
  olculer: Record<string, string>;
  cozum: Cozum | null;
  dof: number;
}

const S = {
  hazir: false,
  model: null as ModelJ | null,
  rapor: null as Rapor | null,
  hacim: null as number | null,
  k: 0,
  agBayt: 0,
  arac: null as Arac,
  // etkin eskiz
  eskiz: null as EskizJ | null,
  olculer: {} as Record<string, string>,
  duzlem: { tur: "XY", ofset: 0 } as Record<string, unknown>,
  cozum: null as Cozum | null,
  dof: 0,
  celiski: null as Celiski | null,
  cizgiBas: null as string | null,
  yayNoktalar: [] as string[],
  olcuOge: null as string | null,
  surukle: null as Surukle | null,
  geri: [] as EskizAni[],
  ileri: [] as EskizAni[],
  duzenlenen: null as string | null, // düzenlenen eskiz adımının kimliği; null: yeni eskiz
  yuzBekle: false, // "Yüzde eskiz": sıradaki tıklama bir yüz seçer
  yuzler: new Int32Array(0), // ağdaki üçgen → yüz sırası
  delikNoktalar: [] as string[],
  ofset: "0", // yeni eskiz düzleminin ofseti, mm
  mesaj: null as string | null,
  sira: Promise.resolve() as Promise<unknown>,
};

let K: Kabuk | null = null;
let alanSol: HTMLElement | null = null;
const temizlik: (() => void)[] = [];
let grup: THREE.Group | null = null;
const parcaG = new THREE.Group();
const eskizG = new THREE.Group();
let girdi: HTMLInputElement | null = null;
let tutamaklar: OlcuTutamaklari | null = null; // SPEC 62
let dfm: DfmPaneli | null = null;
let kutu: HTMLElement | null = null; // girdi, ek alanlar ve Uygula

function kabuk(): Kabuk {
  if (!K) throw new Error("model ekranı açık değil");
  return K;
}

function dinle<K2 extends keyof HTMLElementEventMap>(
  h: EventTarget,
  olay: K2 | string,
  f: (e: HTMLElementEventMap[K2]) => void,
  secenek?: AddEventListenerOptions,
): void {
  const g = f as EventListener;
  h.addEventListener(olay, g, secenek);
  temizlik.push(() => h.removeEventListener(olay, g, secenek));
}

/** İstekleri sıraya koyar: eskiz işlemleri birbirini ezmesin. */
function sirala<T>(f: () => Promise<T>): Promise<T> {
  const p = S.sira.then(f, f);
  S.sira = p.catch(() => undefined);
  return p;
}

function kopya<T>(x: T): T {
  return JSON.parse(JSON.stringify(x)) as T;
}

function hataYaz(e: unknown): void {
  if (e instanceof DOMException && e.name === "AbortError") return;
  S.mesaj = e instanceof Error ? e.message : String(e);
  console.warn("Model:", S.mesaj);
  panelleriCiz();
}

// --------------------------------------------------------------------- düzlem ve ekran

function duzlem(): Duzlem {
  return S.eskiz?.plane ?? { origin: [0, 0, 0], normal: [0, 0, 1], xdir: [1, 0, 0] };
}

function ydir(d: Duzlem): Nokta3 {
  const [n, x] = [d.normal, d.xdir];
  return [n[1] * x[2] - n[2] * x[1], n[2] * x[0] - n[0] * x[2], n[0] * x[1] - n[1] * x[0]];
}

function dunya(uv: Nokta2, d: Duzlem = duzlem()): THREE.Vector3 {
  const y = ydir(d);
  return new THREE.Vector3(
    d.origin[0] + uv[0] * d.xdir[0] + uv[1] * y[0],
    d.origin[1] + uv[0] * d.xdir[1] + uv[1] * y[1],
    d.origin[2] + uv[0] * d.xdir[2] + uv[1] * y[2],
  );
}

function tuval(): HTMLCanvasElement {
  return kabuk().sahne.renderer.domElement;
}

/** uv → sayfa (client) pikseli. */
function ekranPx(uv: Nokta2): Nokta2 {
  const kamera = kabuk().sahne.kamera;
  kamera.updateMatrixWorld();
  const p = dunya(uv).project(kamera);
  const r = tuval().getBoundingClientRect();
  return [r.left + ((p.x + 1) / 2) * r.width, r.top + ((1 - p.y) / 2) * r.height];
}

/** Sayfa pikseli → düzlem uv (imleç ışını, eskiz.ts). */
function pxUv(x: number, y: number): Nokta2 | null {
  const r = tuval().getBoundingClientRect();
  const ndc = new THREE.Vector2(((x - r.left) / r.width) * 2 - 1, -((y - r.top) / r.height) * 2 + 1);
  const ray = new THREE.Raycaster();
  const kamera = kabuk().sahne.kamera;
  kamera.updateMatrixWorld();
  ray.setFromCamera(ndc, kamera);
  const o = ray.ray.origin;
  const d = ray.ray.direction;
  return isinDuzlemUv([o.x, o.y, o.z], [d.x, d.y, d.z], duzlem());
}

function noktaUv(id: string): Nokta2 {
  const p = S.eskiz!.points[id];
  return [p.x, p.y];
}

/** Eskiz düzlemine dik, üstten bakış (kontrol kapalıyken çizim kayması yok). */
function eskizKamerasi(): void {
  const s = kabuk().sahne;
  const d = duzlem();
  const n = new THREE.Vector3(...d.normal);
  const y = new THREE.Vector3(...ydir(d));
  const b = new THREE.Box3().setFromObject(parcaG);
  if (S.eskiz && Object.keys(S.eskiz.entities).length)
    for (const p of Object.values(S.eskiz.points)) b.expandByPoint(dunya([p.x, p.y]));
  const hedef = b.isEmpty() ? dunya([0, 0]) : b.getCenter(new THREE.Vector3());
  hedef.addScaledVector(n, -n.dot(hedef.clone().sub(dunya([0, 0])))); // gövde merkezinin düzlemdeki izi
  const boy = Math.max(110, b.isEmpty() ? 0 : b.getSize(new THREE.Vector3()).length() * 1.3);
  const uzak = boy / (2 * Math.tan(THREE.MathUtils.degToRad(s.kamera.fov / 2)));
  s.kontrol.target.copy(hedef);
  s.kamera.position.copy(hedef).addScaledVector(n, uzak).addScaledVector(y, -uzak * 0.002);
  s.kontrol.update();
  s.ciz();
}

function parcayiCercevele(): void {
  const b = new THREE.Box3().setFromObject(parcaG);
  if (b.isEmpty()) return;
  const s = kabuk().sahne;
  const m = b.getCenter(new THREE.Vector3());
  const r = b.getSize(new THREE.Vector3()).length() * 2.1;
  s.kontrol.target.copy(m);
  s.kamera.position.set(m.x - r * 0.42, m.y - r * 0.72, m.z + r * 0.55);
  s.kontrol.update();
  s.ciz();
}

function kontrolAyarla(): void {
  if (!K) return;
  K.sahne.kontrol.enabled = S.eskiz === null;
}

// --------------------------------------------------------------------- 3B çizim

function agKur(veri: ArrayBuffer): void {
  const u32 = new Uint32Array(veri, 0, 3);
  const [n, m] = [u32[1], u32[2]];
  const yuvarla = (b: number) => b + ((8 - (b % 8)) % 8);
  let ofs = 16;
  const V = new Float32Array(veri.slice(ofs, ofs + n * 12));
  ofs += yuvarla(n * 12);
  const T = new Uint32Array(new Int32Array(veri.slice(ofs, ofs + m * 12)));
  ofs += yuvarla(m * 12);
  S.yuzler = new Int32Array(veri.slice(ofs, ofs + m * 4));
  parcaTemizle();
  const g = new THREE.BufferGeometry();
  g.setAttribute("position", new THREE.BufferAttribute(V, 3));
  g.setIndex(new THREE.BufferAttribute(T, 1));
  g.computeVertexNormals();
  const mat = new THREE.MeshStandardMaterial({
    color: 0x8fa3b8,
    metalness: 0.55,
    roughness: 0.38,
    polygonOffset: true,
    polygonOffsetFactor: 1,
    polygonOffsetUnits: 1,
  });
  const ag = new THREE.Mesh(g, mat);
  const kenar = new THREE.LineSegments(
    new THREE.EdgesGeometry(g, 25),
    new THREE.LineBasicMaterial({ color: 0x1b222b, transparent: true, opacity: 0.85 }),
  );
  parcaG.add(ag, kenar);
  S.agBayt = veri.byteLength;
}

function parcaTemizle(): void {
  for (const o of parcaG.children) {
    const m = o as THREE.Mesh;
    m.geometry?.dispose();
    (m.material as THREE.Material)?.dispose();
  }
  parcaG.clear();
  S.agBayt = 0;
}

const RENK = { tam: 0xe4e8ec, eksik: 0x5cb8dc, fazla: 0xe3604d, nokta: 0xd6a54e, yardimci: 0x5d6875 };

function eskizCiz(): void {
  for (const o of eskizG.children) {
    const m = o as THREE.Line;
    m.geometry?.dispose();
    (m.material as THREE.Material)?.dispose();
  }
  eskizG.clear();
  const sk = S.eskiz;
  if (!sk) {
    K?.sahne.ciz();
    return;
  }
  for (const [id, o] of Object.entries(sk.entities)) {
    const P = ogeNoktalari(o).map((uv) => dunya(uv));
    const cizgi = new THREE.Line(
      new THREE.BufferGeometry().setFromPoints(P),
      new THREE.LineBasicMaterial({ color: o.construction ? RENK.yardimci : RENK[durum(id)], depthTest: false }),
    );
    cizgi.renderOrder = 10;
    eskizG.add(cizgi);
  }
  const Pn = Object.values(sk.points).map((p) => dunya([p.x, p.y]));
  const nok = new THREE.Points(
    new THREE.BufferGeometry().setFromPoints(Pn),
    new THREE.PointsMaterial({ color: RENK.nokta, size: 7, sizeAttenuation: false, depthTest: false }),
  );
  nok.renderOrder = 11;
  eskizG.add(nok);
  K?.sahne.ciz();
}

function ogeNoktalari(o: OgeJ): Nokta2[] {
  if (o.tur === "line") return [noktaUv(o.p0), noktaUv(o.p1)];
  const c = noktaUv(o.center);
  let r: number;
  let a0 = 0;
  let a1 = 2 * Math.PI;
  if (o.tur === "circle") r = o.r;
  else {
    const s = noktaUv(o.start);
    const e = noktaUv(o.end);
    r = Math.hypot(s[0] - c[0], s[1] - c[1]);
    a0 = Math.atan2(s[1] - c[1], s[0] - c[0]);
    a1 = Math.atan2(e[1] - c[1], e[0] - c[0]);
    while (a1 <= a0) a1 += 2 * Math.PI;
  }
  const n = 64;
  return Array.from({ length: n + 1 }, (_, i) => {
    const a = a0 + ((a1 - a0) * i) / n;
    return [c[0] + r * Math.cos(a), c[1] + r * Math.sin(a)] as Nokta2;
  });
}

// --------------------------------------------------------------------- serbestlik

function durum(id: string): "tam" | "eksik" | "fazla" {
  const c = S.cozum;
  if (!c || !S.eskiz) return "eksik";
  for (const i of c.redundant) if (S.eskiz.constraints[i]?.refs.includes(id)) return "fazla";
  return (c.freedom[id] ?? 0) > 0 ? "eksik" : "tam";
}

/** Sunucu yanıtını eskize yazar (konum, yarıçap, dal). */
function uygula(sk: EskizJ, c: Cozum): void {
  for (const [k, p] of Object.entries(c.points)) {
    if (sk.points[k]) {
      sk.points[k].x = p[0];
      sk.points[k].y = p[1];
    }
  }
  for (const [k, r] of Object.entries(c.radii)) {
    const o = sk.entities[k];
    if (o && o.tur === "circle") o.r = r;
  }
  for (const [k, s] of Object.entries(c.sides)) {
    const ks = sk.constraints[Number(k)];
    if (ks) ks.side = s;
  }
}

function parametreler(): Record<string, string | number> {
  return S.model?.parametreler ?? {};
}

/** Aday eskizi çözer: 200 → eskiz olur; 422 çelişki → kart (eskiz değişmez). */
async function coz(aday: EskizJ, olculer: Record<string, string>): Promise<boolean> {
  try {
    const c = await istek<Cozum>("POST", "eskiz/coz", { eskiz: aday, olculer, parametreler: parametreler() });
    uygula(aday, c);
    aniYaz();
    S.eskiz = aday;
    S.olculer = olculer;
    S.cozum = c;
    S.dof = c.dof;
    S.celiski = null;
    S.mesaj = null;
    eskizCiz();
    panelleriCiz();
    return true;
  } catch (e) {
    if (e instanceof Hata && e.durum === 422 && typeof e.detay === "object" && e.detay !== null) {
      const d = e.detay as { hata: string; kisitlar: number[] };
      S.celiski = { aday, olculer, kisitlar: d.kisitlar ?? [], hata: d.hata };
      panelleriCiz();
      return false;
    }
    hataYaz(e);
    return false;
  }
}

// --------------------------------------------------------------------- eskiz düzenleme

function yeniKimlik(on: string, var_: Record<string, unknown>): string {
  let i = 1;
  while (`${on}${i}` in var_) i++;
  return `${on}${i}`;
}

function aniYaz(): void {
  if (!S.eskiz) return;
  S.geri.push({ eskiz: S.eskiz, olculer: S.olculer, cozum: S.cozum, dof: S.dof });
  S.ileri = [];
}

/** Çizilmekte olan eskizde bir adım geri / ileri; eskiz yoksa false (projenin geri alı çalışır). */
function eskizGeriAl(yon: "geri" | "ileri"): boolean {
  if (!S.eskiz) return false;
  const kaynak = yon === "geri" ? S.geri : S.ileri;
  const an = kaynak.pop();
  if (!an) {
    S.mesaj = yon === "geri" ? "Bu eskizde geri alınacak adım yok" : "Bu eskizde yinelenecek adım yok";
    panelleriCiz();
    return true;
  }
  (yon === "geri" ? S.ileri : S.geri).push({ eskiz: S.eskiz, olculer: S.olculer, cozum: S.cozum, dof: S.dof });
  Object.assign(S, an);
  S.celiski = null;
  S.mesaj = null;
  aracSec(S.arac); // yarım kalan çizgi / yay başlangıcı düşer
  panelleriCiz();
  return true;
}

/** Hiçbir öğenin ve kısıtın kullanmadığı serbest noktalar (yarım bırakılan çizimden kalır) silinir. */
function yetimleriSil(sk: EskizJ, korunan: string[] = []): void {
  const kullanilan = new Set([...korunan, ...sk.constraints.flatMap((c) => c.refs)]);
  for (const o of Object.values(sk.entities)) {
    if (o.tur === "line") [o.p0, o.p1].forEach((p) => kullanilan.add(p));
    else [o.center, ...(o.tur === "arc" ? [o.start, o.end] : [])].forEach((p) => kullanilan.add(p));
  }
  for (const [id, p] of Object.entries(sk.points)) if (!p.fixed && !kullanilan.has(id)) delete sk.points[id];
}

const DUZLEMLER: Record<string, Duzlem> = {
  XY: { origin: [0, 0, 0], normal: [0, 0, 1], xdir: [1, 0, 0] },
  XZ: { origin: [0, 0, 0], normal: [0, -1, 0], xdir: [1, 0, 0] },
  YZ: { origin: [0, 0, 0], normal: [1, 0, 0], xdir: [0, 1, 0] },
};

function anaDuzlemde(tur: string): void {
  const ofset = Number(S.ofset.replace(",", "."));
  if (S.ofset.trim() === "" || !Number.isFinite(ofset)) {
    S.mesaj = "Düzlem ofseti bir sayı olmalı";
    panelleriCiz();
    return;
  }
  const d = DUZLEMLER[tur];
  eskizBaslat({ ...d, origin: d.normal.map((n) => n * ofset) as Nokta3 }, { tur, ofset });
}

function eskizBaslat(d: Duzlem, duzlemAdim: Record<string, unknown>, arac: Arac = "cizgi"): void {
  S.eskiz = {
    sema: 1,
    plane: d,
    points: { o: { x: 0, y: 0, fixed: true } }, // uv orijininde sabit referans noktası
    entities: {},
    constraints: [],
  };
  S.olculer = {};
  S.duzlem = duzlemAdim;
  S.duzenlenen = null;
  eskizGirisi(arac);
}

function eskizGirisi(arac: Arac): void {
  S.cozum = null;
  S.dof = 0;
  S.celiski = null;
  S.mesaj = null;
  S.cizgiBas = null;
  S.geri = [];
  S.ileri = [];
  S.yuzBekle = false;
  aracSec(arac);
  eskizKamerasi();
  eskizCiz();
  panelleriCiz();
}

/** Tıklanan yüz: üçgenin yüz sırası ve değdiği dünya noktası. */
function yuzBul(px: Nokta2): { yuz: number; nokta: THREE.Vector3 } | null {
  const ag = parcaG.children[0];
  if (!ag) return null;
  const r = tuval().getBoundingClientRect();
  const ndc = new THREE.Vector2(((px[0] - r.left) / r.width) * 2 - 1, -((px[1] - r.top) / r.height) * 2 + 1);
  const ray = new THREE.Raycaster();
  ray.setFromCamera(ndc, kabuk().sahne.kamera);
  const v = ray.intersectObject(ag, false)[0];
  return v?.faceIndex == null ? null : { yuz: S.yuzler[v.faceIndex], nokta: v.point };
}

type SegJ = { tur: "dogru"; p0: Nokta2; p1: Nokta2 } | { tur: "yay" };

/** Düzlemsel yüzde eskiz: düz kenarlar sabit yardımcı çizgi olarak gelir (köşelerine yakalanır). */
async function yuzdeBaslat(px: Nokta2, arac: Arac): Promise<Nokta2 | null> {
  const v = yuzBul(px);
  if (!v) return null;
  const J = await istek<{ plane: Duzlem; outline: SegJ[][] }>("GET", `yuz/${v.yuz}?k=${S.k}`);
  // Başlangıç dünya orijininin yüzdeki izi: eskiz koordinatları parça koordinatlarıyla aynı okunur.
  const o = new THREE.Vector3(...J.plane.origin);
  const n = new THREE.Vector3(...J.plane.normal);
  const x = new THREE.Vector3(...J.plane.xdir);
  const y = new THREE.Vector3(...ydir(J.plane));
  const plane: Duzlem = { ...J.plane, origin: n.clone().multiplyScalar(o.dot(n)).toArray() as Nokta3 };
  const [du, dv] = [o.dot(x), o.dot(y)];
  eskizBaslat(plane, { tur: "yuz", adim: S.model!.adimlar[S.k - 1]?.kimlik ?? "", yuz: v.yuz, plane }, arac);
  const sk = S.eskiz!;
  const nokta = (p: Nokta2): string => {
    const [u, w] = [p[0] + du, p[1] + dv];
    const var_ = Object.entries(sk.points).find(([, q]) => Math.hypot(q.x - u, q.y - w) < 1e-7);
    if (var_) return var_[0];
    const id = yeniKimlik("k", sk.points);
    sk.points[id] = { x: u, y: w, fixed: true };
    return id;
  };
  for (const s of J.outline.flat()) {
    if (s.tur !== "dogru") continue;
    const [p0, p1] = [nokta(s.p0), nokta(s.p1)];
    if (p0 !== p1) sk.entities[yeniKimlik("kenar", sk.entities)] = { tur: "line", p0, p1, construction: true };
  }
  eskizCiz();
  panelleriCiz();
  return [v.nokta.dot(x), v.nokta.dot(y)];
}

/** Var olan eskiz adımını düzenlemeye açar. */
async function eskizDuzenle(i: number): Promise<void> {
  const a = S.model!.adimlar[i];
  await gecmiseGit(i);
  const sk = kopya(a.eskiz as EskizJ);
  S.duzlem = a.duzlem as Record<string, unknown>;
  const d = DUZLEMLER[S.duzlem.tur as string];
  const ofset = ofsetDegeri(S.duzlem.ofset);
  if (d && ofset !== null) sk.plane = { ...d, origin: d.normal.map((n) => n * ofset) as Nokta3 };
  S.eskiz = sk;
  S.olculer = Object.fromEntries(Object.entries((a.olculer as Record<string, unknown>) ?? {}).map(([k, v]) => [k, String(v)]));
  S.duzenlenen = a.kimlik;
  eskizGirisi(null);
  await coz(kopya(sk), { ...S.olculer });
  S.geri = []; // açılıştaki çözüm geri alınacak adım değil
  panelleriCiz();
}

/** Yalnız görünüm için: sayı ya da tek parametre adı; daha karmaşık ifadede saklanan düzlem kullanılır. */
function ofsetDegeri(o: unknown): number | null {
  const m = /^=\s*([A-Za-z_]\w*)$/.exec(String(o ?? 0));
  const v = Number(m ? parametreler()[m[1]] : (o ?? 0));
  return Number.isFinite(v) ? v : null;
}

function eskizBitir(): void {
  S.eskiz = null;
  S.duzenlenen = null;
  S.geri = [];
  S.ileri = [];
  S.cozum = null;
  S.celiski = null;
  S.cizgiBas = null;
  aracSec(null);
  eskizCiz();
  parcayiCercevele();
  panelleriCiz();
}

function uclar(haric?: string): { kimlik: string; px: Nokta2 }[] {
  return Object.keys(S.eskiz!.points)
    .filter((k) => k !== haric)
    .map((k) => ({ kimlik: k, px: ekranPx(noktaUv(k)) }));
}

/** Tıklanan yer: yakalanan nokta ya da yeni nokta (aday eskize eklenir). */
function noktaAl(aday: EskizJ, px: Nokta2, bas?: string): { id: string; oneriler: ReturnType<typeof yakalamaOnerileri> } | null {
  const basPx = bas ? ekranPx(noktaUv(bas)) : px;
  const oneriler = yakalamaOnerileri(basPx, px, uclar(bas));
  const cak = oneriler.find((o) => o.tur === "cakisik");
  if (cak?.kimlik) return { id: cak.kimlik, oneriler };
  const uv = pxUv(px[0], px[1]);
  if (!uv) return null;
  const id = yeniKimlik("p", aday.points);
  aday.points[id] = { x: uv[0], y: uv[1], fixed: false };
  return { id, oneriler };
}

function kisit(type: string, refs: string[], value: number | null = null): KisitJ {
  return { type, refs, value, side: 0, internal: false };
}

async function cizgiTik(px: Nokta2): Promise<void> {
  const aday = kopya(S.eskiz!);
  const bas = S.cizgiBas;
  const n = noktaAl(aday, px, bas ?? undefined);
  if (!n) return;
  if (bas === null) {
    S.eskiz = aday;
    S.cizgiBas = n.id;
    eskizCiz();
    return;
  }
  if (n.id === bas) return;
  const id = yeniKimlik("c", aday.entities);
  aday.entities[id] = { tur: "line", p0: bas, p1: n.id, construction: false };
  for (const o of n.oneriler) {
    if (o.tur === "yatay") aday.constraints.push(kisit("horizontal", [id]));
    if (o.tur === "dikey") aday.constraints.push(kisit("vertical", [id]));
  }
  const kapandi = n.oneriler.some((o) => o.tur === "cakisik");
  if (await coz(aday, { ...S.olculer })) S.cizgiBas = kapandi ? null : n.id;
}

/** İki köşeden dikdörtgen: dört çizgi, yatay / dikey kısıtlarla. */
async function dikdortgenTik(px: Nokta2): Promise<void> {
  const aday = kopya(S.eskiz!);
  const bas = S.cizgiBas;
  const n = noktaAl(aday, px);
  if (!n) return;
  if (bas === null) {
    S.eskiz = aday;
    S.cizgiBas = n.id;
    eskizCiz();
    return;
  }
  const [a, c] = [aday.points[bas], aday.points[n.id]];
  if (n.id === bas || a.x === c.x || a.y === c.y) return;
  const yeni = (x: number, y: number) => {
    const id = yeniKimlik("p", aday.points);
    aday.points[id] = { x, y, fixed: false };
    return id;
  };
  const [b, d] = [yeni(c.x, a.y), yeni(a.x, c.y)];
  [[bas, b], [b, n.id], [n.id, d], [d, bas]].forEach(([p0, p1], i) => {
    const id = yeniKimlik("c", aday.entities);
    aday.entities[id] = { tur: "line", p0, p1, construction: false };
    aday.constraints.push(kisit(i % 2 ? "vertical" : "horizontal", [id]));
  });
  if (await coz(aday, { ...S.olculer })) S.cizgiBas = null;
}

/** Öğeyi, ona bağlı kısıtları ve boşta kalan noktaları siler. */
async function ogeSil(id: string): Promise<void> {
  const aday = kopya(S.eskiz!);
  delete aday.entities[id];
  const olculer: Record<string, string> = {};
  const kalan: KisitJ[] = [];
  aday.constraints.forEach((c, i) => {
    if (c.refs.includes(id)) return;
    if (S.olculer[String(i)] !== undefined) olculer[String(kalan.length)] = S.olculer[String(i)];
    kalan.push(c);
  });
  aday.constraints = kalan;
  yetimleriSil(aday);
  await coz(aday, olculer);
}

async function daireTik(px: Nokta2): Promise<void> {
  const aday = kopya(S.eskiz!);
  if (S.cizgiBas === null) {
    const n = noktaAl(aday, px);
    if (!n) return;
    S.eskiz = aday;
    S.cizgiBas = n.id;
    eskizCiz();
    return;
  }
  const uv = pxUv(px[0], px[1]);
  if (!uv) return;
  const c = noktaUv(S.cizgiBas);
  const r = Math.hypot(uv[0] - c[0], uv[1] - c[1]); // başlangıç tahmini; çözücü ölçüyle düzeltir
  if (r <= 0) return;
  aday.entities[yeniKimlik("o", aday.entities)] = { tur: "circle", center: S.cizgiBas, r, construction: false };
  if (await coz(aday, { ...S.olculer })) S.cizgiBas = null;
}

async function yayTik(px: Nokta2): Promise<void> {
  const aday = kopya(S.eskiz!);
  const n = noktaAl(aday, px);
  if (!n) return;
  S.yayNoktalar.push(n.id);
  if (S.yayNoktalar.length < 3) {
    S.eskiz = aday;
    eskizCiz();
    return;
  }
  const [c, s, e] = S.yayNoktalar;
  S.yayNoktalar = [];
  const id = yeniKimlik("y", aday.entities);
  aday.entities[id] = { tur: "arc", center: c, start: s, end: e, construction: false };
  await coz(aday, { ...S.olculer });
}

function kenaraUzaklik(p: Nokta2, a: Nokta2, b: Nokta2): number {
  const [dx, dy] = [b[0] - a[0], b[1] - a[1]];
  const L = dx * dx + dy * dy;
  const t = L > 0 ? Math.max(0, Math.min(1, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / L)) : 0;
  return Math.hypot(p[0] - a[0] - t * dx, p[1] - a[1] - t * dy);
}

function ogeBul(px: Nokta2): string | null {
  let en: { id: string; d: number } | null = null;
  for (const [id, o] of Object.entries(S.eskiz!.entities)) {
    if (o.construction) continue; // yüzün sabit kenarları seçilmez
    const P = ogeNoktalari(o).map(ekranPx);
    for (let i = 0; i + 1 < P.length; i++) {
      const d = kenaraUzaklik(px, P[i], P[i + 1]);
      if (d <= SECIM_PX && (!en || d < en.d)) en = { id, d };
    }
  }
  return en?.id ?? null;
}

function girdiGoster(px: Nokta2 | null, ipucu: string, deger = "", ek: HTMLElement[] = []): void {
  const g = girdi!;
  const kap = kutu!;
  const r = $("#sahneKap").getBoundingClientRect();
  const [x, y] = px ?? [r.left + r.width / 2, r.top + r.height / 2];
  kap.querySelector(".m-kutu-baslik")!.textContent = ipucu;
  kap.querySelector(".m-kutu-ek")!.replaceChildren(...ek);
  g.setAttribute("aria-label", ipucu);
  g.value = deger;
  g.hidden = false;
  kap.hidden = false;
  kap.style.left = `${Math.min(Math.max(x - r.left + 14, 8), Math.max(r.width - kap.offsetWidth - 8, 8))}px`;
  kap.style.top = `${Math.min(Math.max(y - r.top + 14, 8), Math.max(r.height - kap.offsetHeight - 8, 8))}px`;
  g.focus();
  g.select();
}

function girdiGizle(): void {
  if (!girdi || !kutu || kutu.hidden) return;
  girdi.blur();
  girdi.hidden = true;
  kutu.hidden = true;
}

function olcuTik(px: Nokta2): void {
  const id = ogeBul(px);
  if (!id) return;
  S.olcuOge = id;
  const o = S.eskiz!.entities[id];
  const i = olcuBul(id);
  const deger = i < 0 ? "" : (S.olculer[String(i)] ?? String(S.eskiz!.constraints[i].value ?? ""));
  girdiGoster(px, i < 0 ? (o.tur === "line" ? "Boy" : "Çap") : OLCU_ADI[S.eskiz!.constraints[i].type], deger);
}

/** Öğenin var olan boy / yarıçap / çap ölçüsünün sırası; yoksa −1. */
function olcuBul(id: string): number {
  return S.eskiz!.constraints.findIndex((c) => ["length", "radius", "diameter"].includes(c.type) && c.refs[0] === id);
}

async function olcuUygula(id: string, metin: string): Promise<void> {
  if (!S.eskiz?.entities[id]) return;
  const var_ = olcuBul(id);
  if (var_ >= 0) return olcuYaz(var_, metin);
  const aday = kopya(S.eskiz);
  const o = aday.entities[id];
  aday.constraints.push(kisit(o.tur === "line" ? "length" : "diameter", [id], 1)); // değer olculer'den
  const olculer = { ...S.olculer, [String(aday.constraints.length - 1)]: metin };
  await coz(aday, olculer);
}

async function olcuYaz(i: number, metin: string): Promise<void> {
  await coz(kopya(S.eskiz!), { ...S.olculer, [String(i)]: metin });
}

/** Çelişki kartında bir kısıt kaldırılır; ölçü sıraları kayar. */
async function kisitKaldir(i: number): Promise<void> {
  const c = S.celiski;
  if (!c) return;
  const aday = kopya(c.aday);
  aday.constraints.splice(i, 1);
  const olculer: Record<string, string> = {};
  for (const [k, v] of Object.entries(c.olculer)) {
    const j = Number(k);
    if (j < i) olculer[k] = v;
    else if (j > i) olculer[String(j - 1)] = v;
  }
  await coz(aday, olculer);
}

// --------------------------------------------------------------------- sürükleme

function noktaBul(px: Nokta2): string | null {
  let en: { id: string; d: number } | null = null;
  for (const [id, p] of Object.entries(S.eskiz!.points)) {
    if (p.fixed) continue;
    const q = ekranPx([p.x, p.y]);
    const d = Math.hypot(q[0] - px[0], q[1] - px[1]);
    if (d <= NOKTA_PX && (!en || d < en.d)) en = { id, d };
  }
  return en?.id ?? null;
}

async function surukleGonder(s: Surukle, son: boolean): Promise<void> {
  if (!s.hedef) return;
  const hedef = s.hedef;
  s.hedef = null;
  const iptal = new AbortController();
  s.ucta = iptal;
  try {
    const c = await istek<Cozum>(
      "POST",
      "eskiz/surukle",
      { eskiz: s.taban, nokta: s.nokta, hedef, olculer: S.olculer, parametreler: parametreler() },
      iptal.signal,
    );
    if (S.surukle !== s && !son) return;
    const sk = kopya(s.taban);
    uygula(sk, c);
    if (son) {
      S.geri.push({ eskiz: s.taban, olculer: S.olculer, cozum: S.cozum, dof: S.dof });
      S.ileri = [];
    }
    S.eskiz = sk;
    S.cozum = c;
    S.dof = c.dof;
    eskizCiz();
    if (son) panelleriCiz();
  } catch (e) {
    hataYaz(e);
  } finally {
    if (s.ucta === iptal) s.ucta = null;
  }
  if (!son && S.surukle === s && s.hedef) void surukleGonder(s, false);
}

// --------------------------------------------------------------------- model, geçmiş, ekstrüzyon

/**
 * Modeli kaydeder (projede tek geri al kaydı, adı `etiket`). Çalışan bir modeli kurulamaz hale getiren
 * değişiklik sunucuda reddedilir: model ve eskiz olduğu gibi kalır, nedeni yazılır.
 */
async function modelYaz(m: ModelJ, etiket: string, k: number | (() => number) = m.adimlar.length): Promise<void> {
  const basliklar: Record<string, string> = { "X-Tezgah-Etiket": encodeURIComponent(`Model: ${etiket}`) };
  if (S.rapor?.hata === null) basliklar["X-Tezgah-Kati"] = "1";
  const J = await istek<{ rapor: Rapor; hacim: number | null }>("PUT", "", m, undefined, basliklar);
  degisiklikBildir(`Model: ${etiket}`);
  await goster(m, J, typeof k === "number" ? k : k());
}

async function goster(m: ModelJ, J: { rapor: Rapor; hacim: number | null }, k = m.adimlar.length): Promise<void> {
  S.model = m;
  S.rapor = J.rapor;
  S.hacim = J.hacim;
  S.k = Math.min(k, m.adimlar.length);
  S.mesaj = null;
  tutamaklar?.bosalt();
  await agYukle();
  await tutamakYukle();
  panelleriCiz();
  void dfm?.degisti(S.hacim !== null);
}

/** SPEC 62: seçili adımın sahnedeki ölçü tutamakları. Alınamaması modeli göstermeyi engellemez. */
async function tutamakYukle(): Promise<void> {
  const kurulur = S.rapor !== null && S.rapor.adimlar.length >= S.k && S.rapor.adimlar.slice(0, S.k).every((a) => a.hata === null);
  await tutamaklar?.yukle(S.model!.ad, S.k, kurulur).catch(hataYaz);
}

/** Sunucudaki modeli ekrana getirir; projeyi değiştirmez. */
async function modelCek(k?: number): Promise<void> {
  const [m, J] = await Promise.all([
    istek<ModelJ>("GET", ""),
    istek<{ rapor: Rapor; hacim: number | null }>("GET", "rapor"),
  ]);
  if (K) await goster(m, J, k);
}

/** İlk k adımda katı var mı (yalnız eskizse ağ istenmez). */
function katiVar(k: number): boolean {
  const m = S.model!;
  const r = S.rapor;
  return m.adimlar.slice(0, k).some((a, i) => a.tur === "ekstruzyon" && !(r && r.adimlar[i]?.hata));
}

async function agYukle(gecerli: () => boolean = () => true): Promise<void> {
  if (!S.model) return;
  if (!katiVar(S.k)) {
    parcaTemizle();
    K?.sahne.ciz();
    return;
  }
  const k = S.k;
  const y = await fetch(`${ON}ag?k=${k}`);
  if (!y.ok) throw new Hata(y.status, (await y.json().catch(() => ({}))).detail ?? `${y.status}`);
  const veri = await y.arrayBuffer();
  if (k !== S.k || !gecerli()) return; // bu arada geçmişte başka yere gidildi
  if (!K) return;
  agKur(veri);
  K.sahne.ciz();
}

async function gecmiseGit(k: number): Promise<void> {
  if (!S.model) return;
  S.k = Math.max(0, Math.min(S.model.adimlar.length, k));
  tutamaklar?.bosalt();
  panelleriCiz();
  await agYukle();
  await tutamakYukle();
}

/** Etkin eskizi adım listesine koyar (yeniyse geçmişteki konuma ekler, düzenleniyorsa yerine yazar). */
function eskizliAdimlar(): { adimlar: Adim[]; eskizId: string; konum: number } | null {
  const m = S.model!;
  if (!S.eskiz) {
    const son = m.adimlar[S.k - 1]; // seçili adım henüz kullanılmamış eskizse o
    return son?.tur === "eskiz" ? { adimlar: [...m.adimlar], eskizId: son.kimlik, konum: S.k } : null;
  }
  const sk = kopya(S.eskiz);
  yetimleriSil(sk, S.delikNoktalar);
  if (S.duzenlenen !== null) {
    const i = m.adimlar.findIndex((a) => a.kimlik === S.duzenlenen);
    const adimlar = m.adimlar.map((a, j) => (j === i ? { ...a, eskiz: sk, olculer: S.olculer } : a));
    return { adimlar, eskizId: S.duzenlenen, konum: i + 1 };
  }
  const eskizId = adimKimligi("eskiz");
  const adim: Adim = { kimlik: eskizId, tur: "eskiz", duzlem: S.duzlem, eskiz: sk, olculer: S.olculer };
  return { adimlar: [...m.adimlar.slice(0, S.k), adim, ...m.adimlar.slice(S.k)], eskizId, konum: S.k + 1 };
}

function adimKimligi(on: string): string {
  return yeniKimlik(on, Object.fromEntries(S.model!.adimlar.map((a) => [a.kimlik, 1])));
}

/** Eskizi (varsa) ve ondan doğan adımı ekler; sunucu reddederse eskiz açık kalır. */
async function adimEkle(adim: (eskizId: string) => Adim, etiket: string): Promise<void> {
  const e = eskizliAdimlar();
  if (!e) {
    S.mesaj = "Önce bir eskiz çizin ya da geçmişten bir eskiz seçin";
    panelleriCiz();
    return;
  }
  const adimlar = [...e.adimlar.slice(0, e.konum), adim(e.eskizId), ...e.adimlar.slice(e.konum)];
  const eskizVardi = S.eskiz !== null;
  await modelYaz({ ...S.model!, adimlar }, etiket, e.konum + 1);
  if (eskizVardi) eskizBitir();
}

interface EkstruzyonSecimi {
  islem: string;
  yon: string;
  bitis: string;
}

async function ekstruzyonUygula(metin: string, secim: EkstruzyonSecimi): Promise<void> {
  const eksi = metin.trim().startsWith("-"); // "-5": kesim
  const katili = katiVar(S.k);
  const islem = !katili ? "yeni" : eksi ? "kes" : secim.islem;
  await adimEkle(
    (eskiz) => ({
      kimlik: adimKimligi(islem === "kes" ? "kesim" : "govde"),
      tur: "ekstruzyon",
      eskiz,
      bolgeler: "hepsi",
      mesafe: (eksi ? metin.trim().slice(1) : metin.trim()) || "1",
      yon: secim.yon,
      islem,
      bitis: islem === "kes" ? secim.bitis : "mesafe",
    }),
    islem === "kes" ? "kesim" : "ekstrüzyon",
  );
}

async function delikUygula(cap: string, derinlik: string, noktalar: string[]): Promise<void> {
  if (!noktalar.length) return;
  S.delikNoktalar = noktalar;
  try {
    await adimEkle(
    (eskiz) => ({
      kimlik: adimKimligi("delik"),
      tur: "delik",
      eskiz,
      noktalar,
      cesit: "duz",
      d: cap,
      derinlik: derinlik.trim() || null,
    }),
      `delik Ø${cap}`,
    );
  } catch (e) {
    aracSec(null); // reddedilen deliğin merkezleri eskizde kalmasın
    throw e;
  }
  S.delikNoktalar = [];
}

/** Eskizi katı işlemi olmadan geçmişe yazar. */
async function eskizKaydet(): Promise<void> {
  const e = eskizliAdimlar();
  if (!e || !S.eskiz) return;
  const duzenleme = S.duzenlenen !== null;
  await modelYaz({ ...S.model!, adimlar: e.adimlar }, duzenleme ? `${e.eskizId} düzenlendi` : "eskiz", duzenleme ? undefined : e.konum);
  eskizBitir();
}

async function adimDegistir(i: number, a: Adim): Promise<void> {
  const m = S.model!;
  await modelYaz({ ...m, adimlar: m.adimlar.map((x, j) => (j === i ? a : x)) }, `${a.kimlik} değişti`, S.k);
}

/** Adımı ve (eskizse) ona dayanan adımları siler. */
async function adimSil(i: number): Promise<void> {
  const m = S.model!;
  const kimlik = m.adimlar[i].kimlik;
  const adimlar = m.adimlar.filter((a, j) => j !== i && a.eskiz !== kimlik);
  await modelYaz({ ...m, adimlar }, `${kimlik} silindi`);
}

async function parametreYaz(ad: string, deger: string | null): Promise<void> {
  const m = S.model;
  if (!m) return;
  const P = { ...m.parametreler };
  if (deger === null) delete P[ad];
  else P[ad] = deger;
  await modelYaz({ ...m, parametreler: P }, deger === null ? `${ad} silindi` : `${ad} = ${deger}`, S.k);
}

async function bosModel(): Promise<void> {
  if (S.eskiz) eskizBitir();
  await modelYaz({ sema: 1, ad: "yeni-parca", parametreler: {}, adimlar: [] }, "boş model");
  eskizKamerasi();
}

async function tezgahaGonder(): Promise<void> {
  const J = await kabuk().api.postJson<{ ad: string }>("tezgaha-gonder", {}, "Model: Tezgah'a gönder");
  kabuk().git(`#/freze?is=${encodeURIComponent(J.ad)}`);
}

// --------------------------------------------------------------------- araçlar ve olaylar

const ARAC_TUSLARI: Record<string, Exclude<Arac, null>> = {
  l: "cizgi",
  r: "dikdortgen",
  c: "daire",
  a: "yay",
  d: "olcu",
  x: "sil",
  e: "ekstruzyon",
  h: "delik",
};
/** Yalnız eskiz açıkken işe yarayan araçlar. */
const ESKIZ_ARACLARI = new Set<Arac>(["cizgi", "dikdortgen", "daire", "yay", "olcu", "sil"]);

const ARAC_IPUCU: Record<Exclude<Arac, null>, string> = {
  cizgi: "Başlangıcı ve uçları tıklayın; ilk noktaya dönünce kapanır",
  dikdortgen: "Karşılıklı iki köşeyi tıklayın",
  daire: "Merkezi, sonra çemberi tıklayın",
  yay: "Merkez, başlangıç, bitiş (saat yönünün tersine)",
  olcu: "Ölçülecek çizgiyi ya da daireyi tıklayın",
  sil: "Silinecek öğeyi tıklayın",
  ekstruzyon: "Eskizi katıya çevirin ya da gövdeden kesin",
  delik: "Delik merkezlerini tıklayın",
};

const ARAC_ADI: Record<Exclude<Arac, null>, string> = {
  cizgi: "Çizgi (L)",
  dikdortgen: "Dikdörtgen (R)",
  daire: "Daire (C)",
  yay: "Yay (A)",
  olcu: "Ölçü (D)",
  sil: "Öğe sil (X)",
  ekstruzyon: "Ekstrüzyon (E)",
  delik: "Delik (H)",
};

/** `koru`: kutudaki değerler uygulanıyor, seçilen delik merkezleri silinmez. */
function aracSec(a: Arac, koru = false): void {
  if (!koru) for (const id of S.delikNoktalar) delete S.eskiz?.points[id];
  S.arac = a;
  S.cizgiBas = null;
  S.yayNoktalar = [];
  S.olcuOge = null;
  S.delikNoktalar = [];
  S.yuzBekle = false;
  if (S.eskiz) yetimleriSil(S.eskiz);
  girdiGizle();
  if (a === "ekstruzyon" && (S.eskiz || S.model?.adimlar[S.k - 1]?.tur === "eskiz")) ekstruzyonKutusu();
  kontrolAyarla();
  if (K) {
    tuval().style.cursor = a === null ? "" : "crosshair";
    eskizCiz();
    araclariCiz();
    hudCiz();
  }
}

/** Etiketli açılır liste; `ad` alanı kutuUygula'da okunur. */
function secenekli(etiket: string, ad: string, secenekler: [string, string][]): HTMLLabelElement {
  const l = el("label", "m-alan");
  const s = el("select");
  s.name = ad;
  for (const [v, m] of secenekler) {
    const o = el("option", undefined, m);
    o.value = v;
    s.append(o);
  }
  l.append(el("span", undefined, etiket), s);
  return l;
}

function ekstruzyonKutusu(): void {
  const ek: HTMLElement[] = [];
  if (katiVar(S.k)) {
    const islem = secenekli("İşlem", "islem", [["ekle", "Gövdeye ekle"], ["kes", "Gövdeden kes"]]);
    const bitis = secenekli("Bitiş", "bitis", [["mesafe", "Mesafe kadar"], ["boydan_boya", "Boydan boya"]]);
    const yon = secenekli("Yön", "yon", [["ileri", "İleri"], ["geri", "Geri"], ["simetrik", "İki yana eşit"]]);
    const uyumla = () => {
      const kes = islem.querySelector("select")!.value === "kes";
      bitis.hidden = !kes;
      const simetrik = yon.querySelector<HTMLOptionElement>('option[value="simetrik"]')!;
      simetrik.disabled = kes; // kesimde simetrik yön yok
      if (kes && simetrik.selected) yon.querySelector("select")!.value = "ileri";
      girdi!.disabled = kes && bitis.querySelector("select")!.value === "boydan_boya";
    };
    islem.addEventListener("change", uyumla);
    bitis.addEventListener("change", uyumla);
    ek.push(islem, bitis, yon);
    girdiGoster(null, "Mesafe", "", ek);
    uyumla();
    return;
  }
  ek.push(secenekli("Yön", "yon", [["ileri", "İleri"], ["geri", "Geri"], ["simetrik", "İki yana eşit"]]));
  girdiGoster(null, "Mesafe", "", ek);
}

/** Delik kutusu: çap (girdi), derinlik ve merkezlerin koordinatları. */
function delikKutusu(px: Nokta2 | null): void {
  const eski = kutu!.hidden ? null : { cap: girdi!.value, derinlik: kutuAlani("derinlik") };
  const derin = el("label", "m-alan");
  const g = el("input");
  g.name = "derinlik";
  g.placeholder = "boydan boya";
  g.value = eski?.derinlik ?? "";
  derin.append(el("span", undefined, "Derinlik"), g);
  const merkezler = S.delikNoktalar.map((id, i) => {
    const satir = el("div", "m-alan");
    satir.append(el("span", undefined, `Merkez ${i + 1}`));
    for (const eksen of ["x", "y"] as const) {
      const c = el("input");
      c.type = "number";
      c.step = "any";
      c.value = String(Number(S.eskiz!.points[id][eksen].toFixed(3)));
      c.setAttribute("aria-label", `Merkez ${i + 1} ${eksen}`);
      c.addEventListener("input", () => {
        if (!Number.isFinite(c.valueAsNumber)) return;
        S.eskiz!.points[id][eksen] = c.valueAsNumber;
        eskizCiz();
      });
      satir.append(c);
    }
    return satir;
  });
  girdiGoster(px, "Çap", eski?.cap ?? "", [derin, ...merkezler]);
}

function kutuAlani(ad: string): string {
  return kutu?.querySelector<HTMLInputElement | HTMLSelectElement>(`[name="${ad}"]`)?.value ?? "";
}

async function delikTik(px: Nokta2): Promise<void> {
  let uv: Nokta2 | null;
  if (!S.eskiz) {
    uv = await yuzdeBaslat(px, "delik");
    if (!uv) return;
  } else uv = pxUv(px[0], px[1]);
  if (!uv) return;
  const sk = S.eskiz!;
  const cak = uclar().find((u) => Math.hypot(u.px[0] - px[0], u.px[1] - px[1]) <= NOKTA_PX && S.delikNoktalar.includes(u.kimlik));
  if (cak) {
    // seçili merkeze yeniden tıklamak onu kaldırır
    S.delikNoktalar = S.delikNoktalar.filter((k) => k !== cak.kimlik);
    delete sk.points[cak.kimlik];
  } else {
    const id = yeniKimlik("d", sk.points);
    sk.points[id] = { x: Number(uv[0].toFixed(3)), y: Number(uv[1].toFixed(3)), fixed: true };
    S.delikNoktalar.push(id);
  }
  eskizCiz();
  if (S.delikNoktalar.length) delikKutusu(ekranPx(uv));
  else girdiGizle();
}

function tus(e: KeyboardEvent): void {
  const hedef = e.target as HTMLElement;
  const yaziyor = hedef.matches?.("input, textarea, select") || hedef.isContentEditable;
  if (e.ctrlKey || e.metaKey || e.altKey || yaziyor) return;
  if (e.key === "Escape") {
    if (S.arac !== null || S.yuzBekle) aracSec(null);
    else if (S.celiski) {
      S.celiski = null;
      panelleriCiz();
    }
    return;
  }
  const a = ARAC_TUSLARI[e.key.toLowerCase()];
  if (a) {
    e.preventDefault();
    aracSec(a);
  }
}

/** Yüz seçimi beklenirken görünümü döndürmek tıklama sayılmaz. */
let basilanPx: Nokta2 | null = null;

function tik(e: MouseEvent): void {
  if (e.button !== 0) return;
  const px: Nokta2 = [e.clientX, e.clientY];
  const kaydi = basilanPx !== null && Math.hypot(px[0] - basilanPx[0], px[1] - basilanPx[1]) > 4;
  if (!S.eskiz) {
    if (kaydi) return;
    if (S.yuzBekle) void sirala(() => yuzdeBaslat(px, "cizgi")).catch(hataYaz);
    else if (S.arac === "delik") void sirala(() => delikTik(px)).catch(hataYaz);
    return;
  }
  if (S.arac === "cizgi") void sirala(() => cizgiTik(px));
  else if (S.arac === "dikdortgen") void sirala(() => dikdortgenTik(px));
  else if (S.arac === "daire") void sirala(() => daireTik(px));
  else if (S.arac === "yay") void sirala(() => yayTik(px));
  else if (S.arac === "olcu") olcuTik(px);
  else if (S.arac === "delik") void sirala(() => delikTik(px)).catch(hataYaz);
  else if (S.arac === "sil") {
    const id = ogeBul(px);
    if (id) void sirala(() => ogeSil(id));
  }
}

function basili(e: PointerEvent): void {
  basilanPx = [e.clientX, e.clientY];
  if (!S.eskiz || S.arac !== null || e.button !== 0) return;
  const id = noktaBul([e.clientX, e.clientY]);
  if (!id) return;
  e.preventDefault();
  S.surukle = { nokta: id, taban: kopya(S.eskiz), hedef: null, ucta: null };
}

function hareket(e: PointerEvent): void {
  const s = S.surukle;
  if (!s) return;
  const uv = pxUv(e.clientX, e.clientY);
  if (!uv) return;
  s.hedef = uv;
  if (!s.ucta) void surukleGonder(s, false);
}

function birakildi(e: PointerEvent): void {
  const s = S.surukle;
  if (!s) return;
  S.surukle = null; // ara yanıtlar artık uygulanmaz
  s.ucta?.abort();
  const uv = pxUv(e.clientX, e.clientY);
  if (!uv) return;
  s.hedef = uv;
  void sirala(() => surukleGonder(s, true));
}

function girdiTus(e: KeyboardEvent): void {
  if (e.key === "Escape") {
    e.stopPropagation();
    aracSec(null);
    return;
  }
  if (e.key !== "Enter" || (e.target as HTMLElement).matches("select, button")) return;
  e.preventDefault();
  kutuUygula();
}

/** Kutudaki değerleri etkin araca uygular (Enter ya da Uygula). */
function kutuUygula(): void {
  const metin = girdi!.value.trim();
  const a = S.arac;
  const secim = { islem: kutuAlani("islem") || "ekle", yon: kutuAlani("yon") || "ileri", bitis: kutuAlani("bitis") || "mesafe" };
  const boydan = a === "ekstruzyon" && secim.islem === "kes" && secim.bitis === "boydan_boya";
  if (!metin && !boydan) {
    girdi!.focus();
    return;
  }
  const oge = S.olcuOge;
  const derinlik = kutuAlani("derinlik");
  const noktalar = [...S.delikNoktalar];
  aracSec(null, true);
  if (a === "olcu" && oge) void sirala(() => olcuUygula(oge, metin)).catch(hataYaz);
  else if (a === "ekstruzyon") void sirala(() => ekstruzyonUygula(metin, secim)).catch(hataYaz);
  else if (a === "delik") void sirala(() => delikUygula(metin, derinlik, noktalar)).catch(hataYaz);
}

// --------------------------------------------------------------------- paneller

function sayiYaz(x: number): string {
  return x.toLocaleString("tr-TR", { maximumFractionDigits: 1 });
}

function araclariCiz(): void {
  const kap = alanSol?.querySelector<HTMLElement>(".m-araclar");
  if (!kap) return;
  kap.replaceChildren(
    ...Object.entries(ARAC_ADI).map(([a, ad]) => {
      const b = el("button", "m-arac", ad);
      b.type = "button";
      b.title = ARAC_IPUCU[a as Exclude<Arac, null>];
      const kapali = !S.eskiz && ESKIZ_ARACLARI.has(a as Arac);
      b.setAttribute("aria-disabled", String(kapali));
      b.setAttribute("aria-pressed", String(S.arac === a));
      b.addEventListener("click", () => {
        if (!kapali) aracSec(S.arac === a ? null : (a as Arac));
        else {
          S.mesaj = "Bu araç eskiz içindir: önce XY, XZ, YZ ya da Yüzde ile yeni eskiz açın";
          mufettisCiz();
        }
      });
      return b;
    }),
  );
}

function dugme(metin: string, f: () => void, sinif = "m-dugme"): HTMLButtonElement {
  const b = el("button", sinif, metin);
  b.type = "button";
  b.addEventListener("click", f);
  return b;
}

/** İki tıklamalı düğme: ilk tıklama sorar, ikincisi yapar. */
function onayli(metin: string, soru: string, f: () => void): HTMLButtonElement {
  const b = dugme(metin, () => {
    if (b.dataset.onay) f();
    else {
      b.dataset.onay = "1";
      b.textContent = soru;
    }
  });
  b.addEventListener("blur", () => {
    delete b.dataset.onay;
    b.textContent = metin;
  });
  return b;
}

function calis(f: () => Promise<unknown>): void {
  void sirala(f).catch(hataYaz);
}

/** Yazı kutusu: Enter ya da odaktan çıkınca, değer değiştiyse bir kez uygular. */
function yaziKutusu(deger: string, uygula_: (v: string) => void): HTMLInputElement {
  const g = el("input");
  let son = deger;
  g.value = deger;
  g.spellcheck = false;
  const uygulaDegis = () => {
    const v = g.value.trim();
    if (v === son) return;
    if (v === "") {
      g.value = son;
      return;
    }
    son = v;
    uygula_(v);
  };
  g.addEventListener("keydown", (e) => {
    if (e.key === "Enter") {
      e.preventDefault();
      uygulaDegis();
    } else if (e.key === "Escape") {
      g.value = son;
      g.blur();
    }
  });
  g.addEventListener("blur", uygulaDegis);
  return g;
}

function yeniEskizBolumu(): HTMLElement {
  const kap = el("div", "m-eylem");
  for (const tur of Object.keys(DUZLEMLER)) {
    const b = dugme(tur, () => anaDuzlemde(tur));
    b.dataset.testid = `duzlem-${tur.toLowerCase()}`;
    b.title = `${tur} düzleminde yeni eskiz`;
    b.setAttribute("aria-label", b.title);
    kap.append(b);
  }
  const yuz = dugme("Yüzde", () => {
    aracSec(null);
    S.yuzBekle = true;
    tuval().style.cursor = "crosshair";
    panelleriCiz();
  });
  yuz.title = "Parçanın düz bir yüzünde yeni eskiz";
  yuz.disabled = !katiVar(S.k);
  yuz.setAttribute("aria-pressed", String(S.yuzBekle));
  const ofset = el("label", "m-ofset");
  const g = el("input");
  g.value = S.ofset;
  g.inputMode = "decimal";
  g.setAttribute("aria-label", "Düzlem ofseti, mm");
  g.addEventListener("input", () => (S.ofset = g.value));
  ofset.append(el("span", undefined, "Ofset"), g, el("span", undefined, "mm"));
  kap.append(yuz, ofset);
  return kap;
}

function eskizBolumu(): HTMLElement {
  const kap = el("div", "m-eylem");
  const cizimVar = Object.values(S.eskiz!.entities).some((o) => !o.construction);
  kap.append(
    dugme("Eskizi kaydet", () => calis(eskizKaydet)),
    cizimVar ? onayli("Vazgeç", "Eskiz silinsin mi?", eskizBitir) : dugme("Vazgeç", eskizBitir),
  );
  return kap;
}

function parametreTablosu(m: ModelJ): HTMLElement {
  const tablo = el("div", "m-parametreler");
  tablo.dataset.testid = "parametre-tablosu";
  const belge = JSON.stringify([m.adimlar, m.parametreler]);
  for (const ad of Object.keys(m.parametreler)) {
    const satir = el("div", "m-parametre");
    const g = yaziKutusu(String(m.parametreler[ad]), (v) => calis(() => parametreYaz(ad, v)));
    g.dataset.testid = "model-parametre";
    g.dataset.ad = ad;
    g.id = `mp-${ad}`;
    const l = el("label", undefined, ad);
    l.htmlFor = g.id;
    satir.append(l, g);
    // Kullanılmayan parametre silinebilir (ifadelerde "=…ad…" olarak geçmiyorsa).
    if (!new RegExp(`"=[^"]*\\b${ad}\\b`).test(belge)) {
      const sil = dugme("×", () => calis(() => parametreYaz(ad, null)), "m-kucuk");
      sil.title = `${ad} parametresini sil`;
      sil.setAttribute("aria-label", sil.title);
      satir.append(sil);
    }
    tablo.append(satir);
  }
  const f = el("form", "m-parametre m-yeni");
  const ad = el("input");
  ad.placeholder = "ad";
  ad.setAttribute("aria-label", "Yeni parametre adı");
  const deger = el("input");
  deger.placeholder = "değer";
  deger.setAttribute("aria-label", "Yeni parametre değeri");
  const ekle = el("button", "m-kucuk", "+");
  ekle.title = "Parametre ekle";
  ekle.setAttribute("aria-label", "Parametre ekle");
  f.append(ad, deger, ekle);
  f.addEventListener("submit", (e) => {
    e.preventDefault();
    const [a, d] = [ad.value.trim(), deger.value.trim()];
    if (!/^[A-Za-z_]\w*$/.test(a) || !d) {
      S.mesaj = "Parametre adı harfle başlamalı, yalnız İngilizce harf, rakam ve _ içermeli; değer boş olamaz";
      mufettisCiz();
      return;
    }
    if (a in m.parametreler) {
      S.mesaj = `${a} parametresi zaten var`;
      mufettisCiz();
      return;
    }
    calis(() => parametreYaz(a, d));
  });
  tablo.append(f);
  return tablo;
}

function gecmisListesi(m: ModelJ): HTMLElement {
  const serit = el("ol", "m-gecmis");
  serit.dataset.testid = "gecmis-seridi";
  serit.setAttribute("aria-label", "Model geçmişi");
  m.adimlar.forEach((a, i) => {
    const li = el("li");
    const b = el("button", "m-dilim");
    b.type = "button";
    b.dataset.testid = "gecmis-dilim";
    b.dataset.k = String(i + 1);
    b.setAttribute("aria-current", String(i + 1 === S.k));
    b.title = "Model bu adıma kadar gösterilir; çift tıklayınca düzenlenir";
    if (i + 1 > S.k) b.classList.add("sonra");
    b.append(el("span", "tur", a.islem === "kes" ? "Kesim" : (TUR_ADI[a.tur] ?? a.tur)), el("b", undefined, a.kimlik));
    const hata = S.rapor?.adimlar[i]?.hata;
    if (hata) {
      b.classList.add("hatali");
      b.append(el("span", "neden", hata));
    }
    b.addEventListener("click", () => {
      if (S.eskiz) {
        S.mesaj = "Önce açık eskizi kaydedin ya da vazgeçin";
        mufettisCiz();
      } else void gecmiseGit(i + 1).catch(hataYaz);
    });
    b.addEventListener("dblclick", () => {
      if (S.eskiz) return;
      if (a.tur === "eskiz") calis(() => eskizDuzenle(i));
      else document.querySelector<HTMLElement>(".m-adim input")?.focus();
    });
    li.append(b);
    serit.append(li);
  });
  return serit;
}

function solCiz(): void {
  const sol = alanSol;
  const m = S.model;
  if (!sol || !m) return;
  // Panel baştan çizilir; yazılmakta olan parametre kutusunun odağı geri verilir.
  const odak = sol.contains(document.activeElement) ? document.activeElement!.id : "";
  const kap = el("div", "m-sol");

  const bas = el("div", "m-baslik");
  const ad = yaziKutusu(m.ad, (v) => calis(() => modelYaz({ ...S.model!, ad: v }, `ad = ${v}`, S.k)));
  ad.className = "m-ad";
  ad.id = "m-ad";
  ad.setAttribute("aria-label", "Parça adı");
  bas.append(ad, el("span", undefined, `${m.adimlar.length} adım`));
  kap.append(bas);

  if (S.eskiz) kap.append(el("h3", undefined, S.duzenlenen ? `Eskiz: ${S.duzenlenen}` : "Yeni eskiz"), eskizBolumu());
  else kap.append(el("h3", undefined, "Yeni eskiz"), yeniEskizBolumu());

  kap.append(el("h3", undefined, "Araçlar"), el("div", "m-araclar"));
  kap.append(el("h3", undefined, "Parametreler"), parametreTablosu(m));
  kap.append(el("h3", undefined, "Geçmiş"), m.adimlar.length ? gecmisListesi(m) : bosGecmis());

  const alt = el("div", "m-eylem");
  const gonder = dugme("Tezgah'a gönder", () => void tezgahaGonder().catch(hataYaz), "m-dugme birincil");
  gonder.dataset.testid = "tezgaha-gonder";
  gonder.disabled = !katiVar(m.adimlar.length) || S.eskiz !== null;
  gonder.title = "Parçadan freze işi üretir ve Freze ekranını açar";
  alt.append(gonder);
  if (m.adimlar.length) alt.append(onayli("Boş model", "Tüm adımlar silinsin mi?", () => calis(bosModel)));
  kap.append(alt);

  sol.replaceChildren(kap);
  if (odak) document.getElementById(odak)?.focus();
  araclariCiz();
}

function bosGecmis(): HTMLElement {
  const ol = el("ol", "m-gecmis");
  ol.dataset.testid = "gecmis-seridi";
  ol.append(el("li", "m-soluk", "Henüz adım yok. Bir düzlem seçip eskiz çizin, sonra E ile katıya çevirin."));
  return ol;
}

function mufettisCiz(): void {
  if (!K) return;
  const kap = el("div", "m-mufettis");
  const hacim = el("div", "m-kanit");
  hacim.append(el("span", undefined, "Hacim"));
  if (S.hacim !== null) {
    const d = el("b", undefined, `${sayiYaz(S.hacim)} mm³`);
    d.dataset.testid = "kanit-hacim";
    hacim.append(d);
  } else hacim.append(el("b", "m-soluk", "katı yok"));
  kap.append(hacim);

  if (S.eskiz) {
    const s = el("div", "m-kanit");
    s.append(el("span", undefined, "Eskiz"), el("b", undefined, S.dof === 0 && S.cozum ? "Tam tanımlı" : `${S.dof} serbestlik`));
    kap.append(s);
  }

  if (S.celiski) {
    const kart = el("div", "m-celiski");
    kart.dataset.testid = "celiski-karti";
    kart.setAttribute("role", "alert");
    kart.append(el("b", undefined, "Çelişen kısıtlar"), el("p", undefined, "Kaldırmak istediğinizi tıklayın. Esc: son ölçüden vazgeç."));
    for (const i of S.celiski.kisitlar) {
      const k = S.celiski.aday.constraints[i];
      const b = el("button", "m-kisit");
      b.type = "button";
      b.dataset.testid = "celiski-kisit";
      b.dataset.kisit = String(i);
      const deger = S.celiski.olculer[String(i)] ?? (k?.value ?? "");
      b.textContent = `${OLCU_ADI[k?.type ?? ""] ?? k?.type ?? "?"} (${k?.refs.join(", ") ?? ""})${deger !== "" && deger !== null ? ` = ${deger}` : ""}`;
      b.addEventListener("click", () => void sirala(() => kisitKaldir(i)).catch(hataYaz));
      kart.append(b);
    }
    kap.append(kart);
  }
  if (S.mesaj) {
    const h = el("p", "m-mesaj", S.mesaj);
    h.setAttribute("role", "status");
    kap.append(h);
  }
  if (S.eskiz) {
    const i = olcuTurleri(S.eskiz);
    if (i.length)
      kap.append(el("h3", undefined, "Ölçüler"), olcuListesi(S.eskiz, S.olculer, yaziKutusu, (j, v) => calis(() => olcuYaz(j, v))));
  } else if (S.model && S.k > 0) {
    const i = S.k - 1;
    kap.append(
      adimPaneli(S.model, i, S.rapor?.adimlar[i] ?? null, {
        yaziKutusu,
        degistir: (a) => calis(() => adimDegistir(i, a)),
        eskizAc: () => calis(() => eskizDuzenle(i)),
        sil: () => calis(() => adimSil(i)),
        silDugmesi: onayli,
      }),
    );
  }
  if (tutamaklar?.panelAcik && !S.eskiz) kap.append(tutamaklar.panel);
  if (dfm && !S.eskiz) kap.append(dfm.kutu); // eskiz çizerken panel dar: bulgular gizli
  K.mufettis(kap);
  K.kanitlar(S.rapor?.kontroller ?? []);
}

function hudCiz(): void {
  tutamaklar?.goster(S.eskiz === null && S.arac === null && !S.yuzBekle);
  const b = $("#hudBaslik");
  b.replaceChildren(
    el("b", undefined, S.eskiz ? "Eskiz" : "Model"),
    el("span", undefined, ipucuMetni()),
  );
  const d = $("#hudDro");
  const sayac = el("div", "m-dof");
  sayac.dataset.testid = "dof-sayaci";
  sayac.setAttribute("aria-live", "polite");
  sayac.append(el("span", undefined, "DOF"), el("b", undefined, String(S.dof)));
  sayac.classList.toggle("tam", S.dof === 0);
  sayac.title = "Eskizin kalan serbestliği; 0 olunca tam tanımlıdır";
  sayac.hidden = S.eskiz === null;
  d.replaceChildren(sayac);
}

function ipucuMetni(): string {
  if (S.yuzBekle) return "Eskiz için parçanın düz bir yüzüne tıklayın · Esc vazgeç";
  if (S.arac === "delik" && !S.eskiz) return "Delinecek düz yüze tıklayın · Esc vazgeç";
  if (S.arac === "ekstruzyon" && kutu?.hidden) return "Önce bir eskiz çizin ya da geçmişten bir eskiz seçin";
  if (S.arac !== null) return `${ARAC_IPUCU[S.arac]} · Esc aracı bırak`;
  if (S.eskiz) return "Noktaları sürükleyin · D ölçü · E katıya çevir";
  return `Geçmiş ${S.k}/${S.model?.adimlar.length ?? 0}`;
}

function panelleriCiz(): void {
  solCiz();
  mufettisCiz();
  hudCiz();
}

function komutlar(): Komut[] {
  return [
    ...(S.eskiz
      ? []
      : Object.keys(DUZLEMLER).map((t) => ({
          kimlik: `model-${t.toLowerCase()}`,
          baslik: `${t} düzleminde yeni eskiz`,
          anahtar_kelimeler: ["eskiz"],
          calistir: () => anaDuzlemde(t),
        }))),
    ...Object.entries(ARAC_TUSLARI)
      .filter(([, a]) => S.eskiz !== null || !ESKIZ_ARACLARI.has(a))
      .map(([tus_, a]) => ({
        kimlik: `model-arac-${a}`,
        baslik: ARAC_ADI[a].replace(/ \(.\)$/, ""),
        anahtar_kelimeler: ["araç"],
        kisayol: tus_.toUpperCase(),
        calistir: () => aracSec(a),
      })),
    { kimlik: "model-gonder", baslik: "Tezgah'a gönder", anahtar_kelimeler: ["freze", "cam"], calistir: () => tezgahaGonder() },
  ];
}

// --------------------------------------------------------------------- EkranModulu

const ekran: EkranModulu = {
  ad: AD,
  baslik: "Model",
  tus: "7",
  async ac(alan: HTMLElement, kabuk_: Kabuk, _secim?: string): Promise<void> {
    K = kabuk_;
    alanSol = alan;
    S.hazir = false;
    grup = K.sahne.katman(AD);
    grup.add(parcaG, eskizG);
    const sahne = K.sahne;
    const olcu = new OlcuTutamaklari({
      kap: $("#sahneKap"),
      kamera: sahne.kamera,
      tuval: tuval(),
      grup,
      ciz: () => sahne.ciz(),
      onizlemeK: () => (katiVar(S.k) ? S.k : katiVar(S.model!.adimlar.length) ? null : undefined),
      onizle: agKur,
      geriYukle: agYukle,
      yaz: (m, etiket) => sirala(() => modelYaz(m, etiket, () => S.k)),
      hata: hataYaz,
      panelAcildi: mufettisCiz,
    });
    tutamaklar = olcu;
    const kameraDegisti = () => olcu.konumla();
    sahne.kontrol.addEventListener("change", kameraDegisti);
    temizlik.push(() => {
      sahne.kontrol.removeEventListener("change", kameraDegisti);
      olcu.kapat();
      tutamaklar = null;
    });
    dfm = new DfmPaneli({
      grup,
      ciz: () => K?.sahne.ciz(),
      sonAdimaGit: async () => {
        const son = S.model?.adimlar.length ?? 0;
        if (S.k !== son) await gecmiseGit(son);
      },
    });
    const kancaAlanlari = {
      get hazir() {
        return S.hazir;
      },
      arac: () => S.arac,
      dof: () => S.dof,
      durum: (id: string) => durum(id),
      ogeler: () => (S.eskiz ? Object.entries(S.eskiz.entities).filter(([, o]) => !o.construction).map(([k]) => k) : []),
      noktalar: () => (S.eskiz ? Object.keys(S.eskiz.points) : []),
      nokta: (id: string) => (S.eskiz?.points[id] ? noktaUv(id) : null),
      ekranPx: (uv: Nokta2) => ekranPx(uv),
      kenarOrtasi: (id: string) => {
        const o = S.eskiz?.entities[id];
        if (!o || o.tur !== "line") throw new Error(`Çizgi yok: ${id}`);
        const [a, b] = [noktaUv(o.p0), noktaUv(o.p1)];
        return ekranPx([(a[0] + b[0]) / 2, (a[1] + b[1]) / 2]);
      },
      hacim: () => S.hacim,
      gecmisK: () => S.k,
      adimSayisi: () => S.model?.adimlar.length ?? 0,
      agBayt: () => S.agBayt,
      tutamaklar: () => tutamaklar?.kanca() ?? [],
      surukleniyor: () => tutamaklar?.surukleniyor() ?? false,
    };
    Object.defineProperties(K.kanca, Object.getOwnPropertyDescriptors(kancaAlanlari));

    const t = tuval();
    t.dataset.testid = "eskiz-alani";
    temizlik.push(() => {
      delete t.dataset.testid;
      t.style.cursor = "";
    });
    kutu = el("div", "m-kutu");
    kutu.hidden = true;
    girdi = el("input", "m-girdi");
    girdi.dataset.testid = "olcu-girdi";
    girdi.hidden = true;
    girdi.spellcheck = false;
    girdi.autocomplete = "off";
    girdi.placeholder = "sayı ya da =ifade";
    const ust = el("div", "m-alan");
    ust.append(el("span", "m-kutu-baslik"), girdi);
    kutu.append(ust, el("div", "m-kutu-ek"), dugme("Uygula", kutuUygula, "m-dugme birincil"));
    kutu.addEventListener("keydown", girdiTus);
    $("#sahneKap").append(kutu);
    const g = kutu;
    temizlik.push(() => g.remove());
    dinle(document, "tezgah:geri-al" as string, (e) => {
      if (eskizGeriAl((e as unknown as CustomEvent<"geri" | "ileri">).detail)) e.preventDefault();
    });
    dinle(t, "click", (e) => tik(e as MouseEvent));
    dinle(t, "pointerdown", (e) => basili(e as PointerEvent));
    dinle(window, "pointermove", (e) => hareket(e as PointerEvent));
    dinle(window, "pointerup", (e) => birakildi(e as PointerEvent));
    dinle(document, "keydown", (e) => tus(e as KeyboardEvent));

    S.eskiz = null;
    S.celiski = null;
    S.mesaj = null;
    S.arac = null;
    S.duzenlenen = null;
    S.yuzBekle = false;
    $("#uygulama").dataset.serit = "yok"; // bu ekranda oynatılacak bir şey yok
    K.serit.bosalt();
    await modelCek();
    if (!K) return;
    kontrolAyarla();
    parcayiCercevele();
    if (!katiVar(S.model!.adimlar.length)) eskizKamerasi();
    S.hazir = true;
  },

  kapat(): void {
    for (const f of temizlik.splice(0)) f();
    dfm?.kapat();
    dfm = null;
    if (K) {
      K.sahne.kontrol.enabled = true;
      grup?.remove(parcaG, eskizG);
      K.sahne.katmanBirak(AD);
    }
    parcaTemizle();
    S.eskiz = null;
    eskizCiz();
    S.hazir = false;
    S.surukle = null;
    K = null;
    alanSol = null;
    girdi = null;
    kutu = null;
  },

  async tazele(): Promise<void> {
    if (!K) return;
    if (S.eskiz) eskizBitir(); // proje altından değişti (ör. başka proje açıldı)
    // Geçmişte bir adıma bakılıyorsa orada kalınır (ör. sürüklenen ölçü geri alınınca tutamağı görünür kalsın).
    await sirala(() => modelCek(S.model && S.k < S.model.adimlar.length ? S.k : undefined));
  },

  komutlar,
};

export default ekran;
