// SPEC 61 K11 — Model ekranının imal edilebilirlik (DFM) paneli. Ekran değil, yardımcı modül (varsayılan dışa
// aktarımı yok; kayit.ts atlar). Model her değiştiğinde GET /api/ekran/model/dfm çağrılır (Karar 1: canlı);
// bulguya tıklanınca yüzleri sahnede boyanır. Sayılar ve metinler sunucudan gelir, burada hesap yapılmaz.

import * as THREE from "three";
import type { Nokta3 } from "../tipler";
import "./model_dfm.css";

const ON = "/api/ekran/model/";

type Derece = "hata" | "uyari" | "bilgi";

/** `atolye.dfm.Bulgu` alanları. */
export interface Bulgu {
  tur: string;
  derece: Derece;
  yuzler: number[];
  nokta: Nokta3 | null;
  olculen: number;
  sinir: number;
  mesaj: string;
  oneri: string;
  kural: string;
}

export interface DfmRaporu {
  bulgular: Bulgu[];
  /** false: süre bütçesi aşıldı, bulgular kısmi. */
  tamam: boolean;
  sure_s: number;
  uyarilar: string[];
}

const DERECELER: readonly Derece[] = ["hata", "uyari", "bilgi"];
const DERECE_ADI: Record<Derece, string> = { hata: "Hata", uyari: "Uyarı", bilgi: "Bilgi" };
const RENK: Record<Derece, number> = { hata: 0xe3604d, uyari: 0xe6a43a, bilgi: 0x5cb8dc };

/** "1 hata · 2 uyarı"; sıfır olan derece yazılmaz, bulgu yoksa "Sorun bulunmadı". */
export function ozetMetni(bulgular: readonly Bulgu[]): string {
  const parcalar = DERECELER.map((d) => [bulgular.filter((b) => b.derece === d).length, d] as const)
    .filter(([n]) => n > 0)
    .map(([n, d]) => `${n} ${DERECE_ADI[d].toLocaleLowerCase("tr-TR")}`);
  return parcalar.length ? parcalar.join(" · ") : "Sorun bulunmadı";
}

export interface ModelAgi {
  kose: Float32Array;
  ucgen: Int32Array;
  /** Üçgen başına yüz indisi (Part yüz sırası). */
  yuz: Int32Array;
}

/** GET /ag ikilisi (model_kopru.ag_ikili): başlık 16 bayt, sonra 8 bayta hizalı üç blok. */
export function agCoz(veri: ArrayBuffer): ModelAgi {
  const [, n, m] = new Uint32Array(veri, 0, 3);
  const hizala = (b: number) => Math.ceil(b / 8) * 8;
  const ucgenOfs = 16 + hizala(n * 12);
  const yuzOfs = ucgenOfs + hizala(m * 12);
  return {
    kose: new Float32Array(veri, 16, n * 3),
    ucgen: new Int32Array(veri, ucgenOfs, m * 3),
    yuz: new Int32Array(veri, yuzOfs, m),
  };
}

/** Verilen yüzlerin üçgenleri (köşe indisleri). */
export function yuzUcgenleri(ag: ModelAgi, yuzler: readonly number[]): Uint32Array {
  const istenen = new Set(yuzler);
  const T: number[] = [];
  ag.yuz.forEach((y, i) => {
    if (istenen.has(y)) T.push(ag.ucgen[3 * i], ag.ucgen[3 * i + 1], ag.ucgen[3 * i + 2]);
  });
  return new Uint32Array(T);
}

export interface DfmOrtami {
  /** Vurgunun ekleneceği sahne katmanı. */
  grup: THREE.Group;
  /** Sahneyi yeniden çizer. */
  ciz(): void;
  /** Geçmiş şeridini son adıma götürür (bulgular tüm modele aittir). */
  sonAdimaGit(): Promise<void>;
}

export class DfmPaneli {
  /** Müfettişe eklenen kutu; panel yaşadıkça aynı öğe. */
  readonly kutu = document.createElement("section");
  private readonly vurguG = new THREE.Group();
  private rapor: DfmRaporu | null = null;
  private mesaj: string | null = null;
  private bekliyor = false;
  private secili: number | null = null;
  private ag: Promise<ModelAgi> | null = null;
  private istek: AbortController | null = null;

  constructor(private readonly ortam: DfmOrtami) {
    this.kutu.className = "m-dfm";
    this.kutu.dataset.testid = "dfm-paneli";
    this.kutu.setAttribute("aria-label", "İmal edilebilirlik denetimi");
    ortam.grup.add(this.vurguG);
    this.ciz();
  }

  /** Model değişti: eski bulgular düşer, yenisi istenir. Önceki istek iptal edilir. */
  async degisti(katiVar: boolean): Promise<void> {
    this.istek?.abort();
    this.istek = null;
    this.ag = null;
    this.rapor = null;
    this.mesaj = katiVar ? null : "Denetlenecek katı yok";
    this.bekliyor = katiVar;
    this.sec(null);
    if (!katiVar) return;
    const iptal = new AbortController();
    this.istek = iptal;
    try {
      this.rapor = await this.getir("dfm", iptal.signal);
      if (!this.rapor.tamam) {
        this.ciz(); // kısmi bulgular görünür, "denetleniyor" sürer
        const tam = await this.getir("dfm?tam=true", iptal.signal);
        this.sec(null); // sıra değişmiş olabilir
        this.rapor = tam;
      }
    } catch (e) {
      if (iptal.signal.aborted) return;
      this.mesaj = `Denetim yapılamadı: ${e instanceof Error ? e.message : String(e)}`;
    }
    if (this.istek !== iptal) return;
    this.istek = null;
    this.bekliyor = false;
    this.ciz();
  }

  kapat(): void {
    this.istek?.abort();
    this.istek = null;
    this.vurguTemizle();
    this.ortam.grup.remove(this.vurguG);
    this.kutu.remove();
  }

  private async getir(yol: string, iptal: AbortSignal): Promise<DfmRaporu> {
    const r = await fetch(ON + yol, { signal: iptal });
    if (!r.ok) {
      const govde = (await r.json().catch(() => null)) as { detail?: unknown } | null;
      throw new Error(typeof govde?.detail === "string" ? govde.detail : `HTTP ${r.status}`);
    }
    return (await r.json()) as DfmRaporu;
  }

  private async agGetir(): Promise<ModelAgi> {
    const r = await fetch(`${ON}ag`);
    if (!r.ok) throw new Error(`Yüzler gösterilemedi (HTTP ${r.status})`);
    return agCoz(await r.arrayBuffer());
  }

  /** Bulguyu seçer ve yüzlerini boyar; aynı bulgu ya da null → seçim kalkar. */
  private sec(i: number | null): void {
    this.secili = i;
    this.vurguTemizle();
    this.ciz();
    this.ortam.ciz();
    if (i !== null) void this.vurgula(i);
  }

  private async vurgula(i: number): Promise<void> {
    const b = this.rapor?.bulgular[i];
    if (!b) return;
    try {
      await this.ortam.sonAdimaGit();
      this.ag ??= this.agGetir();
      const ucus = this.ag;
      const ag = await ucus;
      if (this.secili !== i || this.ag !== ucus) return; // bu arada seçim ya da model değişti
      this.vurguCiz(b, ag);
    } catch (e) {
      this.ag = null;
      this.mesaj = e instanceof Error ? e.message : String(e);
      this.ciz();
    }
  }

  private vurguCiz(b: Bulgu, ag: ModelAgi): void {
    this.vurguTemizle();
    const color = RENK[b.derece];
    const T = yuzUcgenleri(ag, b.yuzler);
    if (T.length) {
      const g = new THREE.BufferGeometry();
      g.setAttribute("position", new THREE.BufferAttribute(ag.kose, 3));
      g.setIndex(new THREE.BufferAttribute(T, 1));
      // Görünen yüz opak; parçanın arkasında kalan kısım soluk görünür.
      const on = new THREE.MeshBasicMaterial({ color, side: THREE.DoubleSide, polygonOffset: true, polygonOffsetFactor: -1, polygonOffsetUnits: -1 });
      const arka = new THREE.MeshBasicMaterial({ color, side: THREE.DoubleSide, transparent: true, opacity: 0.3, depthTest: false, depthWrite: false });
      const solukAg = new THREE.Mesh(g, arka);
      solukAg.renderOrder = 8;
      this.vurguG.add(new THREE.Mesh(g, on), solukAg);
    } else if (b.nokta) {
      const g = new THREE.BufferGeometry().setAttribute("position", new THREE.Float32BufferAttribute(b.nokta, 3));
      const nokta = new THREE.Points(g, new THREE.PointsMaterial({ color, size: 12, sizeAttenuation: false, depthTest: false }));
      nokta.renderOrder = 9;
      this.vurguG.add(nokta);
    }
    this.ortam.ciz();
  }

  private vurguTemizle(): void {
    for (const o of this.vurguG.children as THREE.Mesh[]) {
      o.geometry.dispose();
      (o.material as THREE.Material).dispose();
    }
    this.vurguG.clear();
  }

  // ------------------------------------------------------------------- çizim

  private ciz(): void {
    const odakta = this.kutu.contains(document.activeElement) ? this.secili : null;
    const bas = oge("div", "m-dfm-bas");
    const durum = oge("span", "m-dfm-durum", this.durumMetni());
    durum.dataset.testid = "dfm-durum";
    durum.setAttribute("role", "status");
    bas.append(oge("h3", undefined, "İmal edilebilirlik"), durum);
    this.kutu.setAttribute("aria-busy", String(this.bekliyor));
    this.kutu.replaceChildren(bas);

    if (this.mesaj) this.kutu.append(oge("p", "m-dfm-not", this.mesaj));
    const r = this.rapor;
    if (!r) return;
    for (const u of r.uyarilar) this.kutu.append(oge("p", "m-dfm-not", buyukBasla(u)));
    const liste = oge("ul", "m-dfm-liste");
    r.bulgular.forEach((b, i) => liste.append(this.satir(b, i)));
    if (r.bulgular.length) this.kutu.append(liste);
    if (odakta !== null) liste.querySelectorAll("button")[odakta]?.focus({ preventScroll: true });
  }

  private durumMetni(): string {
    if (this.bekliyor) return "Denetleniyor…";
    return this.rapor ? ozetMetni(this.rapor.bulgular) : "";
  }

  private satir(b: Bulgu, i: number): HTMLLIElement {
    const li = oge("li");
    const d = oge("button", `m-dfm-bulgu ${b.derece}`);
    d.type = "button";
    d.dataset.testid = "dfm-bulgu";
    d.dataset.tur = b.tur;
    d.setAttribute("aria-pressed", String(this.secili === i));
    d.append(oge("b", undefined, DERECE_ADI[b.derece]), oge("span", undefined, buyukBasla(b.mesaj)));
    if (b.oneri) d.append(oge("span", "oneri", `Öneri: ${b.oneri}`));
    if (b.yuzler.length || b.nokta) d.addEventListener("click", () => this.sec(this.secili === i ? null : i));
    else d.disabled = true; // gösterilecek yer yok (ör. kısmi denetim uyarısı)
    li.append(d);
    return li;
  }
}

function buyukBasla(metin: string): string {
  return metin.charAt(0).toLocaleUpperCase("tr-TR") + metin.slice(1);
}

function oge<T extends keyof HTMLElementTagNameMap>(etiket: T, sinif?: string, metin?: string): HTMLElementTagNameMap[T] {
  const e = document.createElement(etiket);
  if (sinif) e.className = sinif;
  if (metin !== undefined) e.textContent = metin;
  return e;
}
