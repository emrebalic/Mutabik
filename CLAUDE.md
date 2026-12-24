# Mutabık — proje kuralları

Mutabık, dış kaynak hizmet faturalarını ödemeden önce sözleşmeye, hizmet kabulüne ve SLA kayıtlarına karşı kontrol eden bir yapay zekâ denetçisidir. Fountain Hackathon 2026 için geliştiriliyor. **Teslim: 29 Kasım 2026, 14.00.** Ayrıntılı şartname: `docs/SPEC.md`.

## Değişmez kurallar

1. **Para, tarih ve oran hesaplarını yapay zekâ yapmaz.** Tutar, KDV, SLA oranı, indirim, tarih ve kalan gün hesapları `mutabik/engine/` altındaki saf Python fonksiyonlarında yapılır. Para için `decimal.Decimal` kullan, asla `float` kullanma.
2. **Yapay zekâ yalnızca okur, yorumlar ve metin yazar:** belgeden yapılandırılmış veri çıkarma, bulguları açıklama, takip sorusu yazma, madde taslağı önerme.
3. **Her çıkarılan alanın bir kaynağı (`kaynak`: belge + madde/sayfa) ve bir güven puanı (`guven`: 0–1) vardır.** `guven < 0.8` olan alanlar `belirsiz` olarak işaretlenir ve insana gider; hesaba onaysız girmez.
4. **Karar her zaman insandadır.** Mesaj gönderme, fatura onayı ve yenileme kararı için arayüzde açık bir onay butonu olur.
5. **RAG ve vektör veritabanı yok.** Bir vakanın tüm belgeleri modelin bağlamına sığar.
6. Gerçek e-posta, WhatsApp veya ERP bağlantısı yok; bunlar uygulama içinde simüle edilir.

## Teknik tercihler

- Python 3.11+, paket yönetimi `uv`
- Arayüz: FastAPI + Jinja (`web/`), düz CSS ve küçük JS; Node yok. Tasarım kuralları `docs/SPEC.md` §7'dedir: krem zemin, 4 px köşe, sabit sol akış menüsü ve sayfa çubuğu, her bölümde koyu başlık + tek cümle açıklama, renkli durum etiketleri, siyah düğme yalnızca sıradaki iş için, gölge ve renk geçişi yok, **emoji yok**. `app/` eski Streamlit arayüzüdür, yeni özellik eklenmez.
- Veri modelleri: Pydantic v2; kalıcı veri: JSON (`data/state/`, sürümlü)
- Testler: pytest. `tests/test_acceptance.py`'deki beklenen değerler `docs/SPEC.md` §6'dan gelir ve **her zaman geçmelidir.**
- LLM sağlayıcısı ortam değişkeniyle seçilir (`LLM_PROVIDER=anthropic` veya `eachlabs`). Tüm LLM çağrıları `mutabik/llm/client.py` üzerinden geçer.
- API anahtarları yalnızca `.env` dosyasında durur; `.env` commit edilmez.

## Çalışma şekli

- Şartnamedeki kilometre taşlarını (§8) **sırayla** uygula. Bir kilometre taşı bitmeden ve testleri geçmeden sonrakine geçme.
- Her kilometre taşından sonra kısa bir commit at.
- Şartnamede belirsiz bir nokta varsa tahmin etme, sor.
- Kullanıcıya görünen tüm metinler Türkçe olsun; emoji kullanma.
- Demo belgeleri `scripts/generate_demo_docs.py` ile `mutabik/demo_data.py`'den üretilir. Bir belgeyi değiştirince `scripts/warm_cache.py` ile önbelleği yeniden doldur.
