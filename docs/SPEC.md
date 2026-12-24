# Mutabık — Teknik şartname

> Bu belge Claude Code içindir. Proje kuralları için kök dizindeki `CLAUDE.md` dosyasına bakın.
> Tüm şirket adları, kişiler, iletişim bilgileri ve rakamlar demo için uydurulmuş **sentetik** verilerdir.

## 1. Ürün özeti

Mutabık, dış kaynak hizmeti alan şirketlerin Satın Alma ve Muhasebe ekipleri için bir yapay zekâ denetçisidir.

- Sözleşmeyi, ek protokolleri, fiyat cetvellerini, faturayı, hizmet kabulünü, saha fişlerini ve hizmet kayıtlarını
  (destek talebi, güvenlik olayı, teslimat) okur.
- Faturayı ödemeden önce sözleşmeye karşı kontrol eder; miktar farkını, fiyat farkını ve uygulanmamış SLA indirimini **ayrı ayrı** bulur.
- Kanıt eksikse iş sahibine kaynağı belirtilmiş bir soru yazar, cevabı okur ve hesabı yeniden çalıştırır.
- Sözleşmeler arasındaki çakışmaları ve yaklaşan kritik tarihleri (fesih bildirimi, otomatik yenileme) uyarır.
- Yenileme döneminde tedarikçinin geçmiş sapmalarına dayanarak yeni sözleşme için madde taslağı önerir.

**Temel ilke:** Yapay zekâ okur ve yorumlar, kod hesaplar, insan onaylar.

**Örnek şirket:** Atlas Lojistik A.Ş. (müşteri). Üç projesi (Merkez Ofis, Gebze Depo, Ankara Aktarma) ve beş hizmet
tedarikçisi vardır (§5).

**Roller:**

| Rol | Demo kişisi | Ne yapar | Onay yetkisi |
|---|---|---|---|
| İş sahibi | Can Ersoy, Zeynep Arslan (ve diğer proje sorumluları) | Ajanın sorularını cevaplar, belirsiz kayıtları doğrular | Hizmetin gerçekten alındığı |
| Satın Alma | Kerem Yalçın | Tedarikçi performansını, fesih ve yenileme tarihlerini, madde önerilerini görür | Yenileme / fesih kararı |
| Muhasebe | Ahmet Aksoy | Fatura farklarını ve kanıtları görür | Fatura onayı / düzeltme faturası talebi |

Muhasebe ve Satın Alma yeni kontrol başlatabilir ve belirsiz sözleşme alanlarını onaylayabilir.

## 2. Mimari

```
Belgeler (PDF, taranmış görüntü)
   │
   ▼
[1] Okuma ve çıkarma — LLM ──► yapılandırılmış JSON (kaynak + güven + belge dosyası ile)
   │
   ▼
[2] Veri katmanı — Pydantic modelleri + JSON durum dosyaları (data/state/)
   │
   ▼
[3] Hesap motoru — saf Python, Decimal (fiyat dilimi, kalem bazında miktar ve fiyat, SLA, KDV, tarih, çakışma)
   │
   ├──► Açıklama — LLM (bulguyu kaynakla Türkçe anlatır)
   ├──► Takip ajanı — LLM + tool use (eksik kanıtı sorar, cevapla yeniden hesaplar)
   └──► Yenileme maddesi önerisi — LLM (geçmiş sapmalardan madde taslağı)
   │
   ▼
[4] İnsan onayı — web arayüzü, kişiye (role) göre ekranlar
```

Bir vakanın tüm belgeleri modelin bağlamına sığar; RAG ve vektör veritabanı kullanılmaz (§10).

### Repo yapısı

```
fountain-2026/
├── CLAUDE.md, README.md, pyproject.toml, .env.example
├── docs/SPEC.md
├── data/
│   ├── vaka1_atlas_netorbit/      # her vaka: vaka.json (manifest) + belgeler
│   ├── vaka2_atlas_parlak/
│   ├── kalkan_koruma/
│   ├── mavi_sofra/
│   ├── hizli_ekip/
│   ├── gecmis_netorbit.json       # 6 aylık geçmiş
│   ├── cache/                     # LLM yanıtları (internetsiz demo)
│   └── state/                     # demo durumu (commit edilmez)
├── scripts/
│   ├── generate_demo_docs.py      # belgeleri demo_data.py'deki rakamlardan üretir
│   ├── warm_cache.py              # önbelleği canlı LLM ile doldurur
│   └── offline_prova.py           # USE_CACHE=1 ile demo provası
├── mutabik/
│   ├── models.py                  # Pydantic modelleri
│   ├── demo_data.py               # demo verisinin yapılandırılmış hâli (testlerin ve belgelerin kaynağı)
│   ├── portfolio.py               # şirket, projeler, kişiler, faturalar, belgeler, yüklemeler
│   ├── store.py                   # vaka durumu (JSON), sürümlü
│   ├── config.py                  # ortam ayarları, DEMO_TODAY
│   ├── llm/client.py              # sağlayıcı soyutlaması + önbellek
│   ├── extract/                   # belge → JSON (istemler, okuyucu, çıkarıcı)
│   ├── engine/                    # saf Python hesaplar
│   │   ├── money.py               # Decimal, KDV, biçimleme
│   │   ├── pricing.py             # tarih dilimine göre fiyat
│   │   ├── invoice_check.py       # kalem bazında miktar ve fiyat farkı
│   │   ├── sla.py                 # birleşik ve hedef bazlı SLA
│   │   ├── deadlines.py           # fesih / yenileme tarihleri, kalan gün
│   │   ├── conflicts.py           # belgeler arası çelişki
│   │   ├── history.py             # eğilim ve tekrar sıklığı
│   │   └── summary.py             # bir vakanın tüm hesabı
│   ├── explain.py, renewal.py
│   └── agent/                     # takip ajanı ve araçları
├── web/
│   ├── uygulama.py                # FastAPI rotaları ve işlemler (yetki burada)
│   ├── gorunum.py, kayitlar.py    # motor sonuçları → sayfa verisi
│   ├── sablonlar/                 # Jinja sayfaları
│   └── statik/                    # stil.css, uygulama.js
├── app/                           # eski Streamlit arayüzü
└── tests/
```

## 3. Veri modelleri

Belgeden çıkarılan her kayıt `KaynakliKayit`tan türer:

```python
class KaynakliKayit(BaseModel):
    kaynak: str          # örn. "Ek Protokol 1, Madde 1" veya "Ek-1 Fiyat Cetveli, Satır 3"
    guven: float         # 0–1; < 0.8 ise belirsiz
    belirsiz: bool = False
    insan_onayi: bool = False
    onaylayan: str | None = None
    belge: str | None = None   # kaydın okunduğu dosya; LLM değil kod doldurur
```

Kurallar (sözleşme, ek protokol ve fiyat cetvelinden):

- `FiyatKurali`: kalem, birim, birim_fiyat, gecerlilik_baslangic, gecerlilik_bitis, degistirdigi_madde
- `SlaKurali`: ilk_yanit_dk, cozum_dk, hedef_oran, **hesaplama_yontemi** (`birlesik` | `hedef_bazli` | `belirsiz`), donem (aylık), ceza_kademeleri
- `SureAlani`: alan (`baslangic` | `bitis` | `otomatik_yenileme_ay` | `fesih_ihbar_gun`), deger, degistirdigi_madde. Çakışma bu düzeyde aranır; çözülmüş hâli `SureKurali`dır.
- `Yukumluluk`: kim, ne, son_tarih
- Ek protokol, açıkça değiştirdiği maddeyi belirtir (`degistirdigi_madde`); çakışma çözümünde kullanılır.

Kanıtlar:

- `FaturaSatiri`: kalem, miktar, birim, birim_fiyat, donem_baslangic, donem_bitis
- `KabulKaydi`: kalem, miktar, baslangic, bitis, onaylayan, durum (`onayli` | `belirsiz`)
- `DestekTalebi`: id, acilis, ilk_yanit, cozum. Güvenlik olayı ve acil teslimat kayıtları da bu modelle tutulur
  (ilk yanıt = ilk müdahale / kuryenin alımı, çözüm = kapanış / teslim).

Çıktılar:

- `Bulgu`: tur (`miktar_farki` | `fiyat_farki` | `sla_indirimi` | `cakisma` | `kritik_tarih` | `eksik_kanit`), tutar_net, aciklama, kaynaklar, detay, durum
- `TakipMesaji`: alici_rol, soru, kaynaklar, durum (`taslak` | `gonderildi` | `cevaplandi`), cevap, acik_karar

Vaka manifesti (`data/<vaka>/vaka.json`): müşteri, tedarikçi, **kalemler** (ad + birim listesi), dönem ve belgeler
(dosya, tür, görünen ad). Belge türleri: `sozlesme`, `ek_protokol`, `fiyat_cetveli`, `fatura`, `kabul`, `destek`,
`hizmet_kayitlari`, `saha_fisi`.

## 4. Bileşenlerin davranışı

### 4.1 Okuma ve çıkarma (LLM)
- Girdi: PDF (metin) veya görüntü (taranmış / el yazılı fiş). PDF `pypdf` ile sayfa numaralı metne çevrilir.
- Çıktı: §3'teki şemaya uyan JSON. Modelden **sadece JSON** istenir ve Pydantic ile doğrulanır; doğrulama başarısızsa bir kez yeniden denenir.
- Kalem adları manifestteki listeden seçilir. Tek kalemli vakalarda istem metni değişmez (önbellek geçerli kalır);
  çok kalemli vakalarda model her satırı anlamca eşleşen kaleme bağlar.
- Uzun kayıt listeleri (`hizmet_kayitlari`, 50+ satır) için çıktı sınırı genişletilir.
- El yazısı veya okunaksız alanlar `guven < 0.8` ile döner ve `belirsiz=True` olur.
- SLA hesaplama yöntemi sözleşmede açık değilse `hesaplama_yontemi="belirsiz"` döner. **Tahmin etme.**

### 4.2 Hesap motoru (saf Python)
- **Fiyat dilimi:** Bir dönemde birden fazla fiyat geçerliyse dönemi tarihlere göre böl; her dilime o tarihte geçerli fiyatı uygula.
- **Kalem bazında kontrol:** Her fatura kalemi kendi kabul kayıtları ve fiyat kurallarıyla ayrı kontrol edilir.
- **Miktar farkı ve fiyat farkı ayrı hesaplanır.** Fiyat farkının iki türü vardır: yeni fiyat yürürlükten önce
  uygulanmış (`dilim`) veya faturadaki fiyat sözleşme / cetveldeki fiyattan farklı (`yanlis_fiyat`).
- **SLA:** Hem hedef bazlı oranları (ilk yanıt, çözüm) hem birleşik oranı (bir kayıt ancak tüm hedefleri tutarsa başarılı) hesapla. Bulguda sözleşmenin belirttiği yöntemi kullan; ekranda ikisini birlikte göster.
- **İndirim:** SLA oranı hedefin altındaysa ilgili ceza kademesini net hizmet bedeline uygula.
- **KDV:** %20, nete uygulanır.
- **Belirsiz kanıt** onaylanana kadar kabul miktarına eklenmez.
- **Kritik tarih:** son_bildirim = bitis − fesih_ihbar_gun; kalan_gun = son_bildirim − bugün. `bugun` parametre olarak verilir.
- **Çakışma:** Aynı kural için belgeler farklı değer veriyorsa bulgu üret. Ek protokol ana maddeyi açıkça değiştiriyorsa ek protokolün değeri geçerlidir, ama çakışma yine kaynaklarıyla gösterilir.
- **Geçmiş:** En az 6 aylık veri yoksa "eğilim için veri yetersiz" döndür.

### 4.3 Açıklama (LLM)
Bulgu JSON'unu alır, kısa ve kaynak gösteren Türkçe bir açıklama yazar. **Yeni rakam üretmez;** yalnızca girdideki rakamları kullanır.

### 4.4 Takip ajanı (LLM + tool use)
- Araçlar: `bulgulari_getir`, `mesaj_taslagi_yaz`, `gelen_kutusuna_gonder`, `cevabi_oku`, `kabul_kaydini_guncelle`, `yeniden_hesapla`.
- Akış: eksik kanıt bulgusu → soru taslağı → **insan "Gönder"e basar** → iş sahibi uygulama içi ekranda tek dokunuşla açık karar verir → ajan cevabı yorumlar → kabul kaydı güncellenir → yeniden hesap.
- Ajan kabul kaydını yalnızca iş sahibinin açık onayıyla günceller.

### 4.5 Yenileme maddesi önerisi (LLM)
- Girdi: `engine/history.py` çıktısı (aylık SLA, kanıtsız saatler, TL toplamları).
- Çıktı: önerilen madde metni + hedef revizyonu + gerekçe.
- Ekranda her zaman şu etiketle gösterilir: **"Taslak — hukuk birimi onayı gerekir"**.

### 4.6 Belgeler ve yükleme
- Her belge gerçek bir dosyadır; arayüzde tıklanınca **orijinali** açılır (PDF sayfaları `st.pdf` ile, taranmış
  görüntü olduğu gibi), yanında o belgeden çıkarılan kayıtlar ve indirme düğmesi gösterilir.
- Kullanıcı mevcut bir faturaya belge ekleyebilir (Yeni kontrol). Dosya `data/<vaka>/yuklenen/` altına kalıcı
  kaydedilir, önce yalnızca o belge okunur (okunamazsa geri alınır ve mevcut sorular / onaylar korunur), sonra vaka
  tüm belgeleriyle yeniden hesaplanır. "Demoyu baştan başlat" yüklemeleri de kaldırır.

## 5. Sentetik demo verisi

Müşteri her vakada **Atlas Lojistik A.Ş.**'dir. `scripts/generate_demo_docs.py` belgeleri `mutabik/demo_data.py`'deki
rakamlardan üretir (PDF için `reportlab`, Türkçe karakterli font); belgeler ile beklenen değerler hiçbir zaman ayrışmaz.
Kasım 2026 dönemi, demo tarihi 28.11.2026.

### Vaka 1 — NetOrbit Bilişim, BT destek (Merkez Ofis) · `vaka1_atlas_netorbit`
- **Ana sözleşme (AL-NB-2025-014):**
  - Madde 4.1: birim fiyat **1.250 TL/saat**.
  - Madde 7.1: SLA hedefleri: ilk yanıt **15 dk**, çözüm **240 dk**.
  - Madde 7.2: Aylık **birleşik** SLA (bir talep ancak iki hedefi de tutarsa başarılı sayılır) **%95**'in altındaysa aylık net hizmet bedelinden **%3** indirim.
  - Madde 9: Bitiş **31.01.2027**; itiraz edilmezse **12 ay** otomatik yenileme; fesih bildirimi **30 gün** önceden.
- **Ek Protokol 2:** "Ana sözleşmenin 9. maddesindeki fesih bildirim süresi **60 gün** olarak değiştirilmiştir."
- **Kasım 2026 faturası:** BT destek, **210 saat × 1.250 TL**.
- **Hizmet kabul formu (Kasım):** **198 saat**, onaylı.
- **Destek kayıtları (Kasım):** **20 talep**. 2 talepte ilk yanıt gecikmiş (21 dk ve 19 dk), **farklı** 1 talepte çözüm gecikmiş (268 dk). Diğer 17 talep iki hedefi de tutmuş.

### Vaka 2 — Parlak Tesis Hizmetleri, temizlik (Gebze Depo) · `vaka2_atlas_parlak`
- **Ana sözleşme (AL-PT-2025-031):** birim fiyat **850 TL/vardiya**; bitiş 31.08.2027, 60 gün bildirim, 12 ay yenileme.
- **Ek Protokol 1:** **16.11.2026**'dan itibaren birim fiyat **920 TL/vardiya**.
- **Kasım faturası:** **127 vardiya × 920 TL** (tüm aya yeni fiyat uygulanmış).
- **Hizmet kabulü:** 1–15 Kasım **60 vardiya**, 16–30 Kasım **64 vardiya** (onaylı).
- **Saha fişi (görüntü):** 16–30 Kasım dönemine ait, el yazısıyla eklenmiş **3 vardiya**; imzası belirsiz → `belirsiz`.

### Vaka 4 — Kalkan Koruma, güvenlik (Ankara Aktarma) · `kalkan_koruma` · fiyat cetveli
- **Ana sözleşme (AL-KK-2025-022):** ücret Ek-1 Fiyat Cetveli'ne göre; SLA (Madde 6) ilk müdahale **10 dk**, kapanış **60 dk**, birleşik **%95**, altında **%3** indirim; bitiş **31.03.2027**, **30 gün** bildirim, 12 ay yenileme.
- **Ek-1 Fiyat Cetveli:** Gündüz nöbeti **780**, Gece nöbeti **860**, Hafta sonu nöbeti **940**, Ek devriye **1.150** TL/saat.
- **Kasım faturası:** Gündüz 120 saat × 780, Gece 80 saat × 860, Hafta sonu **30 saat × 1.150** (cetvelin yanlış satırı).
- **Nöbet çizelgesi (kabul):** 120 / 80 / 30 saat, onaylı. **Olay kayıtları:** 50 olay, 49'u hedefte (%98).

### Vaka 5 — Mavi Sofra Yemek, personel yemeği (Gebze Depo) · `mavi_sofra`
- **Ana sözleşme (AL-MS-2025-009):** **205 TL/öğün**; SLA maddesi yok; aylık gıda analiz raporu yükümlülüğü; bitiş 30.06.2027, 30 gün, 12 ay.
- **Fatura:** 2.050 öğün × 205 TL. **Öğün sayım tablosu:** haftalık 520 + 495 + 510 + 525 = 2.050, onaylı. Uyumlu.

### Vaka 6 — Hızlı Ekip Kurye, kurye (Merkez Ofis) · `hizli_ekip`
- **Ana sözleşme (AL-HE-2025-017):** Standart teslimat **140**, Acil teslimat **260** TL/teslimat; SLA yalnızca acil gönderilerde (alım **30 dk**, teslim **180 dk**, birleşik %95, %3); bitiş 31.12.2027.
- **Fatura:** 387 standart + 25 acil. **Teslimat kabul özeti:** aynı miktarlar, onaylı. **Acil teslimat kayıtları:** 25 gönderinin 24'ü zamanında (%96). Uyumlu; demo başında Muhasebe tarafından onaylanıp ERP'ye aktarılmış olarak gelir.

### Geçmiş — NetOrbit, son 6 ay (`data/gecmis_netorbit.json`)

| Ay | Haz | Tem | Ağu | Eyl | Eki | Kas |
|---|---|---|---|---|---|---|
| Birleşik SLA (hedef %95) | 97 | 94 | 92 | 90 | 88 | 85 |
| Kanıtsız faturalanan saat | 0 | 0 | 6 | 0 | 8 | 12 |

## 6. Kabul testleri (beklenen değerler)

`tests/test_acceptance.py` motor fonksiyonlarını **LLM olmadan**, doğrudan yapılandırılmış girdilerle test eder. Demo tarihi: `bugun = 2026-11-28`.

**Vaka 1**
- İlk yanıt oranı %90 (18/20), çözüm oranı %95 (19/20), **birleşik SLA %85 (17/20)**
- Faturalanan net: 262.500 TL; kabul edilen net: 198 × 1.250 = 247.500 TL
- Miktar farkı: **15.000 TL**
- SLA indirimi: 247.500 × %3 = **7.425 TL**
- Doğru net tutar: **240.075 TL**; doğru brüt: **288.090 TL**
- Toplam fark: **22.425 TL net**, **26.910 TL brüt** (faturalanan brüt 315.000 TL)

**Vaka 2**
- Faturalanan net: 116.840 TL
- Onaylı kabul bedeli: 60 × 850 + 64 × 920 = 51.000 + 58.880 = **109.880 TL**
- İlk durumda doğrulanamayan: **6.960 TL** = fiyat farkı 60 × 70 = **4.200 TL** + belirsiz 3 vardiya × 920 = **2.760 TL**
- İş sahibi 3 vardiyayı onayladıktan sonra: doğru net **112.640 TL**, brüt **135.168 TL**; kalan fark yalnızca **4.200 TL** (fiyat farkı)

**Vaka 3 (çakışma ve tarih, Vaka 1 sözleşmesi)**
- Çakışma bulgusu: fesih bildirimi 30 gün (Ana sözleşme Md. 9) ↔ 60 gün (Ek Protokol 2); geçerli: **60 gün**
- Son bildirim tarihi: **02.12.2026**; kalan gün: **4**

**Geçmiş**
- SLA 6 ayın 5'inde hedefin altında; Temmuz'dan Kasım'a kadar her ay düşüş
- Kanıtsız saat 6 ayın 3'ünde; toplam **26 saat × 1.250 = 32.500 TL**
- 6 aydan az veriyle çağrıldığında "veri yetersiz" sonucu

**Diğer tedarikçiler** (`tests/test_extract_pipeline.py`, belgelerden çıkarımla)
- Kalkan Koruma: faturalanan net **196.900 TL**, doğru net **190.600 TL**, fiyat farkı **6.300 TL** (30 saat × 210 TL, hafta sonu satırı); SLA %98
- Mavi Sofra: **420.250 TL**, fark yok. Hızlı Ekip: **60.680 TL**, fark yok, SLA %96
- Her vakada belgelerden çıkarılan veri, `demo_data.py`'deki yapılandırılmış veriyle aynı sonucu verir.

## 7. Arayüz (FastAPI + Jinja)

**Teknoloji:** `web/uygulama.py` (rotalar ve işlemler), `web/gorunum.py` (motor sonuçlarını sayfa verisine çevirir, hesap
yapmaz), `web/sablonlar/` (Jinja), `web/statik/` (tek CSS ve küçük JS). Node ve derleme adımı yok. Durum değiştiren her
işlem POST'tur; yetki yalnızca düğmeyi gizleyerek değil sunucuda da denetlenir.

**Tasarım:** krem zemin, siyah yazı, sakin yüzeyler; öncelik bir bakışta anlaşılmak. Değerler `web/statik/stil.css` başındadır.
- Zemin #FAF9F6, menü ve tablo başlığı #F1EEE9, kart #FFFFFF, çizgi #DEDBD6, yazı #111111. 4 px köşe; gölge ve renk geçişi yok.
- Yazı Inter: sayfa başlığı 40 px / 400, bölüm başlığı 24 px / 600, gövde 16 px, tablo 14 px. 14 px'ten küçük yazı yalnızca menü sayaçlarında.
- **Bölüm kuralı:** sayfalar `bolum` makrosuyla kurulur: siyah üst çizgi, koyu başlık (varsa sayısıyla), ne olduğunu söyleyen tek
  cümle, sonra içerik. Bölüm adı üstteki sayfa çubuğuna kendiliğinden eklenir.
- Birincil düğme siyah doludur ve bir ekranda yalnızca sıradaki iş için kullanılır; diğer düğmeler çerçevelidir.
- Durumlar renkli zeminli etiketle yazılır: kırmızı kritik, turuncu uyarı, mavi beklemede, yeşil uyumlu / tamam, gri nötr.
  #0007CB yalnızca yapay zekâ çıktılarının etiketindedir.
- Tıklanabilir tablo satırının tamamı bağlantıdır ve sağında ok vardır; alt çizgi yok. **Emoji kullanılmaz.**

**Gezinme:** iki sabit öğe kaydırırken hep görünür.
- **Sol menü (nerede olduğum):** Genel bakış; Fatura akışı (1 Kontrol, 2 Soru, 3 Karar, 4 Tamam); Sözleşme akışı (1 Son tarihler,
  2 Yenileme); Kayıtlar (Faturalar, Sözleşmeler, Tedarikçiler, Takvim, İlişki haritası). Adımların yanında fatura sayısı ve
  sırası kullanıcıda olanlar ("2 sizde") yazar. Altta kullanıcı menüsü ve "Demoyu sıfırla" (onay penceresiyle).
- **Sayfa çubuğu (sayfanın neresindeyim):** sayfanın adı ve bölümleri; içinde bulunulan bölüm işaretlenir, tıklayınca oraya gider.

Her fatura tek adımdadır: belirsiz alanı varsa kontrol, cevaplanmamış sorusu varsa soru, kararı yoksa karar, kararı
verildiyse tamam. Kullanıcı çerezde tutulur, adrese `?k=AA` eklenerek de seçilir. Dar ekranda sol menü "Menü" düğmesiyle açılır.

Sayfalar:

1. **Genel bakış:** dört sayı; sizi bekleyen işler (sıralı, her biri işin yapılacağı yere götürür); bulunan farklar; fesih bildirimi tarihleri; yükümlülükler; okunan belgeler (tedarikçiye göre kapalı liste). Belgelerin önizlemesi hiçbir listede gösterilmez, yalnızca belgeye tıklanınca açılır.
2. **Faturalar:** bulundukları adıma göre gruplanmış tablo, her satırda sıradaki iş; `?adim=karar` gibi tek adım gösterilebilir; **Yeni kontrol** düğmesi ve yanında ne işe yaradığını anlatan "?" yalnızca burada ve fatura ayrıntısında.
3. **Fatura ayrıntısı:** adım çubuğu ve sıradaki iş; tutarlar; sonra işin sırasıyla bölümler: bulgular (yapay zekâ açıklamasıyla), iş sahibine soru (takip ajanı), karar, sözleşme uyarıları, hesap dökümü, belgeler, okunan alanlar (belirsizler işaretli, onay düğmesiyle).
4. **Sözleşmeler / sözleşme ayrıntısı:** kurallar alt alta tablo (madde, konu, kural, değer, kaynak, güven, durum); çakışan maddeler yan yana; sözleşme belgeleri.
5. **Tedarikçiler / tedarikçi ayrıntısı:** temsilci ve iletişim, sözleşme ve fatura, bulgular, SLA (kısa açıklamasıyla) ve 6 aylık geçmiş, kritik tarihler, yükümlülükler, belgeler.
6. **Son tarihler:** acil sözleşme için "kaçarsa ne olur / ne yapmalı" ve bütün sözleşmeler; 30 gün ve altı kırmızı, 90 gün ve altı turuncu.
7. **Takvim** ve **İlişki haritası** (proje → tedarikçi → sözleşme → belgeler).
8. **Yenileme önerisi:** 6 aylık geçmiş grafiği/tablosu + önerilen madde (taslak etiketiyle) + Satın Alma kararı.
9. **Onayınız gerekenler** (iş sahibi): mobil tarzı soru kartı ve tek dokunuşla açık karar.
10. **Yeni kontrol:** mevcut faturaya belge ekleme ve kontrolü yeniden çalıştırma (§4.6).

Demo internet bağlantısı olmadan da gösterilebilir: LLM çağrılarının çıktıları `data/cache/` altındadır, `USE_CACHE=1` ile yalnızca önbellek okunur.

## 8. Kilometre taşları

| # | İş | Bitti sayılır | Durum |
|---|---|---|---|
| M0 | Proje iskeleti, `uv`, `.env.example`, boş Streamlit sayfası | `uv run streamlit run app/streamlit_app.py` açılıyor | Bitti |
| M1 | Pydantic modelleri + hesap motoru + kabul testleri | `pytest` §6'nın tamamını geçiyor (LLM yok) | Bitti |
| M2 | Sentetik demo belgelerini üreten script | `data/` altında PDF'ler ve fiş görüntüsü | Bitti |
| M3 | LLM istemcisi + okuma/çıkarma | Demo belgelerinden çıkan JSON, M1 motoruna verilince §6 sonuçları çıkıyor | Bitti |
| M4 | Streamlit: Belgeler, Bulgular, Muhasebe onayı | Vaka 1 uçtan uca ekranda | Bitti |
| M5 | Takip ajanı + iş sahibi gelen kutusu | Vaka 2: belirsiz 3 vardiya sorulur, onaylanır, kalan fark 4.200 TL | Bitti |
| M6 | Tarihler ve çakışmalar ekranı | Vaka 3: "4 gün kaldı" uyarısı | Bitti |
| M7 | Yenileme maddesi önerisi | Geçmişten madde taslağı, taslak etiketiyle | Bitti |
| M8 | Arayüz yenileme ve gerçek belgeler | Tüm tedarikçilerin belgeleri gerçek ve açılabilir; fiyat cetveli; sayfa yenilemesiz gezinme; arama; yeni tasarım | Bitti |

**Kod dondurma: 29 Kasım 11.00. Teslim: 29 Kasım 14.00.**

## 9. Demo akışı (2 dakika)

1. **Genel bakış** (Ahmet Aksoy, Muhasebe): 5 sözleşme, 35.685 TL fark yakalandı, en yakın son tarih 4 gün; sağda tespitler.
2. **NetOrbit faturası:** 22.425 TL net fark (15.000 miktar + 7.425 SLA); belgeye tıklanınca orijinal PDF ve ondan çıkarılan alanlar.
3. **Parlak Tesis:** ajan belirsiz 3 vardiyayı sorar → *Gönder* → sol alttan Zeynep Arslan → onaylar → kalan fark 4.200 TL.
4. **Kalkan Koruma:** fiyat cetveli; hafta sonu nöbeti yanlış satırdan faturalanmış, 6.300 TL.
5. **Muhasebe kararı:** düzeltme faturası iste.
6. **Kritik tarihler** (Kerem Yalçın): "NetOrbit fesih bildirimine 4 gün kaldı", 30 ↔ 60 gün çakışması → yenileme maddesi önerisi.

## 10. Kapsam dışı ve yol haritası

Kapsam dışı:

- RAG / vektör veritabanı (bir vakanın belgeleri bağlama sığar)
- Gerçek e-posta, WhatsApp, ERP veya e-Fatura entegrasyonu (uygulama içinde simüle edilir)
- Kullanıcı girişi / yetkilendirme (kişi seçimi sol alttan)
- Çoklu dil, sesli cevap, ikinci (Next.js) arayüz

Yol haritası (hackathon sonrası):

- **Sıfırdan yeni tedarikçi / fatura ekleme:** bugün yalnızca mevcut faturaya belge eklenebiliyor. Yeni vaka için manifest
  (tedarikçi, kalemler, dönem) ve belge türlerinin kullanıcıdan alınması gerekir.
- **Belgelerle sohbet (chatbot):** tek vaka için bağlam yeterli; tüm portföy üzerinde soru-cevap istenirse RAG o zaman değerlendirilir.
- e-Fatura (UBL-TR XML) ve ERP entegrasyonu.
