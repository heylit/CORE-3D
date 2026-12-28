// A3 — Tezgah kabuğu: üst sekmeler (/api/ekranlar ∩ src/ekranlar/*.ts), adres (#/<ad>?secim),
// sekme tuşları, Ctrl K komut paleti, animasyon döngüsü ve test kancası. Ekrana özgü kod src/ekranlar/'dadır.

import "./stil.css";

import { SunucuHatasi, degisiklikSonrasi, ekranApi } from "./api";
import { ekranlariSirala, kayitliModuller, kisayolDogrula } from "./ekranlar/kayit";
import type { EkranModulu, Kabuk, Komut, Sekme, SunucuEkrani } from "./ekranlar/tip";
import type { TezgahKanca } from "./kanca";
import { kanitlarCiz } from "./paneller";
import { Sahne } from "./sahne";
import { Serit } from "./serit";
import type { Nokta3 } from "./tipler";

const $ = <T extends HTMLElement = HTMLElement>(s: string) => document.querySelector<T>(s)!;

const sahne = new Sahne($("#gorunum"));
const serit = new Serit($<HTMLCanvasElement>("#seritTuval"));

let sekmeler: Sekme[] = [];
let etkin: Sekme | null = null;
let aciliyor = false; // etkin ekranın ac()'ı sürüyor
let acilis = 0; // yarışan sekme değişimlerinde yalnız sonuncusu geçerli
let kabukHazir = false;
let dinamikKomutlar: Komut[] = [];
/** SPEC 37 kabuğu (src/ekranlar/kabuk.ts): proje çubuğu, komut paleti ve Ctrl kısayolları. */
let kabukModulu: typeof import("./ekranlar/kabuk") | null = null;
const rozetler = new Map<string, string>();

// --------------------------------------------------------------------- test kancası

/** SPEC 24 kanca alanları freze ekranının kancasına (window.__tezgah.freze) gider. */
function freze<T>(alan: string, yedek: T): T {
  const f = (kanca.freze as Record<string, unknown> | undefined)?.[alan];
  return typeof f === "function" ? (f as () => T)() : yedek;
}

const kanca: TezgahKanca = {
  get hazir() {
    if (!kabukHazir || !etkin || aciliyor) return false;
    // Adres başka ekranı gösteriyorsa (hashchange henüz işlenmedi) önceki ekranın sinyali geçmez.
    const a = adresCoz();
    if (a && a.ad !== etkin.ad) return false;
    const h = (kanca[etkin.ad] as Record<string, unknown> | undefined)?.hazir;
    return h === undefined ? true : h === true;
  },
  hayaletKonum: () => freze<Nokta3 | null>("hayaletKonum", null),
  dro: () => freze<Nokta3>("dro", [0, 0, 0]),
  zaman: () => freze("zaman", 0),
  gcodeSatirSayisi: () => freze("gcodeSatirSayisi", 0),
  toplamSure: () => freze("toplamSure", 0),
  yuzey: () => freze<Float32Array | null>("yuzey", null),
  katmanlar: () => sahne.katmanlar(),
};
window.__tezgah = kanca;

/** Ekranın e2e kancası (window.__tezgah.<ad>). */
function ekranKancasi(ad: string): Record<string, unknown> {
  let k = kanca[ad] as Record<string, unknown> | undefined;
  if (!k) {
    k = {};
    kanca[ad] = k;
  }
  return k;
}

// --------------------------------------------------------------------- kabuk servisleri

function kabukFor(ad: string): Kabuk {
  return {
    sahne,
    serit,
    kanitlar: (k) => kanitlarCiz($("#bolme"), k),
    mufettis: (alan) => $("#mufettis").replaceChildren(alan),
    komut: (k) => {
      if (k.kisayol) kisayolDogrula(k.kisayol);
      dinamikKomutlar = dinamikKomutlar.filter((d) => d.kimlik !== k.kimlik).concat({ ...k, ekran: k.ekran ?? ad });
    },
    git: (adres) => {
      location.hash = adres.startsWith("#") ? adres : `#${adres}`;
    },
    rozet: (ekran, metin) => {
      if (metin === null) rozetler.delete(ekran);
      else rozetler.set(ekran, metin);
      sekmeleriCiz();
    },
    kanca: ekranKancasi(ad),
    api: ekranApi(ad),
  };
}

/** Ekranın kendi kısayolları kabuğunkilerle çakışamaz (§3: yüklemede Error). */
function komutKisayollari(m: EkranModulu): void {
  for (const k of m.komutlar?.() ?? []) if (k.kisayol) kisayolDogrula(k.kisayol);
}

// --------------------------------------------------------------------- sekmeler ve adres

function sekmeleriCiz(): void {
  const nav = $("#alanlar");
  nav.replaceChildren();
  for (const s of sekmeler) {
    const b = document.createElement("button");
    b.setAttribute("role", "tab");
    b.setAttribute("data-testid", "ekran-sekmesi");
    b.dataset.ekran = s.ad;
    b.setAttribute("aria-selected", String(etkin?.ad === s.ad));
    // SPEC 37 e2e işaretleri: içteki `sekme` (data-ekran) ve onun içindeki `rozet`.
    const ic = document.createElement("span");
    ic.setAttribute("data-testid", "sekme");
    ic.dataset.ekran = s.ad;
    ic.textContent = s.baslik;
    const rozet = rozetler.get(s.ad);
    if (rozet) {
      const r = document.createElement("span");
      r.className = "rozet";
      r.setAttribute("data-testid", "rozet");
      r.textContent = rozet;
      ic.append(" ", r);
    }
    b.append(ic);
    if (s.tus) b.title = `${s.baslik} (${s.tus})`;
    if (!s.acik) {
      b.setAttribute("aria-disabled", "true");
      b.title = s.neden ?? "Kullanılamıyor";
    } else b.addEventListener("click", () => git(s.ad));
    nav.append(b);
  }
}

function git(ad: string, secim?: string): void {
  location.hash = `#/${ad}${secim ? `?${secim}` : ""}`;
}

function adresCoz(): { ad: string; secim?: string } | null {
  const m = /^#\/([a-z][a-z0-9_]*)(?:\?(.*))?$/.exec(location.hash);
  return m ? { ad: m[1], secim: m[2] } : null;
}

/** Ekran alanlarını boşaltır (bir ekranın çizdiği paneller sonrakine kalmasın). */
function alanlariBosalt(): void {
  for (const id of ["sol", "mufettis", "sekmeler", "bolme", "hudBaslik", "hudKatman", "hudDro", "hudUyari"]) {
    $(`#${id}`).replaceChildren();
  }
  $("#saat").innerHTML = "0:00 <span>/ 0:00</span>";
  delete $("#uygulama").dataset.serit; // şeridi olmayan ekran ac()'ında "yok" yazar
}

/** Sol panelde açılamama nedeni ve yeniden deneme düğmesi. */
function hataGoster(metin: string, yenidenDene: () => void): void {
  const d = document.createElement("div");
  d.className = "acilis-hatasi";
  d.setAttribute("role", "alert");
  const p = document.createElement("p");
  p.textContent = metin;
  const b = document.createElement("button");
  b.type = "button";
  b.className = "dugme";
  b.textContent = "Yeniden dene";
  b.addEventListener("click", yenidenDene);
  d.append(p, b);
  $("#sol").replaceChildren(d);
}

/** Ekran açılırken boş panel yerine bekleme satırı; ekran kendi panelini çizince kalkar. */
function bekletGoster(s: Sekme): void {
  const d = document.createElement("div");
  d.className = "acilis-bekle";
  d.setAttribute("role", "status");
  d.textContent = `${s.baslik} yükleniyor…`;
  $("#sol").replaceChildren(d);
}

async function adresiUygula(): Promise<void> {
  const a = adresCoz();
  const hedef = a ? sekmeler.find((s) => s.ad === a.ad && s.acik) : undefined;
  if (!hedef) {
    const ilk = sekmeler.find((s) => s.acik);
    if (!ilk) return;
    history.replaceState(null, "", `#/${ilk.ad}`);
    if (etkin?.ad !== ilk.ad) await ac(ilk);
    return;
  }
  if (etkin?.ad === hedef.ad) {
    if (a?.secim) hedef.modul?.sec?.(new URLSearchParams(a.secim).get("is") ?? a.secim);
    return;
  }
  await ac(hedef, a?.secim);
}

async function ac(s: Sekme, secim?: string): Promise<void> {
  const no = ++acilis;
  if (etkin) {
    etkin.modul?.kapat();
    sahne.katmanBirak(etkin.ad); // ekran unutsa da katmanı kalkar
    const onceki = etkin.ad;
    dinamikKomutlar = dinamikKomutlar.filter((k) => k.ekran !== onceki);
  }
  alanlariBosalt();
  bekletGoster(s);
  etkin = s;
  sekmeleriCiz();
  aciliyor = true;
  try {
    await s.modul!.ac($("#sol"), kabukFor(s.ad), secim);
  } catch (e) {
    if (no !== acilis) return;
    hataGoster(`${s.baslik} açılamadı: ${e instanceof SunucuHatasi ? e.message : String(e)}`, () => void ac(s, secim));
  } finally {
    if (no === acilis) aciliyor = false; // yalnız son açılış bayrağı indirir
  }
}

// --------------------------------------------------------------------- komutlar

function paletKomutlari(): Komut[] {
  return [...(etkin?.modul?.komutlar?.() ?? []), ...dinamikKomutlar.filter((k) => k.ekran === etkin?.ad)];
}

$("#komutDugme").addEventListener("click", () => kabukModulu?.paletiAc());

// --------------------------------------------------------------------- klavye (kabuk)

// Ekranlarınkinden önce kurulur: açık palet ya da iletişim kutusu varken tuşlar ekranlara gitmez.
document.addEventListener("keydown", (e) => {
  if (kabukModulu?.katmanAcik()) {
    e.stopImmediatePropagation();
    return;
  }
  if (e.ctrlKey || e.metaKey || e.altKey) return; // Ctrl K/Z/Y/S/O kabuğundur
  const hedef = e.target as HTMLElement;
  if (hedef.matches("input, textarea, select") || hedef.isContentEditable) return;
  if (/^[0-9]$/.test(e.key)) {
    const s = sekmeler.find((x) => x.tus === e.key);
    if (s?.acik) {
      e.preventDefault();
      e.stopImmediatePropagation();
      git(s.ad);
    }
  }
});

// --------------------------------------------------------------------- döngü ve kurulum

function dongu(simdi: number): void {
  etkin?.modul?.kare?.(simdi / 1000);
  requestAnimationFrame(dongu);
}

/** SPEC 37 kabuğu bir kez başlatılır; ekranların değişiklikleri ona bildirilir. */
async function projeKabugunuBaslat(): Promise<void> {
  const m = await import("./ekranlar/kabuk");
  kabukModulu = m;
  m.baslat(kabukFor("kabuk"), paletKomutlari, async () => {
    await etkin?.modul?.tazele?.();
  });
  degisiklikSonrasi(() => void m.ekranDegisti());
}

async function basla(): Promise<void> {
  setTimeout(() => $("#ipucu").style.setProperty("opacity", "0"), 7000);
  try {
    const moduller = kayitliModuller();
    for (const m of moduller) komutKisayollari(m);
    const r = await fetch("/api/ekranlar");
    if (!r.ok) throw new SunucuHatasi(r.status, `${r.status} ${r.statusText}`);
    const sunucu: SunucuEkrani[] = (await r.json()).ekranlar;
    const adlar = new Set(sunucu.map((s) => s.ad));
    for (const m of moduller) {
      if (!adlar.has(m.ad) && m.ad !== "kabuk") console.warn(`Tezgah: '${m.ad}' ekranının ön yüzü var ama sunucuda yok; gösterilmiyor.`);
    }
    sekmeler = ekranlariSirala(sunucu, moduller);
    sekmeleriCiz();
    addEventListener("hashchange", () => void adresiUygula());
    await projeKabugunuBaslat();
    await adresiUygula();
    kabukHazir = true;
  } catch (e) {
    hataGoster(`Sunucuya ulaşılamadı. Tezgah penceresi açık mı? (${String(e)})`, () => location.reload());
  }
  requestAnimationFrame(dongu);
}

void basla();
