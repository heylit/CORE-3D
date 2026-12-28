// SPEC 47a — Plan ekranının saf yardımcıları (vitest ile test edilir). Hesap yapmaz: sunucu sözlüklerini biçimler.

export interface Fark {
  eklenen: string[];
  cikan: string[];
  takimi_degisen: { adres: string; once: number; sonra: number }[];
  yeni_planlanamayan: { adres: string; kod: string }[];
  kurtulan: string[];
  sure_farki: number;
  takim_degisimi_farki: number;
}

export interface Rozet {
  tur: "eklendi" | "cikti" | "takim" | "planlanamadi" | "kurtuldu" | "sure" | "takim_degisimi";
  isaret: "+" | "−" | "~" | "0";
  metin: string;
}

// SPEC 29 §1 kodlarının düz Türkçesi (sunucudaki GEREKCE_METNI / NOT_METNI ile aynı).
const METIN: Readonly<Record<string, string>> = {
  kesme_verisi_yok: "Bu türde, bu malzeme için kesme verisi olan takım yok",
  takim_yok: "Uygun tür, çap ya da genişlikte takım yok",
  takim_sigmiyor: "Aday takımların hiçbiri bölgeye sığmıyor",
  kesici_boy_yetmez: "Sığan takımların kesici boyu derinliğe yetmiyor",
  ustten_erisilemez: "Delik ekseni −Z değil: üstten erişilemez",
  havsa_takimi_yok: "Havşa takımı yok: delik açılır, havşa açılmaz",
  kilavuz_cevrimi_yok: "Kılavuz çevrimi (G84) yok: yalnız kılavuz matkabı deliği açılır",
  kilavuz_takimi_yok: "Bu diş için uygun kılavuz yok: yalnız kılavuz matkabı deliği açılır",
  dis_derinligi_yetmiyor: "Delik, diş boyu ve kılavuz giriş payı için yeterince derin değil",
  baglama_carpismasi: "İşlem bağlama elemanına çarpıyor",
  on_delik_yok: "Ham malzeme dolu: iç profil için ön delik yok",
  genel_girinti: "Profilli kanal işlemi yok",
  kose_artigi: "Köşede kalan malzeme",
  yan_paso_kisildi: "Yan paso kısıldı",
  delik_tasma_kisildi: "Delik taşması kısıldı",
  ikinci_baglama: "Alt yüz için ikinci bağlama",
  uc_acisi_yok: "Matkabın uç açısı bilinmiyor: taşma uç konisi olmadan hesaplandı",
  alt_bosluk_kullanildi: "Delik, parça altındaki boşluğa iner (stok tabanının altına)",
};

/** SPEC 29 §1 gerekçe ve not kodu → düz Türkçe metin. Bilinmeyen kod → Error (sessiz yok). */
export function gerekceMetni(kod: string): string {
  if (!Object.hasOwn(METIN, kod)) throw new Error(`Bilinmeyen gerekçe / not kodu: ${JSON.stringify(kod)}`);
  return METIN[kod];
}

function isaret(x: number): "+" | "−" | "0" {
  return x > 0 ? "+" : x < 0 ? "−" : "0";
}

/** Fark → rozet listesi (sunucunun sayıları; işaret yalnız sayının işaretidir, 0 → "0"). */
export function farkRozetleri(fark: Fark): Rozet[] {
  const r: Rozet[] = [];
  for (const ad of fark.eklenen) r.push({ tur: "eklendi", isaret: "+", metin: `${ad} eklendi` });
  for (const ad of fark.cikan) r.push({ tur: "cikti", isaret: "−", metin: `${ad} çıktı` });
  for (const t of fark.takimi_degisen) {
    r.push({ tur: "takim", isaret: "~", metin: `${t.adres}: T${t.once} → T${t.sonra}` });
  }
  for (const p of fark.yeni_planlanamayan) {
    r.push({ tur: "planlanamadi", isaret: "−", metin: `${p.adres} planlanamadı: ${gerekceMetni(p.kod)}` });
  }
  for (const a of fark.kurtulan) r.push({ tur: "kurtuldu", isaret: "+", metin: `${a} artık planlanıyor` });
  const s = fark.sure_farki;
  r.push({ tur: "sure", isaret: isaret(s), metin: `Süre ${s > 0 ? "+" : s < 0 ? "−" : "±"}${Math.abs(s).toFixed(1)} s` });
  const d = fark.takim_degisimi_farki;
  r.push({
    tur: "takim_degisimi",
    isaret: isaret(d),
    metin: `Takım değişimi ${d > 0 ? "+" : d < 0 ? "−" : "±"}${Math.abs(d)}`,
  });
  return r;
}

/** Özellik satırları: önce planlanamayanlar, sonra adres sırası (sunucu sırası korunur). */
export function ozellikSirala<T extends { adres: string; durum: string }>(satirlar: T[]): T[] {
  return [...satirlar.filter((s) => s.durum === "planlanamadi"), ...satirlar.filter((s) => s.durum !== "planlanamadi")];
}

/** Baytlar → base64 (SPEC 47d yükleme gövdesi). Parça parça: büyük dosyada argüman sınırı aşılmaz. */
export function base64(b: Uint8Array): string {
  let s = "";
  for (let i = 0; i < b.length; i += 0x8000) s += String.fromCharCode(...b.subarray(i, i + 0x8000));
  return btoa(s);
}
