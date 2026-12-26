// SPEC 62 §4 — ölçü sürükleme: gecikmeli (debounce) istek ve sıra numarası. Sürüklendikçe POST /surukle
// önizleme isteği gider; yalnız en son gönderilen isteğin yanıtı kullanılır (komut.ts yanitGecerliMi).
// Bırakınca model /api/ekran/model/ PUT ile yazılır (geri al SPEC 37 kabuğunda). Saf kısımlar vitest ile
// sınanır; zamanlayıcı dışarıdan verilebilir.

//
// Model ekranının sözleşmesi (uçtan uca testler buna dayanır):
// - Eskiz açık değilken ve araç seçili değilken seçili adımın her tutamağı sahnenin üstünde bir düğmedir:
//   data-testid="olcu-tutamak", data-adim, data-olcu, data-deger (gösterilen sayı); kilitliyse aria-disabled="true"
//   ve title nedeni söyler. Düğmenin merkezi tutamağın dünya konumunun ekran izidir.
// - Fareyle sürükleme eksen boyuncadır; değer `adimla` ile yuvarlanır (Shift 0.1, Ctrl 1, yoksa 0.5 mm).
//   Sürüklerken katı ve fark paneli önizlenir, sunucudaki model değişmez. Bırakınca tek geri al kaydıyla
//   yazılır; Esc vazgeçer ve eski katı geri gelir. Klavye: tutamak odaktayken ok yukarı / aşağı bir adım
//   değiştirir (önizleme), Enter yazar, Esc vazgeçer.
// - Müfettişte fark paneli: data-testid="fark-paneli"; içinde fark-degisen (değişen ölçü ya da parametre, eski →
//   yeni), fark-sure (data-dt = Δt [s]), fark-islem satırları (data-durum, data-anahtar; "ayni" yazılmaz) ve plan
//   yapılamadıysa fark-hata. Panel sürükleme bitince kalır; başka bir değişiklikte ya da adım seçiminde kalkar.
// - Kanca window.__tezgah.model: tutamaklar() → [{adim, olcu, deger, px: [x, y], eksenPx: [x, y]}] (px: sayfa
//   pikseli; eksenPx: ölçü 1 mm artınca pikselin kayması), surukleniyor() → boolean.

export const GECIKME_MS = 150;

type V3 = readonly [number, number, number];

export interface Zamanlayici {
  kur(f: () => void, ms: number): number;
  sil(kimlik: number): void;
}

/** setTimeout / clearTimeout ile varsayılan zamanlayıcı. */
export const PENCERE_ZAMANLAYICI: Zamanlayici = {
  kur: (f, ms) => setTimeout(f, ms) as unknown as number,
  sil: (k) => clearTimeout(k),
};

/**
 * Gecikmeli çağrı: `cagir(x)` her seferinde bekleyen çağrıyı iptal eder; son çağrıdan `ms` sonra yalnız son
 * argümanla `f` bir kez çalışır. `hemen()` bekleyeni beklemeden çalıştırır (bırakma anı), `iptal()` siler.
 */
export interface Geciktirilmis<A> {
  cagir(a: A): void;
  hemen(): void;
  iptal(): void;
  readonly bekliyor: boolean;
}

export function geciktir<A>(
  _f: (a: A) => void,
  _ms: number = GECIKME_MS,
  _z: Zamanlayici = PENCERE_ZAMANLAYICI,
): Geciktirilmis<A> {
  throw new Error("SPEC 62: geciktir uygulanmadı");
}

/** Sıra sayacı: `yeni()` artan sıra numarası verir; `gecerli(s)` s en son verilen numara mı. */
export class SiraSayaci {
  yeni(): number {
    throw new Error("SPEC 62: SiraSayaci uygulanmadı");
  }
  gecerli(_s: number): boolean {
    throw new Error("SPEC 62: SiraSayaci uygulanmadı");
  }
}

/** Sürükleme adımı [mm] (Karar 5): Shift 0.1, Ctrl 1, yoksa 0.5. İkisi birden basılıysa Shift geçerlidir. */
export function surukleAdimi(_tuslar: { shift: boolean; ctrl: boolean }): number {
  throw new Error("SPEC 62: surukleAdimi uygulanmadı");
}

/** Değeri adımın en yakın katına yuvarlar; sonuç en az bir adımdır ve kayan nokta kuyruğu taşımaz (0.3, 0.30000000000000004 değil). */
export function adimla(_deger: number, _adim: number): number {
  throw new Error("SPEC 62: adimla uygulanmadı");
}

/**
 * Fare ışınına (o + t·d) en yakın eksen noktasının (taban + s·yon) s değeri [mm]. `yon` birim, `d` herhangi boyda.
 * Işın eksene paralelse (sin açı < 1e-3) null: o bakışta ölçü sürüklenemez.
 */
export function eksenKonumu(_o: V3, _d: V3, _taban: V3, _yon: V3): number | null {
  throw new Error("SPEC 62: eksenKonumu uygulanmadı");
}
