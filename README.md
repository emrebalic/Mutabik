<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/logo-koyu.png">
    <img src="assets/logo.png" alt="mutabık." width="280">
  </picture>
</p>

<p align="center">
  Dış kaynak hizmet faturalarını ödemeden önce sözleşmeye, hizmet kabulüne ve SLA kayıtlarına karşı kontrol eden yapay zekâ denetçisi.<br>
  <sub>Fountain Hackathon 2026</sub>
</p>

<p align="center">
  <a href="https://fountain-2026.onrender.com/"><b>Canlı demo: fountain-2026.onrender.com</b></a>
</p>

---

**Yapay zekâ okur ve yorumlar, kod hesaplar, insan onaylar.** Tutar, KDV, SLA, indirim ve tarih hesapları `mutabik/engine/` altında `Decimal` ile yapılır. LLM yalnızca belgeden veri çıkarır; açıklama, soru ve madde taslağı yazar. Ayrıntılar: [`docs/SPEC.md`](docs/SPEC.md), kurallar: [`CLAUDE.md`](CLAUDE.md).

> Tüm şirket adları, kişiler ve rakamlar demo için uydurulmuş sentetik verilerdir.

## Canlı demo

**[https://fountain-2026.onrender.com/](https://fountain-2026.onrender.com/)**

Kurulum gerektirmez. Sayfa bir süredir açılmadıysa ilk yükleme biraz uzun sürebilir. Kullanıcıyı sol alttaki menüden değiştirebilirsiniz. Aynı menüdeki **Demoyu sıfırla**, demoyu başlangıç durumuna döndürür.

## Ekran görüntüleri

![Genel bakış](docs/screenshots/genel-bakis.png)

| Faturalar | İlişki haritası |
|---|---|
| ![Faturalar](docs/screenshots/faturalar.png) | ![İlişki haritası](docs/screenshots/iliski-haritasi.png) |

## Yerelde çalıştırma

Gereken tek araç [uv](https://docs.astral.sh/uv/). Python 3.11+ sürümünü uv kendisi kurar.

```powershell
# uv yoksa (Windows)
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
```

```bash
# uv yoksa (macOS / Linux)
curl -LsSf https://astral.sh/uv/install.sh | sh
```

Depoyu indirip uygulamayı başlatın:

```powershell
git clone https://github.com/emrebalic/fountain-2026.git
cd fountain-2026
uv sync
uv run uvicorn web.uygulama:app
```

Uygulama **http://localhost:8000** adresinde açılır. 8000 doluysa sona `--port 8010` ekleyin.

Sunucuya kurarken (ör. Render) başlatma komutu: `uv run uvicorn web.uygulama:app --host 0.0.0.0 --port $PORT`

### API anahtarı (isteğe bağlı)

Demo belgelerinin tüm LLM yanıtları `data/cache/` altında kayıtlıdır. Bu yüzden uygulama **anahtarsız ve internetsiz** de çalışır. Anahtar yalnızca yeni bir belge yüklenip okunacaksa gerekir:

```powershell
copy .env.example .env      # macOS / Linux: cp .env.example .env
```

Sonra `.env` içindeki `EACHLABS_API_KEY` değerini girin. Diğer ayarlar:

| Değişken | Varsayılan | Açıklama |
|---|---|---|
| `USE_CACHE` | `0` | `1` olursa hiç ağ çağrısı yapılmaz, yalnızca önbellek okunur |
| `DEMO_TODAY` | `2026-11-28` | Kalan gün hesaplarının yapıldığı demo tarihi |
| `LLM_MODEL_EXTRACT` / `LLM_MODEL_TEXT` | Sonnet 4.6 / Haiku 4.5 | Belge okuma ve metin yazma modelleri |

## Demoda neler var

- Açılışta beş tedarikçinin faturası hazır yüklenir: NetOrbit, Parlak Tesis, Kalkan Koruma (fiyat cetveli), Mavi Sofra ve Hızlı Ekip. Belgeleri `data/<vaka>/` altında gerçek PDF ve görsel dosyalardır. Belgeye tıklanınca orijinali açılır.
- Kullanıcı sol alttan veya adres çubuğundan seçilir:
  - `?k=AA` Ahmet Aksoy (Muhasebe)
  - `?k=KY` Kerem Yalçın (Satın Alma)
  - `?k=CE` Can Ersoy ve `?k=ZA` Zeynep Arslan (iş sahipleri)
- **Demoyu sıfırla** (kullanıcı menüsü) demo durumunu (`data/state/`) ve yüklenen belgeleri (`data/<vaka>/yuklenen/`) temizler.

### Demo akışı (SPEC §9)

1. **Genel bakış** (Ahmet Aksoy): 5 sözleşme, 35.685 TL net fark, en yakın son tarih 4 gün. Altında sizi bekleyen işler, bulunan farklar ve tarihler.
2. **NetOrbit faturası**: 26.910 TL fazla faturalanmış. Net tutar 22.425 TL: 15.000 TL kanıtsız 12 saat ve 7.425 TL SLA indirimi. Belgeye tıklanınca orijinal PDF ve o belgeden çıkarılan alanlar görünür.
3. **Takip ajanı**: Parlak Tesis'te önce soru taslağı hazırlanır, sonra *Gönder*e basılır. Sol alttan **Zeynep Arslan**'a geçilip tek dokunuşla onaylanır. Kalan fark 4.200 TL olur.
4. **Kalkan Koruma**: Ek-1 Fiyat Cetveli'ne göre hafta sonu nöbeti cetvelin yanlış satırından faturalanmış: 6.300 TL.
5. **Karar** (Ahmet Aksoy): *Düzeltme faturası iste*.
6. **Kritik tarihler** (Kerem Yalçın):
   - "NetOrbit fesih bildirimine 4 gün kaldı"
   - 30 ve 60 günlük bildirim süreleri çakışıyor
   - Yenileme maddesi önerisi (*Taslak — hukuk birimi onayı gerekir*)
7. **Arama**: Üst kutuya "fiyat cetveli", "fesih" veya bir fatura numarası yazın.

## Geliştirme

```powershell
uv run pytest                                   # SPEC §6 kabul testleri dahil
uv run python scripts/offline_prova.py          # USE_CACHE=1 ile demo provası
uv run python scripts/generate_demo_docs.py     # demo PDF'lerini ve saha fişini yeniden üret
uv run python scripts/warm_cache.py             # canlı LLM ile önbelleği doldur (anahtar gerekir)
```

| Klasör | İçerik |
|---|---|
| `mutabik/engine/` | Saf Python hesap motoru (fiyat dilimi, fatura, SLA, tarih, çakışma, geçmiş) |
| `mutabik/extract/` | Belge → JSON (kaynak + güven), Pydantic doğrulama |
| `mutabik/llm/client.py` | each::labs (OpenAI uyumlu) istemcisi ve önbellek |
| `mutabik/agent/` | Takip ajanı (tool use) ve araçları |
| `web/` | Web arayüzü (FastAPI, Jinja şablonları, CSS) |
| `app/` | Eski Streamlit arayüzü |
| `data/` | Demo belgeleri ve LLM önbelleği |

## Ekip çalışması

- `main` dalına doğrudan push yapılmaz; her iş kendi dalında yapılır (`isim-ne-yapildi`).
- Push'tan önce `uv run pytest` çalıştırılır, testlerin hepsi geçmelidir.
- Dal Pull Request ile `main`'e alınır, diğer ortak kontrol edip birleştirir.
- `.env` dosyası ve API anahtarları asla commit edilmez.