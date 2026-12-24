"""Web arayüzü: sayfalar açılır, yetkiler sunucuda denetlenir, takip akışı §6 sonucuna ulaşır (önbellekle, internetsiz)."""

import pytest
from fastapi.testclient import TestClient

from mutabik import config, portfolio, store
from mutabik.portfolio import FATURALAR


@pytest.fixture
def istemci(tmp_path, monkeypatch):
    monkeypatch.setenv("USE_CACHE", "1")
    monkeypatch.setattr(config, "STATE_DIR", tmp_path)
    monkeypatch.setattr(portfolio, "yuklenenleri_kaldir", lambda kod: None)  # test gerçek yüklemelere dokunmasın
    from web.uygulama import app

    return TestClient(app)


def kisi(c, k):
    """Kullanıcıyı arayüzdeki gibi, menüden değiştirir."""
    assert c.post("/kisi", data={"k": k}).status_code == 200


SAYFALAR = ["/", "/faturalar", "/sozlesmeler", "/tedarikciler", "/kritik-tarihler", "/takvim", "/takvim?ay=2026-11", "/iliski-haritasi",
            "/onaylarim", "/yeni-kontrol", "/arama", "/arama?q=fesih"]


def test_butun_sayfalar_acilir(istemci):
    for yol in SAYFALAR + [f"/{a}/{k}" for k in FATURALAR for a in ("fatura", "sozlesme", "tedarikci", "yenileme", "yeni-kontrol")]:
        assert istemci.get(yol).status_code == 200, yol


def test_rakamlar_sayfada(istemci):
    assert "35.685 TL" in istemci.get("/").text
    netorbit = istemci.get("/fatura/vaka1_atlas_netorbit").text
    assert "26.910 TL" in netorbit and "15.000 TL" in netorbit and "7.425 TL" in netorbit
    assert "4 gün" in istemci.get("/kritik-tarihler").text


def test_belge_orijinali_acilir(istemci):
    for kod in FATURALAR:
        for i, b in enumerate(portfolio.belgeler(kod)):
            assert istemci.get(f"/belge/{kod}/{i}").status_code == 200
            assert istemci.get(f"/dosya/{kod}/{i}").content == b.yol.read_bytes()
            if b.bicim == "PDF":
                assert istemci.get(f"/belge/{kod}/{i}/sayfa/0").content.startswith(b"\x89PNG")


def test_olmayan_adres_404(istemci):
    for yol in ("/yok", "/fatura/yok", "/belge/kalkan_koruma/99", "/dosya/kalkan_koruma/-1", "/belge/kalkan_koruma/0/sayfa/99"):
        assert istemci.get(yol).status_code == 404, yol


def test_takip_akisi_parlak(istemci):
    """Vaka 2: Muhasebe sorar, Zeynep onaylar, kalan fark 4.200 TL olur."""
    kod = "vaka2_atlas_parlak"
    istemci.get("/")
    m = store.yukle(kod).mesajlar[0]
    kisi(istemci, "AA")
    assert "gönderildi" in istemci.post(f"/fatura/{kod}/mesaj/{m.id}/gonder", data={"soru": m.soru}).text
    assert store.yukle(kod).mesajlar[0].durum == "gonderildi"

    kisi(istemci, "CE")  # sorunun muhatabı değil
    assert istemci.post(f"/onay/{kod}/{m.id}", data={"karar": "onay"}).status_code == 403
    kisi(istemci, "ZA")
    assert "Evet, hizmet alındı" in istemci.get("/onaylarim").text
    assert istemci.post(f"/onay/{kod}/{m.id}", data={"karar": "onay"}).status_code == 200
    assert portfolio.sonuc(store.yukle(kod)).fark_net == 4200


def test_fatura_kararini_yalniz_muhasebe_verir(istemci):
    yol = "/fatura/kalkan_koruma/karar"
    istemci.get("/")
    kisi(istemci, "KY")
    assert istemci.post(yol, data={"karar": "duzeltme"}).status_code == 403
    assert store.yukle("kalkan_koruma").muhasebe_onayi is None
    kisi(istemci, "AA")
    istemci.post(yol, data={"karar": "duzeltme"})
    assert "6.300 TL" in store.yukle("kalkan_koruma").muhasebe_onayi.karar
    istemci.post(yol, data={"karar": "geri"})
    assert store.yukle("kalkan_koruma").muhasebe_onayi is None


def test_yenileme_kararini_yalniz_satinalma_verir(istemci):
    yol = "/yenileme/vaka1_atlas_netorbit/karar"
    istemci.get("/")
    kisi(istemci, "AA")
    assert istemci.post(yol, data={"karar": "0"}).status_code == 403
    kisi(istemci, "KY")
    istemci.post(yol, data={"karar": "0"})
    assert store.yukle("vaka1_atlas_netorbit").yenileme_karari.karar.startswith("Koşullu fesih")
    istemci.post("/kritik-tarihler/vaka1_atlas_netorbit/bildirim")
    assert "60 günlük" in istemci.get("/kritik-tarihler").text


def test_yukleme_yalniz_belge_kabul_eder(istemci, monkeypatch):
    kaydedilen = []
    monkeypatch.setattr(portfolio, "belge_kaydet", lambda *a: kaydedilen.append(a))
    kisi(istemci, "AA")
    r = istemci.post("/yeni-kontrol/kalkan_koruma", files={"dosyalar": ("zararli.html", b"<script>", "text/html")})
    assert "eklenmedi" in r.text and not kaydedilen


def test_yuklenen_metin_kacislanir(istemci):
    assert "<script>alert" not in istemci.get("/arama?q=<script>alert(1)</script>").text


def test_sifirla(istemci):
    kisi(istemci, "AA")
    istemci.post("/fatura/mavi_sofra/karar", data={"karar": "onay"})
    assert store.yukle("mavi_sofra").muhasebe_onayi
    istemci.post("/sifirla")
    assert store.yukle("mavi_sofra").muhasebe_onayi is None


def test_akis_adimlari_ilerler(istemci):
    """Her fatura tek adımdadır; soru cevaplanınca karara, karar verilince tamama geçer."""
    from web import gorunum as g

    def adimlar():
        durumlar = portfolio.hepsini_hazirla()
        return {kod: g.adim(d) for kod, d in durumlar.items()}

    assert adimlar() == {"vaka1_atlas_netorbit": "soru", "vaka2_atlas_parlak": "soru", "kalkan_koruma": "karar",
                         "mavi_sofra": "karar", "hizli_ekip": "tamam"}
    kod = "vaka2_atlas_parlak"
    m = store.yukle(kod).mesajlar[0]
    kisi(istemci, "AA")
    istemci.post(f"/fatura/{kod}/mesaj/{m.id}/gonder", data={"soru": m.soru})
    kisi(istemci, "ZA")
    assert "Gelen soruyu cevaplayın" in istemci.get("/").text  # sıra iş sahibinde
    istemci.post(f"/onay/{kod}/{m.id}", data={"karar": "onay"})
    assert adimlar()[kod] == "karar"
    kisi(istemci, "AA")
    istemci.post(f"/fatura/{kod}/karar", data={"karar": "duzeltme"})
    assert adimlar()[kod] == "tamam"


def test_adim_suzgeci(istemci):
    karar = istemci.get("/faturalar?adim=karar").text
    assert "Karar bekleyen faturalar" in karar and "KK-2026-0311" in karar and "NB-2026-1187" not in karar
    assert istemci.get("/faturalar?adim=yok").status_code == 200


def test_sayfalar_yon_gosterir(istemci):
    """Her sayfada menüde tek etkin öğe ve sayfa çubuğu vardır; bölüm kimlikleri tektir."""
    import re

    for yol, etkin in (("/", "Genel bakış"), ("/faturalar?adim=karar", "Karar"), ("/fatura/kalkan_koruma", "Karar"),
                       ("/sozlesme/kalkan_koruma", "Sözleşmeler"), ("/kritik-tarihler", "Son tarihler"), ("/takvim", "Takvim")):
        html = istemci.get(yol).text
        menu = html[html.index('<nav aria-label="Ana menü">'):html.index("</header>")]
        isaretli = re.findall(r'<a [^>]*aria-current="page"[^>]*>(.*?)</a>', menu.split("</nav>")[0], re.S)
        assert len(isaretli) == 1 and etkin in isaretli[0], yol
        kimlikler = re.findall(r'<section class="bolum" id="([^"]+)"', html)
        assert len(kimlikler) == len(set(kimlikler)) >= 1, yol


def test_belgeler_tiklanmadan_onizlenmez(istemci):
    """Belge resmi yalnızca belgenin kendi sayfasında yüklenir; diğer sayfalarda belgeler ad olarak listelenir."""
    for yol in SAYFALAR + [f"/{a}/{k}" for k in FATURALAR for a in ("fatura", "sozlesme", "tedarikci", "yeni-kontrol")]:
        assert "<img" not in istemci.get(yol).text, yol
    ana = istemci.get("/").text
    assert "<details class=\"ac acilan\">" in ana and " open" not in ana[ana.index('id="belgeler"'):ana.index("<footer")]
    for kod in FATURALAR:
        assert ana.count(f'href="/belge/{kod}/') == len(portfolio.belgeler(kod))
    assert "<img" in istemci.get("/belge/kalkan_koruma/1").text
