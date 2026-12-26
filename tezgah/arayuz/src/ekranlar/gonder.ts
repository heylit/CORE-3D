// SPEC 63 — tezgâha gönderme penceresi: programı tezgâhın okuduğu klasöre dosya olarak yazar.
// Bütün denetimler sunucudadır (atolye.dnc); pencere sonucu gösterir ve kullanıcının onayını alır.

import "./gonder.css";
import type { EkranApi } from "./tip";

interface Tezgah {
  ad: string;
  /** Tanım okunamadı ya da klasör bağlı değil: gönderilemez. */
  hata: string | null;
  klasor?: string;
  kontrolor?: string;
  program_no?: [number, number];
}

interface Kontrolor {
  kontrolor: string;
  rpm_max: number;
  feed_max: number;
  tool_slots: number | null;
  /** Dilde takım değişiminden önce makine Z'sine çekilme satırı var. */
  cekilme: boolean;
}

interface Takim {
  T: number;
  ad: string;
  kesici_boy: number;
  boy: number | null;
}

/** Bu işi bu tezgâha gönderirken hangi ölçüler girilmeli. */
interface OlcuIstegi {
  takimlar: Takim[];
  boy_gerekli: boolean;
  sifir_gerekli: boolean;
  wcs: string;
}

interface Olcu {
  boylar: Record<string, number>;
  sifir: [number, number, number] | null;
}

interface Onizleme {
  yol: string;
  ozet: string;
  metin: string;
  hedefte: "yok" | "ayni" | "farkli";
  uyarilar: string[];
  dogrulanmis: boolean;
  eksikler: string[];
}

interface GonderimKaydi {
  zaman: string;
  operator: string;
  hedef: string;
  sonuc: "yazildi" | "ayni" | "ezildi";
  program: { ad: string };
  profil: { ad: string };
}

const KONTROLOR_ADI: Record<string, string> = {
  fanuc: "Fanuc",
  haas: "Haas",
  grbl: "GRBL",
  sinumerik: "Siemens Sinumerik",
  heidenhain: "Heidenhain",
};
const SONUC: Record<GonderimKaydi["sonuc"], string> = {
  yazildi: "yazıldı",
  ayni: "zaten aynıydı",
  ezildi: "eskisinin yerine yazıldı",
};
const HATIRLA = "tezgah.gonder";

const hataMetni = (e: unknown) => (e instanceof Error ? e.message : String(e));

function el<T extends keyof HTMLElementTagNameMap>(
  tur: T,
  ozellik: Partial<HTMLElementTagNameMap[T]> = {},
  ...cocuk: (Node | string)[]
): HTMLElementTagNameMap[T] {
  const e = Object.assign(document.createElement(tur), ozellik);
  e.append(...cocuk);
  return e;
}

function dugme(metin: string, testid: string, f: () => void, sinif = ""): HTMLButtonElement {
  const b = el("button", { type: "button", className: sinif, textContent: metin });
  b.dataset.testid = testid;
  b.addEventListener("click", f);
  return b;
}

function alan(etiket: string, girdi: HTMLElement, testid: string, not = "", genis = false): HTMLLabelElement {
  girdi.dataset.testid = testid;
  const l = el("label", { className: genis ? "genis" : "" }, etiket, girdi);
  if (not) l.append(el("small", { textContent: not }));
  return l;
}

function kutuCiz(durum: "tamam" | "uyari" | "hata", baslik: string, satirlar: string[], testid: string): HTMLElement {
  const d = el("div", { className: `uyari-kutu ${durum}` }, el("b", { textContent: baslik }));
  if (satirlar.length === 1) d.append(satirlar[0]);
  else if (satirlar.length) d.append(el("ul", {}, ...satirlar.map((s) => el("li", { textContent: s }))));
  if (durum === "hata") d.setAttribute("role", "alert");
  d.dataset.testid = testid;
  return d;
}

/** Son kullanılan tezgâh ve operatör; tarayıcı depolamayı kapattıysa boş. */
function hatirla(yaz?: { tezgah: string; operator: string }): { tezgah?: string; operator?: string } {
  try {
    if (yaz) localStorage.setItem(HATIRLA, JSON.stringify(yaz));
    return JSON.parse(localStorage.getItem(HATIRLA) ?? "{}");
  } catch {
    return {};
  }
}

/** Bu tezgâhta bu iş için son girilen ölçüler; onay kutusu yeniden kontrol ettirir. */
function olcuHatirla(tezgah: string, is: string, yaz?: Olcu): Partial<Olcu> {
  const anahtar = `${HATIRLA}.olcu.${tezgah}.${is}`;
  try {
    if (yaz) localStorage.setItem(anahtar, JSON.stringify(yaz));
    return JSON.parse(localStorage.getItem(anahtar) ?? "{}");
  } catch {
    return {};
  }
}

const EKSENLER = ["x", "y", "z"] as const;
const olcuGirdisi = (deger: number | null | undefined) => el("input", { type: "number", step: "any", value: deger == null ? "" : String(deger) });

/** Gönderme penceresini açar. `is`: açık işin adı; `api`: freze ekranının istemcisi. */
export function gonderPenceresi(is: string, isBasligi: string, api: EkranApi): void {
  const kutu = el("dialog", { className: "kb-kutu gn-kutu" });
  kutu.dataset.testid = "gonder-kutu";
  kutu.setAttribute("aria-label", "Tezgâha gönder");
  kutu.addEventListener("close", () => kutu.remove());
  document.body.append(kutu);
  kutu.showModal();
  const kapat = () => kutu.close();

  async function ac(secili?: string): Promise<void> {
    kutu.replaceChildren(el("p", { textContent: "Tezgâhlar yükleniyor…" }));
    try {
      const { tezgahlar, kontrolorler } = await api.getJson<{ tezgahlar: Tezgah[]; kontrolorler: Kontrolor[] }>("gonder/hedefler");
      if (tezgahlar.length) gonderFormu(tezgahlar, kontrolorler, secili);
      else tezgahFormu(kontrolorler, false);
    } catch (e) {
      kutu.replaceChildren(
        kutuCiz("hata", "Tezgâh listesi okunamadı", [hataMetni(e)], "gonder-hata"),
        el("div", { className: "kb-eylem" }, dugme("Kapat", "gonder-kapat", kapat)),
      );
    }
  }

  // ------------------------------------------------------------------- tezgâh ekleme

  function tezgahFormu(kontrolorler: Kontrolor[], geri: boolean): void {
    const ad = el("input", { type: "text", maxLength: 32, autocomplete: "off", placeholder: "DIK-1" });
    const kontrolor = el("select", {}, ...kontrolorler.map((k) => el("option", { value: k.kontrolor, textContent: KONTROLOR_ADI[k.kontrolor] ?? k.kontrolor })));
    const klasor = el("input", { type: "text", autocomplete: "off", spellcheck: false, placeholder: "E:\\ ya da \\\\sunucu\\programlar" });
    const sayi = () => el("input", { type: "number", min: "1", step: "any" });
    const [rpm, F, yuva] = [sayi(), sayi(), sayi()];
    const kurs = EKSENLER.map((e) => [e, olcuGirdisi(null), olcuGirdisi(null)] as const);
    const cekilme = olcuGirdisi(null);
    const cekilmeAlani = alan("Takım değişim Z'si (G53)", cekilme, "tezgah-cekilme", "Takım değişmeden önce çekilinen makine Z'si, çoğu tezgâhta 0", true);
    const doldur = () => {
      const k = kontrolorler.find((x) => x.kontrolor === kontrolor.value);
      rpm.value = String(k?.rpm_max ?? "");
      F.value = String(k?.feed_max ?? "");
      yuva.value = String(k?.tool_slots ?? "");
      cekilmeAlani.hidden = !k?.cekilme;
    };
    kontrolor.addEventListener("change", doldur);
    doldur();
    const hata = el("div");
    const kaydet = dugme("Tezgâhı ekle", "tezgah-kaydet", async () => {
      kaydet.disabled = true;
      try {
        const dolu = kurs.flatMap(([, a, b]) => [a, b]).filter((g) => g.value.trim() !== "").length;
        if (dolu !== 0 && dolu !== 6) throw new Error("Eksen kursunun altı değerini de girin ya da hepsini boş bırakın.");
        const z = cekilmeAlani.hidden || cekilme.value.trim() === "" ? null : cekilme.valueAsNumber;
        if (z !== null && dolu === 0) throw new Error("Takım değişim Z'si için eksen kursunu da girin.");
        const t = await api.postJson<Tezgah>("gonder/hedef", {
          ad: ad.value,
          kontrolor: kontrolor.value,
          klasor: klasor.value,
          rpm_max: rpm.valueAsNumber,
          feed_max: F.valueAsNumber,
          tool_slots: yuva.value.trim() === "" ? null : yuva.valueAsNumber,
          kurs: dolu ? Object.fromEntries(kurs.map(([e, a, b]) => [e, [a.valueAsNumber, b.valueAsNumber]])) : null,
          tool_change_z: z,
        });
        await ac(t.ad);
      } catch (e) {
        hata.replaceChildren(kutuCiz("hata", "Tezgâh eklenmedi", [hataMetni(e)], "gonder-hata"));
      } finally {
        kaydet.disabled = false;
      }
    }, "birincil");
    kutu.replaceChildren(
      el("h2", { textContent: "Tezgâh ekle" }),
      el("p", { className: "gn-alt", textContent: "Program, tezgâhın okuduğu klasöre dosya olarak yazılır: USB bellek, paylaşılan ağ klasörü ya da DNC klasörü." }),
      el(
        "div",
        { className: "gn-form" },
        alan("Tezgâh adı", ad, "tezgah-ad", "İngilizce harf, rakam, - ve _"),
        alan("Kontrol ünitesi", kontrolor, "tezgah-kontrolor"),
        alan("Hedef klasör (tam yol)", klasor, "tezgah-klasor", "", true),
        alan("En yüksek devir (dev/dk)", rpm, "tezgah-rpm"),
        alan("En yüksek ilerleme (mm/dk)", F, "tezgah-feed"),
        alan("Takım yuvası sayısı", yuva, "tezgah-yuva", "Magazin yoksa boş bırakın"),
      ),
      el("h3", { textContent: "Eksen kursu (makine koordinatı, mm)" }),
      el("p", { className: "gn-alt", textContent: "Girerseniz her gönderimde takım boyları ve iş sıfırı sorulur, hareketlerin kursa sığdığı denetlenir. Boş bırakırsanız bu denetim yapılmaz." }),
      el(
        "div",
        { className: "gn-form" },
        ...kurs.flatMap(([e, a, b]) => [
          alan(`${e.toUpperCase()} en az`, a, `tezgah-${e}-min`),
          alan(`${e.toUpperCase()} en çok`, b, `tezgah-${e}-max`),
        ]),
        cekilmeAlani,
      ),
      kutuCiz("uyari", "Sınırları tezgâhın kılavuzundan girin", ["Dolu gelen sayılar örnektir, sizin tezgâhınızın değerleri değildir. Yeni tezgâh “doğrulanmamış” olarak kaydedilir."], "tezgah-uyari"),
      hata,
      el("div", { className: "kb-eylem" }, dugme("Vazgeç", "tezgah-vazgec", () => (geri ? void ac() : kapat())), kaydet),
    );
    ad.focus();
  }

  // ------------------------------------------------------------------- gönderme

  function gonderFormu(tezgahlar: Tezgah[], kontrolorler: Kontrolor[], secili?: string): void {
    const son = hatirla();
    const tezgah = el("select", {}, ...tezgahlar.map((t) => el("option", { value: t.ad, textContent: t.kontrolor ? `${t.ad} (${KONTROLOR_ADI[t.kontrolor] ?? t.kontrolor})` : t.ad })));
    const istenen = secili ?? son.tezgah;
    if (tezgahlar.some((t) => t.ad === istenen)) tezgah.value = istenen!;
    const operator = el("input", { type: "text", value: son.operator ?? "", autocomplete: "off" });
    const no = el("input", { type: "number", min: "1", step: "1", value: "1" });
    const ad = el("input", { type: "text", autocomplete: "off", spellcheck: false, placeholder: "boş: program numarasından" });
    const adAlani = alan("Dosya adı", ad, "gonder-ad", "Uzantısız; isteğe bağlı");
    const noNotu = el("small");
    const noAlani = alan("Program numarası", no, "gonder-no");
    noAlani.append(noNotu);
    const sonuc = el("div");
    sonuc.setAttribute("aria-live", "polite");
    const olcuYeri = el("div");
    let istek: OlcuIstegi | null = null; // seçili tezgâhın istediği ölçüler
    let boyGirdi = new Map<number, HTMLInputElement>();
    let sifirGirdi: HTMLInputElement[] = [];
    let hazir: { o: Onizleme; olcu: Olcu | null; onay: HTMLInputElement; ez: HTMLInputElement | null; gerekce: HTMLInputElement | null } | null = null;
    let sira = 0; // yarışan önizlemelerde yalnız sonuncusu gösterilir
    let bekle = 0;
    let gonderiliyor = false;

    const dosyaAdi = () => (adAlani.hidden || ad.value.trim() === "" ? null : ad.value.trim());

    /** Girilen ölçüler; gerekmiyorsa null, eksikse undefined. */
    const olcuOku = (): Olcu | null | undefined => {
      if (!istek?.boy_gerekli) return null;
      const boylar = [...boyGirdi].map(([T, g]) => [T, g.valueAsNumber] as const);
      const sifir = sifirGirdi.map((g) => g.valueAsNumber);
      if (boylar.some(([, L]) => !Number.isFinite(L)) || sifir.some((v) => !Number.isFinite(v))) return undefined;
      return { boylar: Object.fromEntries(boylar), sifir: istek.sifir_gerekli ? (sifir as [number, number, number]) : null };
    };

    /** Seçili tezgâh takım boyu ya da iş sıfırı istiyorsa girdilerini çizer. */
    function olcuCiz(t: Tezgah, i: OlcuIstegi): void {
      istek = i;
      boyGirdi = new Map();
      sifirGirdi = [];
      olcuYeri.replaceChildren();
      if (!i.boy_gerekli) return;
      const son = olcuHatirla(t.ad, is);
      const grbl = t.kontrolor === "grbl";
      const boyAlanlari = i.takimlar.map((k) => {
        const g = olcuGirdisi(son.boylar?.[k.T] ?? k.boy);
        boyGirdi.set(k.T, g);
        return alan(`T${k.T} · ${k.ad}`, g, `gonder-boy-${k.T}`);
      });
      olcuYeri.append(
        el("h3", { textContent: "Takım boyları (mm)" }),
        el("p", { className: "gn-alt", textContent: "İş mili ölçü hattından takım ucuna. Tezgâhın takım boyu tablosundaki değerlerle aynı olmalı." }),
        el("div", { className: "gn-form" }, ...boyAlanlari),
      );
      if (i.sifir_gerekli) {
        sifirGirdi = EKSENLER.map((_, n) => olcuGirdisi(son.sifir?.[n]));
        olcuYeri.append(
          el("h3", { textContent: `İş sıfırı ${i.wcs} (makine koordinatı, mm)` }),
          el("p", {
            className: "gn-alt",
            textContent: grbl
              ? `Z'yi ilk takım (T${i.takimlar[0].T}) takılıyken ölçün; diğer takımların boy farkı programa yazılır.`
              : `Tezgâhın ${i.wcs} satırındaki değerler.`,
          }),
          el("div", { className: "gn-form uc" }, ...EKSENLER.map((e, n) => alan(e.toUpperCase(), sifirGirdi[n], `gonder-sifir-${e}`))),
        );
      }
      for (const g of [...boyGirdi.values(), ...sifirGirdi]) g.addEventListener("input", () => degisti(350));
    }

    const tamam = () =>
      !gonderiliyor &&
      hazir !== null &&
      hazir.onay.checked &&
      operator.value.trim() !== "" &&
      (hazir.ez === null || (hazir.ez.checked && hazir.gerekce!.value.trim() !== ""));

    const gonder = dugme("Dosyayı gönder", "gonder-onayla", async () => {
      if (!tamam()) return;
      const { o, olcu, ez, gerekce } = hazir!;
      gonderiliyor = true;
      yenile();
      try {
        const y = await api.postJson<{ yol: string; sonuc: GonderimKaydi["sonuc"] }>(`${encodeURIComponent(is)}/gonder`, {
          tezgah: tezgah.value,
          operator: operator.value.trim(),
          program_no: no.valueAsNumber,
          ad: dosyaAdi(),
          ezme: ez !== null,
          gerekce: gerekce?.value.trim() ?? "",
          ozet: o.ozet,
          olcu,
        });
        if (olcu) olcuHatirla(tezgah.value, is, olcu);
        hatirla({ tezgah: tezgah.value, operator: operator.value.trim() });
        bitti(y.yol, y.sonuc, o.dogrulanmis);
      } catch (e) {
        gonderiliyor = false;
        hazir = null; // onay düşer: hedef ya da program değişmiş olabilir
        sonuc.replaceChildren(
          kutuCiz("hata", "Dosya gönderilmedi", [hataMetni(e)], "gonder-hata"),
          dugme("Yeniden denetle", "gonder-yeniden", () => void onizle()),
        );
        yenile();
      }
    }, "birincil");
    const yenile = () => {
      gonder.disabled = !tamam();
      for (const g of [tezgah, operator, no, ad, ...boyGirdi.values(), ...sifirGirdi]) g.disabled = gonderiliyor;
    };

    /** Girdi değişti: eski önizleme ve onay hemen düşer, yenisi istenir. */
    const degisti = (gecikme: number) => {
      hazir = null;
      sira++;
      yenile();
      sonuc.replaceChildren(el("p", { className: "gn-alt", textContent: "Program denetleniyor…" }));
      window.clearTimeout(bekle);
      bekle = window.setTimeout(() => void onizle(), gecikme);
    };

    async function onizle(): Promise<void> {
      const n = ++sira;
      const t = tezgahlar.find((x) => x.ad === tezgah.value)!;
      adAlani.hidden = t.kontrolor === "fanuc" || t.kontrolor === "haas"; // adı program numarası belirler
      noNotu.textContent = t.program_no ? `${t.program_no[0]} – ${t.program_no[1]}` : "";
      if (t.hata) {
        sonuc.replaceChildren(kutuCiz("hata", "Bu tezgâha gönderilemiyor", [t.hata], "gonder-hata"));
        return;
      }
      if (!Number.isInteger(no.valueAsNumber)) {
        sonuc.replaceChildren(kutuCiz("hata", "Program numarası gerekli", ["Tam sayı girin."], "gonder-hata"));
        return;
      }
      if (istek === null) {
        try {
          const i = await api.getJson<OlcuIstegi>(`${encodeURIComponent(is)}/gonder/olcu?${new URLSearchParams({ tezgah: t.ad })}`);
          if (n !== sira || !kutu.open) return;
          olcuCiz(t, i);
        } catch (e) {
          if (n === sira && kutu.open) sonuc.replaceChildren(kutuCiz("hata", "Takım bilgisi okunamadı", [hataMetni(e)], "gonder-hata"));
          return;
        }
      }
      const olcu = olcuOku();
      if (olcu === undefined) {
        sonuc.replaceChildren(kutuCiz("uyari", "Ölçüler eksik", ["Program denetlenmeden önce yukarıdaki bütün ölçüleri girin."], "gonder-olcu-eksik"));
        return;
      }
      const q = new URLSearchParams({ tezgah: t.ad, program_no: String(no.valueAsNumber) });
      const a = dosyaAdi();
      if (a !== null) q.set("dosya_adi", a);
      if (olcu) q.set("olcu", JSON.stringify(olcu));
      try {
        const o = await api.getJson<Onizleme>(`${encodeURIComponent(is)}/gonder/onizle?${q}`);
        if (n === sira && kutu.open) onizlemeCiz(o, olcu);
      } catch (e) {
        if (n === sira && kutu.open)
          sonuc.replaceChildren(kutuCiz("hata", "Program denetimden geçmedi, gönderilemez", [hataMetni(e)], "gonder-hata"));
      }
    }

    function onizlemeCiz(o: Onizleme, olcu: Olcu | null): void {
      const kutular: HTMLElement[] = [];
      if (!o.dogrulanmis)
        kutular.push(
          kutuCiz(
            "hata",
            "DOĞRULANMAMIŞ PROFİL",
            ["Bu tezgâhın G-code çıktısı gerçek tezgâhta denenmedi. İlk parçayı parça üstünde, havada ve tek satır kipinde çalıştırın."],
            "gonder-dogrulanmamis",
          ),
        );
      const uyarilar = [...o.uyarilar, ...o.eksikler];
      if (uyarilar.length) kutular.push(kutuCiz("uyari", "Uyarılar", uyarilar, "gonder-uyarilar"));
      const onay = el("input", { type: "checkbox" });
      onay.dataset.testid = "gonder-onay";
      onay.addEventListener("change", yenile);
      let ez: HTMLInputElement | null = null;
      let gerekce: HTMLInputElement | null = null;
      const ezme: HTMLElement[] = [];
      if (o.hedefte === "farkli") {
        ez = el("input", { type: "checkbox" });
        ez.dataset.testid = "gonder-ezme";
        ez.addEventListener("change", yenile);
        gerekce = el("input", { type: "text", autocomplete: "off", placeholder: "ör. rev B" });
        gerekce.addEventListener("input", yenile);
        ezme.push(
          kutuCiz("hata", "Klasörde aynı adda farklı bir program var", ["Üzerine yazarsanız eskisinin yedeği .3dcore-yedek klasöründe saklanır."], "gonder-var"),
          el("label", { className: "gn-onay" }, ez, "Eski programın üzerine yaz"),
          alan("Üzerine yazma gerekçesi", gerekce, "gonder-gerekce"),
        );
        ezme[2].className = "gn-gerekce";
      } else if (o.hedefte === "ayni") {
        ezme.push(kutuCiz("tamam", "Bu dosya klasörde zaten var ve aynı", ["Gönderim yalnız kayda işlenir."], "gonder-var"));
      }
      const pre = el("pre", { textContent: o.metin, tabIndex: 0 });
      pre.dataset.testid = "gonder-metin";
      hazir = { o, olcu, onay, ez, gerekce };
      sonuc.replaceChildren(
        el("p", { className: "gn-yol" }, el("b", { textContent: "Yazılacak dosya: " }), o.yol),
        el("details", {}, el("summary", { textContent: `Yazılacak programı gör (${o.metin.trimEnd().split("\n").length} satır)` }), pre),
        ...kutular,
        ...ezme,
        el("label", { className: "gn-onay" }, onay, olcu
          ? "Uyarıları okudum. Takım boyları ve iş sıfırı şu an tezgâhtakilerle aynı. Programı çalıştırmadan önce kontrol edeceğim."
          : "Uyarıları okudum. Programı tezgâhta çalıştırmadan önce kontrol edeceğim."),
      );
      yenile();
    }

    tezgah.addEventListener("change", () => {
      istek = null;
      olcuYeri.replaceChildren();
      boyGirdi.clear();
      sifirGirdi = [];
      degisti(0);
    });
    no.addEventListener("input", () => degisti(350));
    ad.addEventListener("input", () => degisti(350));
    operator.addEventListener("input", yenile);

    let silOnay = false; // ikinci tıklama siler
    const sil = dugme("Sil", "tezgah-sil", async () => {
      if (!silOnay) {
        silOnay = true;
        sil.textContent = "Silinsin mi?";
        return;
      }
      try {
        await api.postJson("gonder/hedef/sil", { ad: tezgah.value });
        await ac();
      } catch (e) {
        sonuc.replaceChildren(kutuCiz("hata", "Tezgâh silinemedi", [hataMetni(e)], "gonder-hata"));
      }
    });
    tezgah.addEventListener("change", () => {
      silOnay = false;
      sil.textContent = "Sil";
    });
    const gecmis = el("details");
    gecmis.dataset.testid = "gonder-gecmis";
    kutu.replaceChildren(
      el("h2", { textContent: "Tezgâha gönder" }),
      el("p", { className: "gn-alt", textContent: `${isBasligi}. Program seçilen kontrol ünitesinin diliyle yeniden üretilir ve klasöre yazılır. Tezgâh çalıştırılmaz.` }),
      el(
        "div",
        { className: "gn-form" },
        el("div", { className: "genis gn-satir" }, tezgah, sil, dugme("Tezgâh ekle", "tezgah-ekle", () => tezgahFormu(kontrolorler, true))),
        alan("Operatör", operator, "gonder-operator"),
        noAlani,
        adAlani,
      ),
      olcuYeri,
      sonuc,
      gecmis,
      el("div", { className: "kb-eylem" }, dugme("Vazgeç", "gonder-kapat", kapat), gonder),
    );
    tezgah.dataset.testid = "gonder-tezgah";
    tezgah.setAttribute("aria-label", "Tezgâh");
    void gecmisCiz(gecmis);
    degisti(0);
    (operator.value ? no : operator).focus();
  }

  async function gecmisCiz(yer: HTMLDetailsElement): Promise<void> {
    yer.hidden = true;
    try {
      const { kayitlar } = await api.getJson<{ kayitlar: GonderimKaydi[] }>("gonder/kayitlar");
      if (!kayitlar.length) return;
      const satir = (k: GonderimKaydi) =>
        el("li", { textContent: `${new Date(k.zaman).toLocaleString("tr-TR")} · ${k.program.ad} · ${k.profil.ad} · ${k.operator} · ${SONUC[k.sonuc]}` });
      yer.replaceChildren(el("summary", { textContent: "Son gönderimler" }), el("ul", {}, ...kayitlar.map(satir)));
    } catch (e) {
      yer.replaceChildren(el("summary", { textContent: "Son gönderimler okunamadı" }), hataMetni(e));
    }
    yer.hidden = false;
  }

  function bitti(yol: string, sonuc: GonderimKaydi["sonuc"], dogrulanmis: boolean): void {
    const tamamDugme = dugme("Tamam", "gonder-tamam", kapat, "birincil");
    kutu.replaceChildren(
      el("h2", { textContent: "Dosya hazır" }),
      kutuCiz("tamam", `Program ${SONUC[sonuc]}`, [yol], "gonder-sonuc"),
      el("p", {
        className: "gn-alt",
        textContent: dogrulanmis
          ? "Programı tezgâhta açıp çalıştırmadan önce kontrol edin."
          : "Profil doğrulanmadı: ilk parçayı parça üstünde, havada ve tek satır kipinde çalıştırın.",
      }),
      el("div", { className: "kb-eylem" }, tamamDugme),
    );
    tamamDugme.focus();
  }

  void ac();
}
