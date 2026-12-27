// SPEC 37 — kabuk ön yüzü: proje çubuğu, komut paleti (Ctrl K), etki kartı, sekme rozetleri,
// genel kısayollar (Ctrl Z / Ctrl Shift Z / Ctrl Y / Ctrl S / Ctrl Shift S / Ctrl O).
// Hesap yapmaz: etki kartındaki sayılar /api/proje yanıtlarından gelir.
//
// Sekme değildir (sunucuda router ve tuş yok). A3 kabuğu açılışta `baslat(kabuk, komutlar, tazele)` çağırır:
// `komutlar()` etkin ekranın ve dinamik komutların listesi, `tazele()` etkin ekranın sunucudan yeniden çekilmesi.

import "./kabuk.css";
import { desenSayisi, eslestir } from "./kabuk_ara";
import type { EkranModulu, Kabuk, Komut } from "./tip";

/** Etki satırı (sunucunun Etki biçimi). */
export interface EtkiSatiri {
  bolum: string;
  ekran: string;
  once: Record<string, number | string>;
  sonra: Record<string, number | string>;
  fark: Record<string, number>;
}

/** GET /api/proje yanıtı. */
export interface ProjeDurumu {
  sema: number;
  ad: string;
  yol: string | null;
  kirli: boolean;
  geri_al: string | null;
  yinele: string | null;
  bolumler: string[];
  uyarilar: unknown[];
  son_etki: EtkiSatiri[] | null;
}

const ONEK = "/api/proje";
const SON_ANAHTARI = "tezgah.kabuk.son";
const ONIZLEME_GECIKMESI = 250; // ms

// ------------------------------------------------------------------ saf yardımcılar

function sayiYaz(x: number): string {
  return String(Number(Math.abs(x).toFixed(3)));
}

/** Sekme rozeti metni: ozet sırasındaki sıfırdan farklı ilk sayısal fark (işaretli); hepsi sıfırsa ilk sayısal ölçü. */
export function rozetMetni(satir: EtkiSatiri): string | null {
  const sayisal = Object.keys(satir.sonra).filter((a) => typeof satir.fark[a] === "number");
  const anahtar = sayisal.find((a) => satir.fark[a] !== 0) ?? sayisal[0];
  if (anahtar === undefined) return null;
  const f = satir.fark[anahtar] as number;
  return `${anahtar} ${f < 0 ? "−" : f > 0 ? "+" : ""}${sayiYaz(f)}`;
}

/** Ekranların ozet() anahtarları → kullanıcıya görünen ad ve birim. */
const OLCU_ADI: Record<string, [string, string]> = {
  hacim_mm3: ["hacim", " mm³"],
  adim_sayisi: ["adım", ""],
  dof: ["serbestlik", ""],
  is_sayisi: ["iş", ""],
  islem_sayisi: ["işlem", ""],
  sure_s: ["süre", " s"],
  gcode_satir: ["G-code", " satır"],
  girisim_sayisi: ["girişim", ""],
  girisim_mm3: ["girişim hacmi", " mm³"],
};

function degerYaz(x: number | string): string {
  return typeof x === "number" ? String(Number(x.toFixed(3))) : String(x);
}

function olcuAdi(anahtar: string): string {
  return OLCU_ADI[anahtar]?.[0] ?? anahtar.replace(/_/g, " ");
}

/** Sekmede görünen rozet: rozetMetni'nin okunur adla yazılmış hali. */
function rozetYazisi(satir: EtkiSatiri): string | null {
  const m = rozetMetni(satir);
  if (m === null) return null;
  const bosluk = m.indexOf(" ");
  const anahtar = m.slice(0, bosluk);
  if (satir.fark[anahtar] === 0) return "yenilendi"; // yeniden hesaplandı, özet ölçüleri aynı
  return `${olcuAdi(anahtar)}${m.slice(bosluk)}${OLCU_ADI[anahtar]?.[1] ?? ""}`;
}

/** Odak metin kutusundaysa (input, textarea, contenteditable) Ctrl Z / Ctrl Y tarayıcıya bırakılır. */
export function metinOdagi(hedef: EventTarget | null): boolean {
  if (!hedef || typeof (hedef as HTMLElement).tagName !== "string") return false;
  const e = hedef as HTMLElement;
  const ad = e.tagName.toLowerCase();
  return ad === "input" || ad === "textarea" || e.isContentEditable;
}

// ------------------------------------------------------------------ SPEC 54: hata kartı, kurtarma

/** 422 / 500 gövdesindeki `hata` alanı (tezgah/hata.py). */
export interface HataKarti {
  sinif: string;
  nesne: string;
  ne_oldu: string;
  oneri: string;
  teknik: string;
}

/** Kartın gösterilecek hali; `geriAl` = "Son değişikliği geri al" düğmesi var mı. */
export interface HataKartiModeli {
  baslik: string;
  nesne: string;
  oneri: string;
  teknik: string;
  geriAl: boolean;
}

/** GET /api/proje/kurtarma `bulunan` alanı (fileio/kurtarma.py kurtarma_bul). */
export interface KurtarmaBilgisi {
  yol: string;
  okunur: boolean;
  kaynak_tutuyor: boolean;
  farkli: boolean;
  neden: string | null;
}

/** Montaj JSON'undaki parametre bağı (SPEC 25). */
interface MontajBagi {
  parametre: { is: string; anahtar: string; deger: number; min: number; max: number };
}

export type KurtarmaSecimi = "kurtar" | "yoksay" | "ikisi";

export interface KurtarmaSecenegi {
  secim: KurtarmaSecimi;
  etiket: string;
  varsayilan: boolean;
}

/** Hata kartı modeli; `geriAl` = durumdaki geri alınabilecek değişikliğin etiketi (yoksa null). */
export function hataKartiModeli(hata: HataKarti, geriAl: string | null): HataKartiModeli {
  return { baslik: hata.ne_oldu, nesne: hata.nesne, oneri: hata.oneri, teknik: hata.teknik, geriAl: geriAl !== null };
}

/** Kurtarma iletişim kutusunun seçenekleri: Kurtar / Yok say / İkisini de aç. */
export function kurtarmaSecenekleri(b: KurtarmaBilgisi): KurtarmaSecenegi[] {
  const varsayilan: KurtarmaSecimi = b.kaynak_tutuyor ? "kurtar" : "ikisi";
  const liste: [KurtarmaSecimi, string][] = [
    ["kurtar", "Kurtar"],
    ["yoksay", "Yok say"],
    ["ikisi", "İkisini de aç"],
  ];
  return liste.map(([secim, etiket]) => ({ secim, etiket, varsayilan: secim === varsayilan }));
}

// ------------------------------------------------------------------ sunucu

class KabukHatasi extends Error {
  constructor(
    mesaj: string,
    readonly kart: HataKarti | null = null,
  ) {
    super(mesaj);
  }
}

function kartAl(j: { hata?: unknown }): HataKarti | null {
  const h = j.hata as HataKarti | undefined;
  return h && typeof h.ne_oldu === "string" ? h : null;
}

async function istek<T>(yol: string, govde?: unknown): Promise<T> {
  const y = await fetch(ONEK + yol, {
    method: govde === undefined ? "GET" : "POST",
    headers: govde === undefined ? undefined : { "Content-Type": "application/json" },
    body: govde === undefined ? undefined : JSON.stringify(govde),
  });
  const j = await y.json().catch(() => ({}));
  if (!y.ok) throw new KabukHatasi(typeof j.detail === "string" ? j.detail : `${y.status}`, kartAl(j));
  return j as T;
}

interface DegisimYaniti {
  etki: EtkiSatiri[];
  proje: ProjeDurumu;
}

// ------------------------------------------------------------------ kabuk

function ikon(yol: string): string {
  return `<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${yol}" /></svg>`;
}

type Kip = { tur: "komut" } | { tur: "yol"; amac: "ac" | "kaydet" };

class KabukOnYuz {
  private durum: ProjeDurumu | null = null;
  /** İlk proje durumu geldi mi; kısayollar bunu bekler, açılışta basılan tuş yutulmaz. Reddedilmez. */
  private hazir: Promise<void> = Promise.resolve();
  private etkiGosterilen: EtkiSatiri[] | null = null;
  private kip: Kip = { tur: "komut" };
  private aday: Komut[] = [];
  private secili = 0;
  private oncekiOdak: HTMLElement | null = null; // palet kapanınca odağın döneceği öğe
  private onizSayac = 0;
  private onizUcusta = false;
  private onizBekleyen = false;
  private onizZaman: number | undefined;
  private bildirimZaman: number | undefined;
  private ornekler: string[] = [];
  /** Montaj parametre bağlarının komutları ("L 9.5"): her ekranda çalışır; null → proje değişti, yeniden çekilecek. */
  private bagli: Komut[] | null = null;
  private bagliSayac = 0;
  private sekmeler: { ad: string; baslik: string }[] = [];
  private rozetli = new Set<string>();

  private cubuk = document.createElement("div");
  private menu = document.createElement("div");
  private perde = document.createElement("div");
  private girdi = document.createElement("input");
  private liste = document.createElement("ul");
  private etkiKutu = document.createElement("div");
  private notKutu = document.createElement("div");
  private bildirim = document.createElement("div");
  private dosya = document.createElement("input");
  private kart = document.createElement("div");

  constructor(
    private kabuk: Kabuk,
    private ekranKomutlari: () => Komut[],
    private tazele: () => Promise<void>,
  ) {}

  baslat(): void {
    this.cubukKur();
    this.paletKur();
    this.bildirim.className = "kb-bildirim";
    this.bildirim.hidden = true;
    this.dosya.type = "file";
    this.dosya.accept = ".3dc";
    this.dosya.hidden = true;
    this.dosya.addEventListener("change", () => void this.dosyaYukle());
    this.kart.className = "kb-kart";
    this.kart.setAttribute("data-testid", "hata-karti");
    this.kart.setAttribute("role", "alert");
    this.kart.hidden = true;
    (document.querySelector("#projeYeri") ?? document.body).append(this.cubuk, this.menu);
    document.body.append(this.perde, this.bildirim, this.dosya, this.kart);
    window.addEventListener("hashchange", () => this.rozetGoruldu());
    document.addEventListener("pointerdown", (e) => {
      if (!this.menu.hidden && !(e.target as HTMLElement).closest?.("#projeYeri")) this.menuKapat(false);
    });
    window.addEventListener("keydown", (e) => this.tus(e), true);
    window.addEventListener("beforeunload", (e) => {
      if (this.durum?.kirli) e.preventDefault();
    });
    Object.assign(this.kabuk.kanca, {
      proje: () => this.durum,
      etki: () => this.etkiGosterilen,
      palet: () => this.aday.map((k) => k.baslik),
    });
    this.hazir = this.yukleBaslangic();
    void this.hazir.then(() => this.kurtarmaSor());
  }

  private async yukleBaslangic(): Promise<void> {
    try {
      this.ornekler = (await istek<{ ornekler: string[] }>("/ornekler")).ornekler;
      const e = await fetch("/api/ekranlar").then((y) => (y.ok ? y.json() : { ekranlar: [] }));
      this.sekmeler = (e.ekranlar ?? []).filter((x: { hazir: boolean }) => x.hazir);
    } catch {
      /* örnek ve sekme listesi olmadan da palet çalışır */
    }
    try {
      await this.yenile(false);
    } catch (e) {
      this.bildir(`Proje durumu alınamadı: ${(e as Error).message}`, true);
    }
  }

  // ---------------------------------------------------------------- SPEC 54: hata kartı, kurtarma

  private hataKartiGoster(hata: HataKarti): void {
    const m = hataKartiModeli(hata, this.durum?.geri_al ?? null);
    const alan = (ad: string, metin: string): HTMLDivElement => {
      const d = document.createElement("div");
      d.setAttribute("data-alan", ad);
      d.textContent = metin;
      return d;
    };
    const ayrinti = document.createElement("details");
    ayrinti.setAttribute("data-alan", "teknik");
    const ozet = document.createElement("summary");
    ozet.textContent = "Ayrıntı";
    const pre = document.createElement("pre");
    pre.textContent = m.teknik;
    ayrinti.append(ozet, pre);
    const eylem = document.createElement("div");
    eylem.className = "kb-eylem";
    if (m.geriAl) {
      const g = document.createElement("button");
      g.setAttribute("data-eylem", "geri-al");
      g.textContent = "Son değişikliği geri al";
      g.addEventListener("click", () => {
        this.kart.hidden = true;
        void this.geriAl();
      });
      eylem.append(g);
    }
    const kapat = document.createElement("button");
    kapat.textContent = "Kapat";
    kapat.addEventListener("click", () => (this.kart.hidden = true));
    eylem.append(kapat);
    this.kart.replaceChildren(alan("ne_oldu", m.baslik), alan("nesne", m.nesne), alan("oneri", m.oneri), ayrinti, eylem);
    this.kart.hidden = false;
  }

  /** Açılışta ve proje açıldıktan sonra: kurtarma dosyası önerisi ve uyarıları. */
  private async kurtarmaSor(): Promise<void> {
    let d: { bulunan: KurtarmaBilgisi | null; uyarilar: string[] };
    try {
      d = await istek("/kurtarma");
    } catch {
      return; // kurtarma ucu yoksa (eski sunucu) açılış sürer
    }
    for (const u of d.uyarilar ?? []) this.bildir(u, true);
    const b = d.bulunan;
    if (b && b.okunur && b.farkli) this.kurtarmaKutusu(b);
  }

  private kurtarmaKutusu(b: KurtarmaBilgisi): void {
    const kutu = document.createElement("dialog");
    kutu.className = "kb-kutu";
    kutu.setAttribute("data-testid", "kurtarma");
    kutu.setAttribute("aria-label", "Kurtarma dosyası bulundu");
    const metin = document.createElement("p");
    metin.textContent = b.kaynak_tutuyor
      ? "Bu proje için kaydedilmemiş değişiklikler içeren bir kurtarma dosyası bulundu."
      : "Bir kurtarma dosyası bulundu, ama proje dosyası o yazıldıktan sonra başka yerde değişmiş. " +
        "İkisini de açmanız önerilir.";
    const eylem = document.createElement("div");
    eylem.className = "kb-eylem";
    const dugmeler: HTMLButtonElement[] = [];
    for (const s of kurtarmaSecenekleri(b)) {
      const d = document.createElement("button");
      d.type = "button";
      d.setAttribute("data-secim", s.secim);
      d.textContent = s.etiket;
      if (s.varsayilan) d.setAttribute("data-varsayilan", "");
      d.addEventListener("click", () => {
        kutu.close();
        void this.kurtarmaSec(s.secim);
      });
      dugmeler.push(d);
      eylem.append(d);
    }
    kutu.append(metin, eylem);
    kutu.addEventListener("keydown", (e) => {
      if (e.key !== "Tab") return;
      e.preventDefault(); // odak kutunun düğmeleri arasında döner
      const i = dugmeler.indexOf(document.activeElement as HTMLButtonElement);
      const n = dugmeler.length;
      dugmeler[(i + (e.shiftKey ? n - 1 : 1) + n) % n].focus();
    });
    kutu.addEventListener("close", () => kutu.remove());
    document.body.append(kutu);
    kutu.showModal();
    (dugmeler.find((d) => d.hasAttribute("data-varsayilan")) ?? dugmeler[0]).focus();
  }

  private async kurtarmaSec(secim: KurtarmaSecimi): Promise<void> {
    await this.dene(async () => {
      const r = await istek<{ proje: ProjeDurumu; kopya: string | null }>("/kurtarma", { secim });
      const not = secim === "kurtar" ? "Kurtarıldı" : r.kopya ? `Kurtarılan kopya: ${r.kopya}` : "Yok sayıldı";
      await this.sonrasi(null, not);
    });
  }

  // ---------------------------------------------------------------- proje çubuğu

  private cubukKur(): void {
    this.cubuk.className = "kb-cubuk";
    this.cubuk.setAttribute("role", "toolbar");
    this.cubuk.setAttribute("aria-label", "Proje");
    this.menu.className = "kb-menu";
    this.menu.hidden = true;
    this.menu.setAttribute("role", "menu");
    this.menu.setAttribute("aria-label", "Proje menüsü");
    this.menu.addEventListener("keydown", (e) => this.menuTusu(e));
  }

  private cubukCiz(): void {
    const d = this.durum;
    if (!d) return;
    const ad = document.createElement("span");
    ad.className = "kb-ad";
    ad.textContent = d.ad;
    const proje = document.createElement("button");
    proje.type = "button";
    proje.className = "kb-proje";
    proje.title = d.yol ?? "Henüz kaydedilmedi";
    proje.setAttribute("aria-haspopup", "menu");
    proje.setAttribute("aria-expanded", String(!this.menu.hidden));
    proje.setAttribute("aria-label", `Proje: ${d.ad}${d.kirli ? " (kaydedilmemiş değişiklik var)" : ""}`);
    if (d.kirli) {
      const nokta = document.createElement("i");
      nokta.className = "kb-kirli";
      proje.append(nokta);
    }
    proje.append(ad);
    proje.insertAdjacentHTML("beforeend", ikon("M4 6l4 4 4-4"));
    proje.addEventListener("click", () => (this.menu.hidden ? this.menuAc() : this.menuKapat(true)));
    const geri = this.dugme("M6 3L2.5 6.5 6 10M3 6.5h6.5a3.5 3.5 0 010 7H7", `Geri al${d.geri_al ? `: ${d.geri_al}` : ""} (Ctrl Z)`, () => this.geriAl());
    geri.setAttribute("aria-disabled", String(d.geri_al === null)); // odaklanabilir kalır, ipucu okunur
    const ileri = this.dugme("M10 3l3.5 3.5L10 10M13 6.5H6.5a3.5 3.5 0 000 7H9", `Yinele${d.yinele ? `: ${d.yinele}` : ""} (Ctrl Shift Z)`, () => this.yinele());
    ileri.setAttribute("aria-disabled", String(d.yinele === null));
    this.cubuk.replaceChildren(proje, geri, ileri);
    const temel = document.title.replace(/^.* — /, "").replace(/ •$/, "") || "Tezgah";
    document.title = `${d.ad}${d.kirli ? " •" : ""} — ${temel === d.ad ? "Tezgah" : temel}`;
  }

  private menuAc(): void {
    const satirlar: (Komut | null)[] = [];
    const K = new Map(this.kabukKomutlari().map((k) => [k.kimlik, k]));
    for (const g of [["yeni", "ac", "yukle"], ["kaydet", "farkli", "indir"]]) {
      if (satirlar.length) satirlar.push(null);
      for (const a of g) satirlar.push(K.get(`kabuk.${a}`)!);
    }
    const yer = document.createElement("div");
    yer.className = "kb-yer";
    yer.textContent = this.durum?.yol ?? "Bu proje henüz bir dosyaya kaydedilmedi.";
    this.menu.replaceChildren(
      yer,
      ...satirlar.map((k) => {
        if (k === null) return document.createElement("hr");
        const b = document.createElement("button");
        b.type = "button";
        b.setAttribute("role", "menuitem");
        const ad = document.createElement("span");
        ad.textContent = k.baslik;
        b.append(ad);
        if (k.kisayol) {
          const t = document.createElement("kbd");
          t.textContent = k.kisayol.replace(/\+/g, " ");
          b.append(t);
        }
        b.addEventListener("click", () => {
          this.menuKapat(true);
          void this.dene(async () => k.calistir());
        });
        return b;
      }),
    );
    this.menu.hidden = false;
    this.cubuk.querySelector(".kb-proje")?.setAttribute("aria-expanded", "true");
    this.menu.querySelector("button")?.focus();
  }

  private menuKapat(odakla: boolean): void {
    this.menu.hidden = true;
    const b = this.cubuk.querySelector<HTMLButtonElement>(".kb-proje");
    b?.setAttribute("aria-expanded", "false");
    if (odakla) b?.focus();
  }

  private menuTusu(e: KeyboardEvent): void {
    const B = [...this.menu.querySelectorAll("button")];
    const i = B.indexOf(document.activeElement as HTMLButtonElement);
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      B[(i + (e.key === "ArrowDown" ? 1 : B.length - 1)) % B.length]?.focus();
    } else if (e.key === "Escape") {
      e.preventDefault();
      this.menuKapat(true);
    } else if (e.key === "Tab") this.menuKapat(false);
    e.stopPropagation();
  }

  /** Simgeli düğme; `yol` 16×16 çizgi yolu. */
  private dugme(yol: string, ipucu: string, f: () => void): HTMLButtonElement {
    const b = document.createElement("button");
    b.type = "button";
    b.className = "kb-ikon";
    b.innerHTML = ikon(yol);
    b.title = ipucu;
    b.setAttribute("aria-label", ipucu);
    b.addEventListener("click", f);
    return b;
  }

  // ---------------------------------------------------------------- palet

  private paletKur(): void {
    this.perde.className = "kb-perde";
    this.perde.dataset.testid = "komut-cubugu";
    this.perde.hidden = true;
    this.perde.addEventListener("mousedown", (e) => {
      if (e.target === this.perde) this.paletKapat();
    });
    const kutu = document.createElement("div");
    kutu.className = "kb-palet";
    kutu.dataset.testid = "komut-paleti";
    kutu.setAttribute("role", "dialog");
    kutu.setAttribute("aria-label", "Komut paleti");
    this.girdi.dataset.testid = "palet-girdi";
    this.girdi.setAttribute("aria-label", "Komut ara");
    this.girdi.autocomplete = "off";
    this.girdi.spellcheck = false;
    this.girdi.addEventListener("input", () => this.sorguDegisti());
    this.liste.className = "kb-liste";
    this.liste.setAttribute("role", "listbox");
    this.etkiKutu.className = "kb-etki";
    this.etkiKutu.dataset.testid = "etki-karti";
    this.etkiKutu.hidden = true;
    this.notKutu.className = "kb-not";
    kutu.addEventListener("keydown", (e) => this.paletTusu(e));
    kutu.append(this.girdi, this.liste, this.notKutu, this.etkiKutu);
    this.perde.append(kutu);
  }

  /** Proje değişti: bağlı parametrelerin gösterilen değerleri eskidi. */
  private bagliBayat(): void {
    this.bagli = null;
    this.bagliSayac++;
    if (this.paletAcik() && this.kip.tur === "komut") void this.bagliCek();
  }

  private paletAcik(): boolean {
    return !this.perde.hidden;
  }

  /** Palet, menü ya da iletişim kutusu açık: tuşlar ekranlara gitmemeli. */
  katmanAcik(): boolean {
    return this.paletAcik() || !this.menu.hidden || document.querySelector("dialog[open]") !== null;
  }

  paletAc(kip: Kip = { tur: "komut" }): void {
    this.kip = kip;
    this.perde.hidden = false;
    this.girdi.value = kip.tur === "yol" && kip.amac === "kaydet" ? (this.durum?.yol ?? "") : "";
    this.girdi.placeholder =
      kip.tur === "komut" ? "Komut ya da parametre yazın" : "Dosya adı ya da tam yolu";
    this.etkiGoster(null);
    this.sorguDegisti();
    if (kip.tur === "komut" && this.bagli === null) void this.bagliCek();
    this.oncekiOdak ??= document.activeElement as HTMLElement | null;
    this.girdi.focus();
  }

  private paletKapat(): void {
    this.perde.hidden = true;
    if (this.oncekiOdak?.isConnected) this.oncekiOdak.focus();
    else this.girdi.blur();
    this.oncekiOdak = null;
    this.onizSayac++;
    this.etkiGoster(null);
  }

  private tumKomutlar(): Komut[] {
    const ekran = this.ekranKomutlari();
    const desenler = new Set(ekran.map((k) => k.desen)); // etkin ekran aynı komutu veriyorsa onunki kalır
    return [...this.kabukKomutlari(), ...ekran, ...(this.bagli ?? []).filter((k) => !desenler.has(k.desen))];
  }

  private async bagliCek(): Promise<void> {
    const sayac = ++this.bagliSayac;
    const al = async (yol: string) => {
      const r = await fetch(`/api/ekran/montaj/${yol}`);
      if (!r.ok) throw new Error(`${r.status} ${yol}`);
      return r.json();
    };
    try {
      const komutlar: Komut[] = [];
      for (const ad of (await al("montajlar")).montajlar as string[]) {
        for (const { parametre: p } of ((await al(encodeURIComponent(ad))) as { baglar: MontajBagi[] }).baglar) {
          const yama = (sayi: number) => [{ bolum: "torna_isleri", isaretci: `/${p.is}/parametreler/${p.anahtar}`, deger: sayi }];
          komutlar.push({
            kimlik: `kabuk.bag.${p.is}.${p.anahtar}`,
            baslik: `Bağlı parametre ${p.anahtar} (${p.is} · şu an ${p.deger}; ${p.min}–${p.max})`,
            anahtar_kelimeler: [p.anahtar.toLocaleLowerCase("tr"), ad],
            desen: `${p.anahtar} <sayı>`,
            calistir: () => undefined, // sayı verilince palet yamayı uygular
            yama,
          });
        }
      }
      if (sayac !== this.bagliSayac) return; // bu arada proje değişti
      this.bagli = komutlar;
      if (!this.paletAcik() || this.kip.tur !== "komut") return;
      const secili = this.aday[this.secili]?.kimlik;
      const elle = this.secili > 0;
      this.sorguDegisti();
      if (elle) this.sec(Math.max(0, this.aday.findIndex((k) => k.kimlik === secili)));
    } catch (e) {
      console.warn("Tezgah: montaj parametreleri palete eklenemedi", e);
    }
  }

  /** Kabuğun kendi komutları (Yeni, Aç, Kaydet, Farklı kaydet, İndir, Yükle, Geri al, Yinele, geçiş, örnekler). */
  private kabukKomutlari(): Komut[] {
    const k: Komut[] = [
      { kimlik: "kabuk.yeni", baslik: "Yeni proje", anahtar_kelimeler: ["new"], calistir: () => this.yeni() },
      { kimlik: "kabuk.ac", baslik: "Kayıtlı projeyi aç…", kisayol: "Ctrl+O", anahtar_kelimeler: ["open", "dosya"],
        calistir: () => this.paletAc({ tur: "yol", amac: "ac" }) },
      { kimlik: "kabuk.kaydet", baslik: "Kaydet", kisayol: "Ctrl+S", anahtar_kelimeler: ["save"],
        calistir: () => this.kaydet(false) },
      { kimlik: "kabuk.farkli", baslik: "Farklı kaydet…", kisayol: "Ctrl+Shift+S", anahtar_kelimeler: ["save as"],
        calistir: () => this.kaydet(true) },
      { kimlik: "kabuk.indir", baslik: "Dosyayı indir", anahtar_kelimeler: ["download", ".3dc"],
        calistir: () => this.indir() },
      { kimlik: "kabuk.yukle", baslik: "Bilgisayardan aç…", anahtar_kelimeler: ["dosya yükle", "upload", ".3dc"],
        calistir: async () => { if (await this.birakOnayi()) this.dosya.click(); } },
      { kimlik: "kabuk.geri", baslik: "Geri al", kisayol: "Ctrl+Z", anahtar_kelimeler: ["undo"],
        calistir: () => this.geriAl() },
      { kimlik: "kabuk.yinele", baslik: "Yinele", kisayol: "Ctrl+Shift+Z", anahtar_kelimeler: ["redo"],
        calistir: () => this.yinele() },
    ];
    for (const s of this.sekmeler) {
      k.push({ kimlik: `kabuk.git.${s.ad}`, baslik: `${s.baslik} ekranına geç`, anahtar_kelimeler: [s.ad],
               calistir: () => this.kabuk.git(`#/${s.ad}`) });
    }
    for (const o of this.ornekler) {
      k.push({ kimlik: `kabuk.ornek.${o}`, baslik: `Örnek proje: ${o.replace(/_/g, " ")}`,
               anahtar_kelimeler: ["örnek", o], calistir: () => this.ornek(o) });
    }
    return k;
  }

  private son(): string[] {
    try {
      return JSON.parse(localStorage.getItem(SON_ANAHTARI) ?? "[]");
    } catch {
      return [];
    }
  }

  private sonaEkle(kimlik: string): void {
    try {
      const s = [kimlik, ...this.son().filter((x) => x !== kimlik)].slice(0, 20);
      localStorage.setItem(SON_ANAHTARI, JSON.stringify(s));
    } catch {
      /* depolama yoksa sıra yalnız bu oturumda */
    }
  }

  private sorguDegisti(): void {
    if (this.kip.tur === "yol") {
      this.aday = [];
      this.liste.replaceChildren();
      this.notKutu.textContent =
        this.kip.amac === "ac"
          ? "Enter ile açılır. Yalnız ad yazarsanız “3D-CORE projeleri” klasöründe aranır. Başka yerdeki dosya için Proje menüsünden “Bilgisayardan aç…” seçin."
          : "Enter ile kaydedilir. Yalnız ad yazarsanız ev klasörünüzdeki “3D-CORE projeleri” klasörüne yazılır.";
      return;
    }
    this.aday = eslestir(this.girdi.value, this.tumKomutlar(), this.son());
    this.secili = 0;
    this.listeCiz();
    this.onizlemeZamanla();
  }

  private listeCiz(): void {
    this.liste.replaceChildren();
    this.notKutu.textContent = "";
    const q = this.girdi.value;
    this.aday.slice(0, 50).forEach((k, i) => {
      const li = document.createElement("li");
      li.setAttribute("role", "option");
      li.tabIndex = -1;
      li.setAttribute("aria-selected", String(i === this.secili));
      const ad = document.createElement("span");
      ad.textContent = k.baslik;
      const ek = document.createElement("span");
      ek.className = "kb-ek";
      if (k.desen) {
        const s = desenSayisi(k.desen, q);
        ek.textContent = s === null ? k.desen : `= ${s}`;
      } else ek.textContent = k.kisayol ?? "";
      li.append(ad, ek);
      li.addEventListener("mousemove", () => this.sec(i));
      li.addEventListener("click", () => void this.calistir(i));
      this.liste.append(li);
    });
    if (this.aday.length === 0 && q.trim()) this.notKutu.textContent = "Eşleşen komut yok";
    else if (this.aday[0]?.desen && desenSayisi(this.aday[0].desen, q) === null && q.trim())
      this.notKutu.textContent = `Geçersiz değer: ${this.aday[0].desen}`;
  }

  private sec(i: number): void {
    if (i === this.secili) return;
    this.secili = i;
    this.liste.querySelectorAll("li").forEach((li, j) => li.setAttribute("aria-selected", String(j === i)));
    (this.liste.children[i] as HTMLElement | undefined)?.scrollIntoView({ block: "nearest" });
    this.onizlemeZamanla();
  }

  private paletTusu(e: KeyboardEvent): void {
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      const n = Math.min(this.aday.length, 50);
      if (n) this.sec((this.secili + (e.key === "ArrowDown" ? 1 : n - 1)) % n);
    } else if (e.key === "Enter") {
      e.preventDefault();
      void this.calistir(this.secili);
    } else if (e.key === "Escape") {
      e.preventDefault();
      e.stopPropagation(); // Esc yalnız paleti kapatır, ekrandaki aracı değil
      this.paletKapat();
    }
  }

  /** Seçili komut parametreli ve önizlenebilirse yamaları; değilse null. */
  private yamalar(k: Komut | undefined): { sayi: number; yama: ReturnType<NonNullable<Komut["yama"]>> } | null {
    if (!k?.desen || !k.yama) return null;
    const sayi = desenSayisi(k.desen, this.girdi.value);
    return sayi === null ? null : { sayi, yama: k.yama(sayi) };
  }

  private onizlemeZamanla(): void {
    window.clearTimeout(this.onizZaman);
    const sayac = ++this.onizSayac;
    if (!this.yamalar(this.aday[this.secili])) {
      this.etkiGoster(null);
      return;
    }
    this.onizZaman = window.setTimeout(() => void this.onizle(sayac), ONIZLEME_GECIKMESI);
  }

  private async onizle(sayac: number): Promise<void> {
    if (this.onizUcusta) {
      this.onizBekleyen = true;
      return;
    }
    const y = this.yamalar(this.aday[this.secili]);
    if (!y || sayac !== this.onizSayac) return;
    this.onizUcusta = true;
    try {
      const r = await istek<DegisimYaniti>("/degistir", {
        etiket: this.girdi.value.trim(),
        yamalar: y.yama,
        onizle: true,
      });
      if (sayac === this.onizSayac && this.paletAcik()) this.etkiGoster(r.etki, "Önizleme (uygulanmadı)");
    } catch (e) {
      if (sayac === this.onizSayac) this.hataGoster(e);
    } finally {
      this.onizUcusta = false;
      if (this.onizBekleyen) {
        this.onizBekleyen = false;
        void this.onizle(this.onizSayac);
      }
    }
  }

  private async calistir(i: number): Promise<void> {
    if (this.kip.tur === "yol") {
      let yol = this.girdi.value.trim();
      if (!yol) return;
      if (!/\.3dc$/i.test(yol)) yol += ".3dc";
      if (this.kip.amac === "ac" && !(await this.birakOnayi())) return;
      await this.dene(async () => {
        const acildi = this.kip.tur === "yol" && this.kip.amac === "ac";
        if (acildi) await istek("/ac", { yol });
        else await istek("/kaydet", { yol });
        this.paletKapat();
        await this.yenile(acildi);
        if (acildi) await this.kurtarmaSor();
        this.bildir(`${acildi ? "Açıldı" : "Kaydedildi"}: ${this.durum?.yol ?? yol}`);
      });
      return;
    }
    const k = this.aday[i];
    if (!k) return;
    this.sonaEkle(k.kimlik);
    const y = this.yamalar(k);
    if (y) {
      this.onizSayac++;
      await this.dene(async () => {
        const r = await istek<DegisimYaniti>("/degistir", {
          etiket: this.girdi.value.trim(),
          yamalar: y.yama,
          onizle: false,
        });
        this.paletKapat();
        await this.sonrasi(r.etki, null);
      });
      return;
    }
    if (k.desen) {
      const sayi = desenSayisi(k.desen, this.girdi.value);
      if (sayi === null) return;
      this.paletKapat();
      await this.dene(async () => k.calistir(sayi));
      return;
    }
    this.paletKapat();
    await this.dene(async () => k.calistir());
  }

  // ---------------------------------------------------------------- etki kartı ve rozetler

  private etkiGoster(etki: EtkiSatiri[] | null, baslik = ""): void {
    this.etkiGosterilen = etki;
    this.etkiKutu.replaceChildren();
    this.etkiKutu.hidden = etki === null;
    if (!etki) return;
    const b = document.createElement("div");
    b.className = "kb-not";
    b.textContent = etki.length ? baslik : "Değişiklik yok";
    const tablo = document.createElement("table");
    for (const s of etki) {
      for (const [anahtar, f] of Object.entries(s.fark)) {
        if (f === 0) continue;
        const tr = tablo.insertRow();
        tr.insertCell().textContent = `${this.ekranAdi(s.ekran)} · ${olcuAdi(anahtar)}`;
        tr.insertCell().textContent = `${degerYaz(s.once[anahtar])} → ${degerYaz(s.sonra[anahtar])}`;
        const c = tr.insertCell();
        c.textContent = `${f < 0 ? "−" : "+"}${sayiYaz(f)}`;
        c.className = f < 0 ? "kb-eksi" : f > 0 ? "kb-arti" : "";
      }
      for (const anahtar of Object.keys(s.sonra)) {
        if (anahtar in s.fark || s.once[anahtar] === s.sonra[anahtar]) continue;
        const tr = tablo.insertRow();
        tr.insertCell().textContent = `${this.ekranAdi(s.ekran)} · ${olcuAdi(anahtar)}`;
        tr.insertCell().textContent = `${s.once[anahtar] ?? "—"} → ${s.sonra[anahtar]}`;
        tr.insertCell();
      }
    }
    if (etki.length && !tablo.rows.length) b.textContent = `${baslik}: özet değerlerde fark yok`;
    this.etkiKutu.append(b, tablo);
  }

  private hataGoster(e: unknown): void {
    this.etkiKutu.hidden = false;
    this.etkiGosterilen = null;
    const d = document.createElement("div");
    d.className = "kb-hata";
    d.textContent = e instanceof Error ? e.message : String(e);
    this.etkiKutu.replaceChildren(d);
  }

  private rozetle(etki: EtkiSatiri[] | null): void {
    for (const ekran of this.rozetli) this.kabuk.rozet(ekran, null);
    this.rozetli.clear();
    const acikEkran = /^#\/([a-z0-9_]+)/.exec(location.hash)?.[1];
    for (const s of etki ?? []) {
      if (s.ekran === acikEkran) continue; // değişiklik zaten ekranda
      const m = rozetYazisi(s);
      if (m === null || this.rozetli.has(s.ekran)) continue;
      this.kabuk.rozet(s.ekran, m);
      this.rozetli.add(s.ekran);
    }
  }

  /** Kullanıcı rozetli sekmeye girdi: haber görüldü (ekran açılırken kendi rozetini yeniden yazar). */
  private rozetGoruldu(): void {
    const ekran = /^#\/([a-z0-9_]+)/.exec(location.hash)?.[1];
    if (ekran && this.rozetli.delete(ekran)) this.kabuk.rozet(ekran, null);
  }

  private ekranAdi(ad: string): string {
    return this.sekmeler.find((s) => s.ad === ad)?.baslik ?? ad;
  }

  private bildir(metin: string, hata = false): void {
    this.bildirim.replaceChildren();
    const s = document.createElement("div");
    s.className = "kb-not";
    s.textContent = metin;
    this.bildirim.append(s);
    this.bildirim.classList.toggle("hata", hata);
    this.bildirim.setAttribute("role", hata ? "alert" : "status");
    this.bildirim.hidden = false;
    window.clearTimeout(this.bildirimZaman);
    this.bildirimZaman = window.setTimeout(() => (this.bildirim.hidden = true), hata ? 9000 : 4000);
  }

  // ---------------------------------------------------------------- işlemler

  private async dene(f: () => Promise<unknown>): Promise<void> {
    try {
      await f();
    } catch (e) {
      if (this.paletAcik()) this.hataGoster(e);
      else if (e instanceof KabukHatasi && e.kart) this.hataKartiGoster(e.kart);
      else this.bildir(e instanceof Error ? e.message : String(e), true);
    }
  }

  /** Sunucu durumu değişti: proje durumunu çek, rozetleri ve etkin ekranı tazele. */
  async yenile(ekraniTazele: boolean): Promise<void> {
    this.bagliBayat();
    this.durum = await istek<ProjeDurumu>("");
    this.cubukCiz();
    if (ekraniTazele) await this.tazele();
  }

  private async sonrasi(etki: EtkiSatiri[] | null, not: string | null): Promise<void> {
    this.rozetle(etki);
    await this.yenile(true);
    if (not) this.bildir(not);
  }

  /** Etkin ekranın kendi içinde geri alacağı adım varsa (ör. çizilmekte olan eskiz) önce o sorulur. */
  private ekranUstlendi(yon: "geri" | "ileri"): boolean {
    return !document.dispatchEvent(new CustomEvent("tezgah:geri-al", { detail: yon, cancelable: true }));
  }

  private async geriAl(): Promise<void> {
    if (this.ekranUstlendi("geri")) return;
    if (!this.durum) await this.dene(() => this.yenile(false)); // açılışta basılan tuş kaybolmasın
    const etiket = this.durum?.geri_al;
    if (!etiket) return;
    await this.dene(async () => {
      const r = await istek<DegisimYaniti>("/geri-al", {});
      await this.sonrasi(r.etki, `Geri alındı: ${etiket}`);
    });
  }

  private async yinele(): Promise<void> {
    if (this.ekranUstlendi("ileri")) return;
    if (!this.durum) await this.dene(() => this.yenile(false)); // açılışta basılan tuş kaybolmasın
    const etiket = this.durum?.yinele;
    if (!etiket) return;
    await this.dene(async () => {
      const r = await istek<DegisimYaniti>("/yinele", {});
      await this.sonrasi(r.etki, `Yinelendi: ${etiket}`);
    });
  }

  private async kaydet(farkli: boolean): Promise<void> {
    if (!this.durum) await this.dene(() => this.yenile(false)); // açılışta basılan tuş kaybolmasın
    if (!this.durum) return; // proje okunamadı: nedeni gösterildi, yanlış yere kaydetme penceresi açılmaz
    if (farkli || !this.durum?.yol) {
      this.paletAc({ tur: "yol", amac: "kaydet" });
      return;
    }
    await this.dene(async () => {
      await istek("/kaydet", {});
      await this.yenile(false);
      this.bildir(`Kaydedildi: ${this.durum?.yol ?? ""}`);
    });
  }

  /** Kaydedilmemiş değişiklik varsa sorar; true: devam et. */
  private birakOnayi(): Promise<boolean> {
    if (!this.durum?.kirli) return Promise.resolve(true);
    const kutu = document.createElement("dialog");
    kutu.className = "kb-kutu";
    kutu.setAttribute("aria-label", "Kaydedilmemiş değişiklikler");
    const p = document.createElement("p");
    p.textContent = `“${this.durum.ad}” projesinde kaydedilmemiş değişiklikler var. Devam ederseniz kaybolurlar.`;
    const eylem = document.createElement("div");
    eylem.className = "kb-eylem";
    kutu.append(p, eylem);
    document.body.append(kutu);
    return new Promise((coz) => {
      const ekle = (metin: string, deger: string, varsayilan: boolean) => {
        const b = document.createElement("button");
        b.type = "button";
        b.textContent = metin;
        if (varsayilan) b.setAttribute("data-varsayilan", "");
        b.addEventListener("click", () => kutu.close(deger));
        eylem.append(b);
        return b;
      };
      ekle("Kaydetmeden devam et", "devam", false);
      const vazgec = ekle("Vazgeç", "", true);
      kutu.addEventListener("close", () => {
        kutu.remove();
        coz(kutu.returnValue === "devam");
      });
      kutu.showModal();
      vazgec.focus();
    });
  }

  private async yeni(): Promise<void> {
    if (!(await this.birakOnayi())) return;
    await this.dene(async () => {
      await istek("/yeni", { ad: "adsız" });
      await this.sonrasi(null, null);
    });
  }

  private async ornek(ad: string): Promise<void> {
    if (!(await this.birakOnayi())) return;
    await this.dene(async () => {
      await istek(`/ornek/${encodeURIComponent(ad)}`, {});
      await this.sonrasi(null, null);
    });
  }

  private indir(): void {
    const a = document.createElement("a");
    a.href = `${ONEK}/indir`;
    a.download = "";
    document.body.append(a);
    a.click();
    a.remove();
  }

  private async dosyaYukle(): Promise<void> {
    const f = this.dosya.files?.[0];
    this.dosya.value = "";
    if (!f) return;
    await this.dene(async () => {
      const y = await fetch(`${ONEK}/yukle`, { method: "POST", body: await f.arrayBuffer() });
      if (!y.ok) {
        const j = await y.json().catch(() => ({}));
        throw new KabukHatasi(j.detail ?? `${y.status}`, kartAl(j));
      }
      await this.sonrasi(null, `Açıldı: ${f.name}`);
    });
  }

  /** Bir ekranın kendi ucundan sonra (A3 `degisiklikSonrasi`): son etkinin rozetleri ve proje çubuğu. */
  async ekranDegisti(): Promise<void> {
    this.bagliBayat();
    await this.dene(async () => {
      const imza = () => JSON.stringify([this.durum?.geri_al, this.durum?.son_etki]);
      const onceki = imza();
      this.durum = await istek<ProjeDurumu>("");
      this.cubukCiz();
      if (imza() !== onceki) this.rozetle(this.durum.son_etki); // görülmüş etki yeniden rozet olmaz
    });
  }

  // ---------------------------------------------------------------- genel kısayollar

  private tus(e: KeyboardEvent): void {
    if (!(e.ctrlKey || e.metaKey) || e.altKey) return;
    const t = e.key.toLowerCase();
    if (document.querySelector("dialog[open]")) {
      if ("kzyso".includes(t)) e.preventDefault(); // soru yanıtlanmadan proje değişmez
      return;
    }
    if (!this.menu.hidden) this.menuKapat(false);
    if (t === "k") {
      e.preventDefault();
      if (this.paletAcik()) this.paletKapat();
      else this.paletAc();
    } else if (t === "z" || t === "y") {
      if (metinOdagi(e.target)) return;
      e.preventDefault();
      const geri = t === "z" && !e.shiftKey;
      void this.hazir.then(() => (geri ? this.geriAl() : this.yinele()));
    } else if (t === "s") {
      e.preventDefault();
      const farkli = e.shiftKey;
      void this.hazir.then(() => this.kaydet(farkli));
    } else if (t === "o") {
      e.preventDefault();
      this.paletAc({ tur: "yol", amac: "ac" });
    }
  }
}

let etkin: KabukOnYuz | null = null;

/**
 * Kabuğu başlatır (A3 kabuğu açılışta bir kez çağırır). `komutlar`: etkin ekranın ve dinamik komutların
 * listesi; `tazele`: geri al / aç sonrası etkin ekranın sunucudan yeniden çekilmesi.
 */
export function baslat(kabuk: Kabuk, komutlar: () => Komut[], tazele: () => Promise<void>): void {
  if (etkin) return;
  etkin = new KabukOnYuz(kabuk, komutlar, tazele);
  etkin.baslat();
}

/** Üst çubuktaki düğme: komut paletini açar. */
export function paletiAc(): void {
  etkin?.paletAc();
}

/** Palet, menü ya da iletişim kutusu açık mı (tuşlar ekranlara gitmesin). */
export function katmanAcik(): boolean {
  return etkin?.katmanAcik() ?? false;
}

/** Ekranların durum değiştiren isteklerinden sonra (A3 `degisiklikSonrasi` aboneliği). */
export function ekranDegisti(): Promise<void> {
  return etkin ? etkin.ekranDegisti() : Promise.resolve();
}

// Sekme değildir: sunucu kabuğu sekme olarak listelemez (router ve tuş yok), bu modül yalnız A3 kaydına uyar.
const ekran: EkranModulu = {
  ad: "kabuk",
  baslik: "Proje",
  async ac() {
    /* sekme açılmaz */
  },
  kapat() {
    /* sekme kapanmaz */
  },
};

export default ekran;
