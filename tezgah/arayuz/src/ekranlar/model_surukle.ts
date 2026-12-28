// SPEC 62 §4 — Model ekranında ölçü tutamakları: sahnenin üstünde sürüklenen düğmeler, canlı katı önizlemesi ve
// plan / süre farkı paneli. Sözleşme ../surukle.ts başındadır. Tutamağın yeri, değeri ve fark sunucudan gelir;
// burada yalnız fare hareketi ölçünün eksenine izdüşürülür.

import * as THREE from "three";
import { SiraSayaci, adimla, eksenKonumu, geciktir, surukleAdimi } from "../surukle";
import type { Nokta3 } from "../tipler";
import { el } from "./model_adim";
import type { ModelJ } from "./model";
import "./model_surukle.css";

const UC = "/api/ekran/komut/";

interface TutamakJ {
  adim: string;
  olcu: string;
  etiket: string;
  deger: number;
  parametre: string | null;
  kilit: string | null;
  taban: Nokta3;
  yon: Nokta3;
  carpan: number;
}
interface IslemFarkiJ {
  anahtar: string;
  durum: "eklendi" | "kalkti" | "degisti" | "ayni";
  dt: number;
  ayrinti: { ad_eski: string | null; ad_yeni: string | null; alanlar: string[] };
}
interface PlanlanamayanJ {
  feature: string;
  code: string;
  detail: string;
}
interface SurukleYaniti {
  model: ModelJ;
  degisen: { tur: "olcu" | "parametre"; ad: string; eski: number; yeni: number };
  fark: { islemler: IslemFarkiJ[]; dt: number; planlanamayan: { yeni: PlanlanamayanJ[]; giden: PlanlanamayanJ[] } } | null;
  plan_hata: string | null;
}

export interface SurukleBaglami {
  kap: HTMLElement;
  kamera: THREE.Camera;
  tuval: HTMLCanvasElement;
  grup: THREE.Group;
  ciz(): void;
  /**
   * Önizlenecek geçmiş konumu: seçili adım; o adımda henüz katı yoksa (ör. ilk eskiz) null = bütün model.
   * Modelde hiç katı yoksa undefined: yalnız ölçü ve fark değişir.
   */
  onizlemeK(): number | null | undefined;
  /** Önizleme katısı (SPEC 26 ağ ikilisi). */
  onizle(ag: ArrayBuffer): void;
  /** Kayıtlı modelin katısını geri getirir; yanıt geldiğinde `gecerli()` değilse (yeni sürükleme başladı) göstermez. */
  geriYukle(gecerli: () => boolean): Promise<void>;
  /** Modeli tek geri al kaydıyla yazar. */
  yaz(m: ModelJ, etiket: string): Promise<void>;
  hata(e: unknown): void;
  /** Fark paneli göründü: müfettiş yeniden çizilip `panel` içine konur. */
  panelAcildi(): void;
}

/** Süren değişiklik (fare ya da klavye). */
interface Oturum {
  t: TutamakJ;
  dugme: HTMLButtonElement;
  deger: number;
  s0: number | null; // fare basıldığında eksen konumu; klavyede null
  yanit: { deger: number; J: SurukleYaniti } | null;
  bitiyor: boolean;
}

const DURUM_ADI = { eklendi: "Eklendi", kalkti: "Kalktı", degisti: "Değişti", ayni: "Aynı" };
const ALAN_ADI: Record<string, string> = {
  tool_id: "takım",
  n: "devir",
  F: "ilerleme",
  a_p: "paso",
  stepover: "yana adım",
  yol: "takım yolu",
};

function sayi(x: number): string {
  return x.toLocaleString("tr-TR", { maximumFractionDigits: 3 });
}

function sureFarki(dt: number): string {
  const x = Math.abs(dt) < 0.05 ? 0 : dt;
  return `${x > 0 ? "+" : x < 0 ? "−" : ""}${Math.abs(x).toLocaleString("tr-TR", { maximumFractionDigits: 1 })} s`;
}

async function gonder(yol: string, govde: unknown, iptal?: AbortSignal): Promise<Response> {
  const r = await fetch(UC + yol, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(govde),
    signal: iptal,
  });
  if (r.ok) return r;
  const d = (await r.json().catch(() => ({}))).detail;
  throw new Error(typeof d === "string" ? d : `HTTP ${r.status}`);
}

function iptalMi(e: unknown): boolean {
  return e instanceof DOMException && e.name === "AbortError";
}

export class OlcuTutamaklari {
  /** Müfettişe konan fark paneli; yalnız `panelAcik` iken belgededir. */
  readonly panel = el("section", "m-fark");
  panelAcik = false;
  private katman = el("div", "m-tutamaklar");
  private eksenler = new THREE.Group();
  private T: { t: TutamakJ; dugme: HTMLButtonElement }[] = [];
  private modelAdi = "";
  private oturum: Oturum | null = null;
  private odak: TutamakJ | null = null;
  private yukleme = new SiraSayaci();
  private sira = new SiraSayaci();
  private agSira = new SiraSayaci();
  private agUcta = false;
  private onizlendi = false; // sahnede kayıtlı olmayan bir katı duruyor
  private farkUcta: AbortController | null = null;
  private farkIste = geciktir<Oturum>((o) => void this.farkGetir(o).catch((e) => this.onizlemeHatasi(o, e)));
  private k = 0;
  private farkiKoru: number | null = null; // yazma sürerken: bu adımda kalınırsa panel kalır
  private bekleyen: KeyboardEvent[] = []; // yazma sürerken basılan oklar, yeni tutamağa uygulanır
  private gozlemci: ResizeObserver;

  constructor(private b: SurukleBaglami) {
    this.panel.dataset.testid = "fark-paneli";
    b.kap.append(this.katman);
    b.grup.add(this.eksenler);
    this.gozlemci = new ResizeObserver(() => this.konumla());
    this.gozlemci.observe(b.kap);
  }

  kapat(): void {
    this.birak();
    this.yukleme.yeni();
    this.gozlemci.disconnect();
    this.katman.remove();
    this.dugmeleriSil();
    this.eksenler.removeFromParent();
  }

  surukleniyor(): boolean {
    return this.oturum !== null;
  }

  goster(acik: boolean): void {
    if (this.katman.isConnected === acik) return;
    if (!acik && this.oturum && !this.oturum.bitiyor) void this.vazgec();
    if (acik) this.b.kap.append(this.katman);
    else this.katman.remove();
    this.eksenler.visible = acik;
    if (acik) this.konumla();
    this.b.ciz();
  }

  /** Seçim ya da model değişiyor: eski tutamaklar yenileri gelene kadar tutulamaz. Yazma sürerken kalırlar. */
  bosalt(): void {
    if (this.oturum?.bitiyor) return;
    this.odak = this.odaktaki();
    this.birak();
    this.dugmeleriSil();
    this.yukleme.yeni();
    this.b.ciz();
  }

  private odaktaki(): TutamakJ | null {
    return this.T.find(({ dugme }) => dugme === document.activeElement)?.t ?? this.odak;
  }

  /** Seçili adımın tutamaklarını sunucudan alır. Bu sınıfın yazdığı değişiklikten sonra fark paneli kalır. */
  async yukle(modelAdi: string, k: number, kurulur: boolean): Promise<void> {
    if (this.farkiKoru !== k) this.panelGoster(false);
    // Düğmeler yenilenince klavye odağı aynı ölçünün tutamağında kalsın.
    this.odak = this.k === k ? this.odaktaki() : null;
    this.onizlendi = false; // çağıran kayıtlı katıyı gösterdi
    this.birak();
    this.dugmeleriSil();
    this.modelAdi = modelAdi;
    this.k = k;
    const s = this.yukleme.yeni();
    if (k === 0 || !kurulur) return;
    const r = await fetch(`${UC}tutamaklar?k=${k}`);
    if (!this.yukleme.gecerli(s)) return;
    if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail ?? `HTTP ${r.status}`);
    const J = (await r.json()) as { tutamaklar: TutamakJ[] };
    if (!this.yukleme.gecerli(s)) return;
    this.dugmeleriSil();
    this.T = J.tutamaklar.map((t) => ({ t, dugme: this.dugmeYap(t) }));
    this.konumla();
    this.b.ciz();
    const [o, tuslar] = [this.odak, this.bekleyen];
    [this.odak, this.bekleyen] = [null, []];
    const y = o && this.T.find(({ t }) => t.adim === o.adim && t.olcu === o.olcu);
    if (!y || (document.activeElement !== null && document.activeElement !== document.body)) return;
    y.dugme.focus({ preventScroll: true });
    for (const e of tuslar) this.tus(e, y.t, y.dugme);
  }

  /** Kamera ya da pencere değişti: düğmeler dünya konumlarının izine taşınır. */
  konumla(): void {
    const r = this.b.tuval.getBoundingClientRect();
    const k = this.b.kap.getBoundingClientRect();
    this.b.kamera.updateMatrixWorld();
    this.eksenler.clear();
    for (const { t, dugme } of this.T) {
      const p = this.yer(t);
      const n = p.clone().project(this.b.kamera);
      dugme.hidden = this.oturum?.t !== t && !(Math.abs(n.x) <= 1 && Math.abs(n.y) <= 1 && Math.abs(n.z) <= 1);
      dugme.style.left = `${r.left - k.left + ((n.x + 1) / 2) * r.width}px`;
      dugme.style.top = `${r.top - k.top + ((1 - n.y) / 2) * r.height}px`;
      const cizgi = new THREE.Line(new THREE.BufferGeometry().setFromPoints([new THREE.Vector3(...t.taban), p]), EKSEN_MALZEMESI);
      cizgi.renderOrder = 12;
      this.eksenler.add(cizgi);
    }
  }

  kanca(): { adim: string; olcu: string; deger: number; px: [number, number]; eksenPx: [number, number] }[] {
    return this.T.map(({ t }) => {
      const d = this.gosterilen(t);
      const [a, b] = [this.px(this.yer(t, d)), this.px(this.yer(t, d + 1))];
      return { adim: t.adim, olcu: t.olcu, deger: d, px: a, eksenPx: [b[0] - a[0], b[1] - a[1]] };
    });
  }

  // ------------------------------------------------------------------ düğmeler

  private gosterilen(t: TutamakJ): number {
    return this.oturum?.t === t ? this.oturum.deger : t.deger;
  }

  private yer(t: TutamakJ, deger = this.gosterilen(t)): THREE.Vector3 {
    return new THREE.Vector3(...t.taban).addScaledVector(new THREE.Vector3(...t.yon), t.carpan * deger);
  }

  private px(p: THREE.Vector3): [number, number] {
    this.b.kamera.updateMatrixWorld();
    const n = p.clone().project(this.b.kamera);
    const r = this.b.tuval.getBoundingClientRect();
    return [r.left + ((n.x + 1) / 2) * r.width, r.top + ((1 - n.y) / 2) * r.height];
  }

  private dugmeleriSil(): void {
    this.T = [];
    this.katman.replaceChildren();
    this.eksenler.clear();
  }

  private dugmeYap(t: TutamakJ): HTMLButtonElement {
    const d = el("button", "m-tutamak");
    d.type = "button";
    d.dataset.testid = "olcu-tutamak";
    d.dataset.adim = t.adim;
    d.dataset.olcu = t.olcu;
    d.append(el("span", "m-tutamak-yazi"));
    this.degerYaz(d, t, t.deger);
    if (t.kilit !== null) {
      d.setAttribute("aria-disabled", "true");
      d.title = t.kilit;
    } else {
      const neyi = t.parametre === null ? "" : ` (${t.parametre} parametresini değiştirir)`;
      d.title = `Sürükleyin${neyi}. Shift: 0,1 mm, Ctrl: 1 mm. Klavye: ok tuşları, Enter yazar, Esc vazgeçer`;
      d.addEventListener("pointerdown", (e) => this.basildi(e, t, d));
      d.addEventListener("pointermove", (e) => this.kaydi(e));
      d.addEventListener("pointerup", () => this.fareBitti());
      d.addEventListener("pointercancel", () => void this.vazgec());
      d.addEventListener("keydown", (e) => this.tus(e, t, d));
      d.addEventListener("blur", () => {
        if (this.oturum?.dugme === d && !this.oturum.bitiyor) void this.vazgec();
      });
    }
    this.katman.append(d);
    return d;
  }

  private degerYaz(d: HTMLButtonElement, t: TutamakJ, deger: number): void {
    d.dataset.deger = String(deger);
    d.firstElementChild!.textContent = `${t.etiket} ${sayi(deger)}`;
    d.setAttribute("aria-label", `${t.etiket} ${sayi(deger)} mm`);
  }

  // ------------------------------------------------------------------ sürükleme

  private eksende(e: PointerEvent, t: TutamakJ): number | null {
    const r = this.b.tuval.getBoundingClientRect();
    const ndc = new THREE.Vector2(((e.clientX - r.left) / r.width) * 2 - 1, 1 - ((e.clientY - r.top) / r.height) * 2);
    const isin = new THREE.Raycaster();
    this.b.kamera.updateMatrixWorld();
    isin.setFromCamera(ndc, this.b.kamera);
    return eksenKonumu(isin.ray.origin.toArray(), isin.ray.direction.toArray(), t.taban, t.yon);
  }

  private basla(t: TutamakJ, dugme: HTMLButtonElement, s0: number | null): Oturum {
    dugme.classList.add("etkin");
    this.oturum = { t, dugme, deger: t.deger, s0, yanit: null, bitiyor: false };
    return this.oturum;
  }

  private basildi(e: PointerEvent, t: TutamakJ, d: HTMLButtonElement): void {
    if (e.button !== 0 || this.oturum?.bitiyor) return;
    e.preventDefault();
    const s0 = this.eksende(e, t);
    if (s0 === null) {
      this.b.hata(new Error("Ölçü bu bakışta derinliğe doğru; sürüklemek için görünümü döndürün"));
      return;
    }
    d.setPointerCapture(e.pointerId);
    d.focus();
    if (this.oturum) this.oturum.s0 = s0 - (this.oturum.deger - t.deger) * t.carpan;
    else this.basla(t, d, s0);
  }

  private kaydi(e: PointerEvent): void {
    const o = this.oturum;
    if (!o || o.s0 === null || o.bitiyor) return;
    const s = this.eksende(e, o.t);
    if (s === null) return;
    this.degistir(o, o.t.deger + (s - o.s0) / o.t.carpan, surukleAdimi({ shift: e.shiftKey, ctrl: e.ctrlKey }));
  }

  private fareBitti(): void {
    const o = this.oturum;
    if (o && o.s0 !== null && !o.bitiyor) void this.bitir(o);
  }

  private tus(e: KeyboardEvent, t: TutamakJ, d: HTMLButtonElement): void {
    if (this.oturum?.bitiyor) {
      e.preventDefault();
      if (e.key === "Escape") e.stopPropagation();
      this.bekleyen.push(e);
    } else if (e.key === "Escape" && this.oturum) {
      e.preventDefault();
      e.stopPropagation();
      void this.vazgec();
    } else if (e.key === "Enter") {
      e.preventDefault();
      if (this.oturum) void this.bitir(this.oturum);
    } else if (e.key === "ArrowUp" || e.key === "ArrowDown") {
      e.preventDefault();
      const o = this.oturum ?? this.basla(t, d, null);
      const adim = surukleAdimi({ shift: e.shiftKey, ctrl: e.ctrlKey });
      this.degistir(o, o.deger + (e.key === "ArrowUp" ? adim : -adim), adim);
    }
  }

  private degistir(o: Oturum, ham: number, adim: number): void {
    // Fare hiç oynamadan ölçü yuvarlanmasın: ilk değer ancak yarım adımdan fazla kayınca bırakılır.
    const deger = Math.abs(ham - o.t.deger) < adim / 2 ? o.t.deger : adimla(ham, adim);
    if (deger === o.deger) return;
    o.deger = deger;
    o.dugme.classList.remove("gecersiz");
    this.degerYaz(o.dugme, o.t, deger);
    this.konumla();
    this.b.ciz();
    void this.agGetir(o);
    this.farkIste.cagir(o);
  }

  private govde(o: Oturum): Record<string, unknown> {
    return { model_adi: this.modelAdi, adim: o.t.adim, olcu: o.t.olcu, deger: o.deger };
  }

  /** Aynı anda tek istek; yanıt gelince değer değiştiyse yenisi gider. */
  private async agGetir(o: Oturum): Promise<void> {
    const k = this.b.onizlemeK();
    if (this.agUcta || k === undefined) return;
    this.agUcta = true;
    const s = this.agSira.yeni();
    let deger = NaN;
    try {
      while (this.oturum === o && !o.bitiyor && deger !== o.deger) {
        deger = o.deger;
        try {
          const ag = await (await gonder("surukle/ag", { ...this.govde(o), k })).arrayBuffer();
          if (this.agSira.gecerli(s) && this.oturum === o) {
            this.b.onizle(ag);
            this.onizlendi = true;
            this.b.ciz();
          }
        } catch (e) {
          if (deger === o.deger) this.onizlemeHatasi(o, e);
        }
      }
    } finally {
      this.agUcta = false;
      const y = this.oturum; // bu istek sürerken başlayan yeni sürükleme
      if (y && y !== o && !y.bitiyor && y.deger !== y.t.deger) void this.agGetir(y);
    }
  }

  private async farkGetir(o: Oturum): Promise<SurukleYaniti | null> {
    this.farkUcta?.abort();
    const iptal = new AbortController();
    this.farkUcta = iptal;
    const s = this.sira.yeni();
    const deger = o.deger;
    const J = (await (await gonder("surukle", { ...this.govde(o), sira: s }, iptal.signal)).json()) as SurukleYaniti & { sira: number };
    if (!this.sira.gecerli(J.sira) || this.oturum !== o) return null;
    o.yanit = { deger, J };
    this.farkCiz(J);
    return J;
  }

  private onizlemeHatasi(o: Oturum, e: unknown): void {
    if (iptalMi(e) || this.oturum !== o) return;
    o.dugme.classList.add("gecersiz");
    this.panel.replaceChildren(el("h3", undefined, "Fark"), this.hataSatiri(e instanceof Error ? e.message : String(e)));
    this.panelGoster(true);
  }

  private async bitir(o: Oturum): Promise<void> {
    if (o.deger === o.t.deger) return this.vazgec();
    o.bitiyor = true;
    this.farkIste.iptal();
    try {
      const J = o.yanit?.deger === o.deger ? o.yanit.J : await this.farkGetir(o);
      if (J === null || this.oturum !== o) return;
      this.farkiKoru = this.k;
      const ne = J.degisen.tur === "parametre" ? J.degisen.ad : `${o.t.adim} ${o.t.etiket.toLocaleLowerCase("tr")}`;
      await this.b.yaz(J.model, `${ne} = ${sayi(o.deger)}`);
    } catch (e) {
      if (this.oturum === o) await this.vazgec();
      if (!iptalMi(e)) this.b.hata(e);
    } finally {
      this.farkiKoru = null;
      this.bekleyen = [];
    }
  }

  /** Süren oturumu ve uçuştaki yanıtları düşürür. */
  private birak(): void {
    this.farkIste.iptal();
    this.farkUcta?.abort();
    this.sira.yeni();
    this.agSira.yeni();
    this.oturum?.dugme.classList.remove("etkin", "gecersiz");
    this.oturum = null;
  }

  private async vazgec(): Promise<void> {
    const o = this.oturum;
    if (!o) return;
    const degisti = this.onizlendi || o.deger !== o.t.deger;
    this.birak();
    this.panelGoster(false);
    this.degerYaz(o.dugme, o.t, o.t.deger);
    this.konumla();
    this.b.ciz();
    if (!degisti) return;
    const bos = () => this.oturum === null;
    try {
      await this.b.geriYukle(bos);
      if (bos()) this.onizlendi = false;
    } catch (e) {
      this.b.hata(e);
    }
  }

  // ------------------------------------------------------------------ fark paneli

  private panelGoster(acik: boolean): void {
    if (this.panelAcik === acik) return;
    this.panelAcik = acik;
    if (acik) this.b.panelAcildi();
    else this.panel.remove();
  }

  private hataSatiri(metin: string): HTMLElement {
    const h = el("p", "m-mesaj", metin);
    h.dataset.testid = "fark-hata";
    h.setAttribute("role", "status");
    return h;
  }

  private farkCiz(J: SurukleYaniti): void {
    const d = J.degisen;
    const ad = d.tur === "parametre" ? `Parametre ${d.ad}` : (this.oturum?.t.etiket ?? d.ad);
    const degisen = el("p", "m-fark-degisen", `${ad}: ${sayi(d.eski)} → ${sayi(d.yeni)} mm`);
    degisen.dataset.testid = "fark-degisen";
    this.panel.replaceChildren(el("h3", undefined, "Fark"), degisen);
    this.panelGoster(true);
    if (J.plan_hata !== null) this.panel.append(this.hataSatiri(J.plan_hata));
    if (J.fark === null) return;
    const sure = el("div", "m-kanit");
    const dt = el("b", undefined, sureFarki(J.fark.dt));
    dt.dataset.testid = "fark-sure";
    dt.dataset.dt = String(J.fark.dt);
    sure.append(el("span", undefined, "İşleme süresi"), dt);
    this.panel.append(sure);
    const liste = el("ul", "m-fark-liste");
    for (const f of J.fark.islemler) {
      if (f.durum === "ayni") continue;
      const li = el("li");
      li.dataset.testid = "fark-islem";
      li.dataset.durum = f.durum;
      li.dataset.anahtar = f.anahtar;
      const alanlar = f.ayrinti.alanlar.map((a) => ALAN_ADI[a] ?? a).join(", ");
      li.append(
        el("b", undefined, `${DURUM_ADI[f.durum]}: ${f.ayrinti.ad_yeni ?? f.ayrinti.ad_eski ?? f.anahtar}`),
        el("span", undefined, `${alanlar ? `${alanlar}, ` : ""}${sureFarki(f.dt)}`),
      );
      liste.append(li);
    }
    const P = J.fark.planlanamayan;
    for (const u of P.yeni) liste.append(el("li", "uyari", `Artık planlanamıyor: ${u.detail}`));
    for (const u of P.giden) liste.append(el("li", undefined, `Artık sorun değil: ${u.detail}`));
    this.panel.append(liste.childElementCount ? liste : el("p", "m-soluk", "İşlemler aynı kaldı"));
  }
}

const EKSEN_MALZEMESI = new THREE.LineBasicMaterial({ color: 0xd6a54e, depthTest: false, transparent: true, opacity: 0.8 });
