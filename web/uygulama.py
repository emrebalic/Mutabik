"""Mutabık web arayüzü (FastAPI + Jinja).

    uv run uvicorn web.uygulama:app --port 8000

Sayfalar sunucuda çizilir; hesaplar `mutabik/engine/`, metinler `mutabik/llm/` üzerinden gelir. Kullanıcı (persona)
çerezde tutulur, adrese `?k=AA` eklenerek de seçilebilir. Durum değiştiren her işlem POST'tur ve yetki burada denetlenir.
"""

from __future__ import annotations

import threading
from datetime import timedelta
from functools import lru_cache
from io import BytesIO
from pathlib import Path
from urllib.parse import quote, unquote

import pypdfium2 as pdfium
from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from mutabik import config, portfolio, renewal, store
from mutabik.agent import runner, tools
from mutabik.engine.deadlines import yenileme_tutari
from mutabik.engine.money import tarih_yaz, tl_yaz, yuzde_yaz
from mutabik.extract.extractor import BELGE_TURLERI, belge_cikar, manifest_oku
from mutabik.llm.client import LLMHatasi, OnbellekteYok
from mutabik.portfolio import FATURALAR, KISILER, KONTROL_YETKILILERI, MUHASEBE, PERSONALAR, PROJELER, SATINALMA, donem_adi

from . import gorunum as g
from . import kayitlar

KLASOR = Path(__file__).resolve().parent
YUKLEME_UZANTILARI = {".pdf", ".png", ".jpg", ".jpeg"}
YUKLEME_SINIRI = 20 * 1024 * 1024
KARARLAR = ["Koşullu fesih bildirimi gönder, önerilen maddelerle yeniden müzakere et", "Süresinde fesih bildirimi gönder",
            "Mevcut şartlarla yenilenmesine izin ver"]

app = FastAPI(title="Mutabık", docs_url=None, redoc_url=None, openapi_url=None)
app.mount("/statik", StaticFiles(directory=KLASOR / "statik"), name="statik")
sablonlar = Jinja2Templates(directory=KLASOR / "sablonlar")
sablonlar.env.trim_blocks = sablonlar.env.lstrip_blocks = True
sablonlar.env.filters.update(tl=tl_yaz, yuzde=yuzde_yaz, tarih=tarih_yaz, uzun_tarih=g.kisa_tarih, madde=g.madde_kisa, bas=g.buyuk_bas,
                             sirali=lambda x: list(enumerate(x)), ton=g.kritik_tonu)
sablonlar.env.globals.update(FATURALAR=FATURALAR, KISILER=KISILER, PROJELER=PROJELER, PERSONALAR=PERSONALAR, donem_adi=donem_adi,
                             surum=int((KLASOR / "statik" / "stil.css").stat().st_mtime))

# Durum dosyaları okunup yazılırken istekler birbirini ezmesin.
kilit = threading.RLock()
_oneriler: dict[str, object] = {}


# ---------------------------------------------------------------- Ortak

class Veri:
    """Bir isteğin gördüğü durum: bütün vakalar, hesap sonuçları ve kullanıcı."""

    def __init__(self, kisi: str):
        self.kisi = kisi
        with kilit:
            self.durumlar = portfolio.hepsini_hazirla()
        self.sonuclar = {kod: portfolio.sonuc(d) for kod, d in self.durumlar.items()}
        self.akis = g.akis(self.durumlar, self.sonuclar, kisi)

    def __getitem__(self, kod: str):
        return FATURALAR[kod], self.durumlar[kod], self.sonuclar[kod]


def kisi_kodu(request: Request) -> str:
    for k in (request.query_params.get("k"), request.cookies.get("kisi")):
        if k in PERSONALAR:
            return k
    return MUHASEBE


def veri(request: Request) -> Veri:
    return Veri(kisi_kodu(request))


def fatura_kodu(kod: str) -> str:
    if kod not in FATURALAR:
        raise HTTPException(404, "Bu kayıt bulunamadı.")
    return kod


def sayfa(request: Request, v: Veri, ad: str, durum_kodu: int = 200, **ek) -> HTMLResponse:
    acil = g.acil(v.sonuclar)
    yanit = sablonlar.TemplateResponse(request, f"{ad}.html", {
        "kisi": KISILER[v.kisi], "sahip_mi": KISILER[v.kisi].rol == "İş sahibi", "durumlar": v.durumlar, "sonuclar": v.sonuclar,
        "acil_kod": acil[0] if acil else None, "akis": v.akis, "bugun": config.demo_today(),
        "bildirim": unquote(request.cookies.get("bildirim", "")), **ek,
    }, status_code=durum_kodu)
    if request.cookies.get("kisi") != v.kisi:
        yanit.set_cookie("kisi", v.kisi, samesite="lax")
    if request.cookies.get("bildirim"):
        yanit.delete_cookie("bildirim")
    return yanit


def don(adres: str, bildirim: str | None = None) -> RedirectResponse:
    yanit = RedirectResponse(adres, status_code=303)
    if bildirim:
        yanit.set_cookie("bildirim", quote(bildirim), max_age=30, samesite="lax", httponly=True)
    return yanit


def yetki(kisi: str, *izinli: str) -> None:
    if kisi not in izinli:
        raise HTTPException(403, "Bu işlem için yetkili kullanıcı: " + ", ".join(KISILER[k].ad for k in izinli) + ".")


@app.exception_handler(HTTPException)
def http_hatasi(request: Request, hata: HTTPException):
    return sayfa(request, veri(request), "hata", hata.status_code, baslik="Bu işlem yapılamadı" if hata.status_code == 403 else "Sayfa bulunamadı",
                 metin=hata.detail if isinstance(hata.detail, str) else "")


@app.exception_handler(404)
def bulunamadi(request: Request, hata):
    detay = getattr(hata, "detail", "")
    return sayfa(request, veri(request), "hata", 404, baslik="Sayfa bulunamadı",
                 metin=detay if detay and detay != "Not Found" else "Adres değişmiş veya yanlış yazılmış olabilir.")


@app.exception_handler(LLMHatasi)
def llm_hatasi(request: Request, hata: LLMHatasi):
    return sablonlar.TemplateResponse(request, "kurulum.html", {"hata": str(hata)}, status_code=503)


# ---------------------------------------------------------------- Sayfalar

@app.get("/saglik")
def saglik():
    return {"durum": "ok"}


@app.get("/", response_class=HTMLResponse)
def ana_sayfa(request: Request, v: Veri = Depends(veri)):
    if request.query_params.get("k") in PERSONALAR and KISILER[v.kisi].rol == "İş sahibi":
        yanit = don("/onaylarim")
        yanit.set_cookie("kisi", v.kisi, samesite="lax")
        return yanit
    return sayfa(request, v, "ana", etkin="genel", belgeler={kod: portfolio.belgeler(kod) for kod in FATURALAR},
                 fark=sum(s.fark_net for s in v.sonuclar.values()),
                 farkli=sum(1 for s in v.sonuclar.values() if s.fark_net > 0),
                 donem=donem_adi(next(iter(v.durumlar.values())).vaka), riskler=g.riskler(v.durumlar, v.sonuclar),
                 tarihler=g.tarihler(v.sonuclar), yukumlulukler=g.yukumlulukler(v.durumlar))


@app.get("/faturalar", response_class=HTMLResponse)
def faturalar(request: Request, adim: str | None = None, v: Veri = Depends(veri)):
    adim = adim if adim in g.ADIMLAR else None
    return sayfa(request, v, "faturalar", gruplar=g.fatura_gruplari(v.durumlar, v.sonuclar, v.akis["isler"], adim), adim=adim,
                 adimlar=g.ADIMLAR, etkin=adim or "faturalar", fark=sum(s.fark_net for s in v.sonuclar.values()),
                 donem=donem_adi(next(iter(v.durumlar.values())).vaka))


@app.get("/fatura/{kod}", response_class=HTMLResponse)
def fatura(request: Request, kod: str = Depends(fatura_kodu), v: Veri = Depends(veri)):
    f, d, s = v[kod]
    with kilit:
        bulgular = [g.bulgu_karti(d, s, b) for b in g.para_bulgulari(s)]
    k = s.kritik
    return sayfa(request, v, "fatura", kod=kod, f=f, d=d, s=s, vaka=d.vaka, sirada=v.akis["isler"][kod], etkin=v.akis["isler"][kod].adim, adimlar=g.adim_cubugu(d),
                 bulgular=bulgular,
                 uyumlar=g.uyumlar(s, d.vaka), hesap=g.hesap(s), toplam=g.tutar2(s.dogru_brut), alanlar=g.alanlar(d.vaka),
                 belirsizler=g.belirsiz_kurallar(d.vaka), belgeler=portfolio.belgeler(kod), takip=g.takip(kod, d),
                 vade=d.vaka.donem_bitis + timedelta(days=f.vade_gun), talep=g.talep_metni(d.vaka, f, s) if s.fark_net > 0 else None,
                 bekleyen_kanit=any(b.tur == "eksik_kanit" and b.durum == "beklemede" for b in s.bulgular),
                 cakismalar=[b for b in s.bulgular if b.tur == "cakisma"], onayci=KISILER[MUHASEBE], muhasebe_mi=v.kisi == MUHASEBE,
                 kontrol_yetkili=v.kisi in KONTROL_YETKILILERI,
                 uzama=yenileme_tutari(s.faturalanan_net, k.otomatik_yenileme_ay) if k and k.bulgu and k.kalan_gun >= 0 else None)


@app.get("/sozlesmeler", response_class=HTMLResponse)
def sozlesmeler(request: Request, v: Veri = Depends(veri)):
    return sayfa(request, v, "sozlesmeler", etkin="sozlesmeler", satirlar=g.sozlesme_satirlari(v.durumlar, v.sonuclar))


@app.get("/sozlesme/{kod}", response_class=HTMLResponse)
def sozlesme(request: Request, kod: str = Depends(fatura_kodu), v: Veri = Depends(veri)):
    f, d, s = v[kod]
    satirlar = g.kural_satirlari(d.vaka, s)
    return sayfa(request, v, "sozlesme", etkin="sozlesmeler", kod=kod, f=f, d=d, s=s, durum=g.sozlesme_durumu(d, s), kurallar=satirlar,
                 gruplar=list(dict.fromkeys(x["grup"] for x in satirlar)), cakismalar=[b for b in s.bulgular if b.tur == "cakisma"],
                 belgeler=portfolio.belgeler(kod), ton=g.kritik_tonu(s.kritik) if s.kritik else "notr")


@app.get("/tedarikciler", response_class=HTMLResponse)
def tedarikciler(request: Request, v: Veri = Depends(veri)):
    return sayfa(request, v, "tedarikciler", etkin="tedarikciler", satirlar=g.sozlesme_satirlari(v.durumlar, v.sonuclar),
                 donem=donem_adi(next(iter(v.durumlar.values())).vaka), farkli=sum(1 for s in v.sonuclar.values() if s.fark_net > 0),
                 ihlal=sum(1 for s in v.sonuclar.values() if s.sla and s.sla_indirimi))


@app.get("/tedarikci/{kod}", response_class=HTMLResponse)
def tedarikci(request: Request, kod: str = Depends(fatura_kodu), v: Veri = Depends(veri)):
    f, d, s = v[kod]
    a = renewal.analiz(kod)
    yeterli = bool(a and a.veri_yeterli)
    return sayfa(request, v, "tedarikci", etkin="tedarikciler", kod=kod, f=f, d=d, s=s, vaka=d.vaka, durum=g.sozlesme_durumu(d, s),
                 temsilci=KISILER[f.tedarikci_kisi], sahip=KISILER[f.sorumlu], analiz=a if yeterli else None, ay_sayisi=a.ay_sayisi if a else 0,
                 grafik=g.grafik(a, 960) if yeterli else None, gecmis=g.gecmis_satirlari(a) if yeterli else [], olcutler=g.sla_olcutleri(d.vaka, s),
                 bulgular=[{"baslik": g.bulgu_basligi(s, b), "ton": g.bulgu_tonu(b), "b": b} for b in g.para_bulgulari(s)],
                 belgeler=portfolio.belgeler(kod), ton=g.kritik_tonu(s.kritik) if s.kritik else "notr")


@app.get("/kritik-tarihler", response_class=HTMLResponse)
def kritik_tarihler(request: Request, v: Veri = Depends(veri)):
    acil = []
    for kod in g.acil(v.sonuclar):
        f, d, s = v[kod]
        acil.append({"kod": kod, "f": f, "d": d, "s": s, "k": s.kritik, "sahip": KISILER[f.sorumlu],
                     "tutar": yenileme_tutari(s.faturalanan_net, s.kritik.otomatik_yenileme_ay),
                     "cakisma": next((b for b in s.bulgular if b.tur == "cakisma"), None),
                     "sla_hedef": d.vaka.sla_kurallari[0].hedef_oran if d.vaka.sla_kurallari else None})
    return sayfa(request, v, "kritik", etkin="tarih", acil=acil, tarihler=g.tarihler(v.sonuclar), satinalma=KISILER[SATINALMA],
                 satinalma_mi=v.kisi == SATINALMA)


@app.get("/takvim", response_class=HTMLResponse)
def takvim(request: Request, ay: str | None = None, v: Veri = Depends(veri)):
    return sayfa(request, v, "takvim", etkin="takvim", t=g.takvim(v.durumlar, v.sonuclar, ay))


@app.get("/iliski-haritasi", response_class=HTMLResponse)
def harita(request: Request, v: Veri = Depends(veri)):
    satirlar = {x["kod"]: x for x in g.sozlesme_satirlari(v.durumlar, v.sonuclar)}
    projeler = [{"p": p, "ekip": ", ".join(KISILER[k].ad for k in p.ekip),
                 "satirlar": [satirlar[k] | {"belgeler": portfolio.belgeler(k)} for k, f in FATURALAR.items() if f.proje == pk]}
                for pk, p in PROJELER.items()]
    return sayfa(request, v, "harita", etkin="harita", projeler=projeler, belge_sayisi=sum(len(portfolio.belgeler(k)) for k in FATURALAR))


@app.get("/yenileme/{kod}", response_class=HTMLResponse)
def yenileme(request: Request, kod: str = Depends(fatura_kodu), v: Veri = Depends(veri)):
    f, d, s = v[kod]
    a = renewal.analiz(kod)
    if not (a and a.veri_yeterli):
        return sayfa(request, v, "yenileme", etkin="yenileme", kod=kod, f=f, d=d, a=None, ay_sayisi=a.ay_sayisi if a else 0)
    if kod not in _oneriler:
        _oneriler[kod] = renewal.oneri_yaz(a)
    return sayfa(request, v, "yenileme", etkin="yenileme", kod=kod, f=f, d=d, a=a, o=_oneriler[kod], grafik=g.grafik(a, 960), gecmis=g.gecmis_satirlari(a),
                 etiket=renewal.TASLAK_ETIKETI, kararlar=KARARLAR, satinalma=KISILER[SATINALMA], satinalma_mi=v.kisi == SATINALMA)


@app.get("/onaylarim", response_class=HTMLResponse)
def onaylarim(request: Request, v: Veri = Depends(veri)):
    return sayfa(request, v, "onaylarim", etkin="soru", kartlar=g.onay_kartlari(v.durumlar, v.sonuclar, v.kisi),
                 cevaplanan=[{"f": FATURALAR[kod], "m": m, "s": v.sonuclar[kod]}
                             for kod, _, m in g.bekleyen_mesajlar(v.durumlar, v.kisi, "cevaplandi")])


@app.get("/yeni-kontrol", response_class=HTMLResponse)
def yeni_kontrol_sec(request: Request):
    return don(f"/yeni-kontrol/{next(iter(FATURALAR))}")


@app.get("/yeni-kontrol/{kod}", response_class=HTMLResponse)
def yeni_kontrol(request: Request, kod: str = Depends(fatura_kodu), v: Veri = Depends(veri)):
    f, d, s = v[kod]
    return sayfa(request, v, "yeni_kontrol", etkin="faturalar", kod=kod, f=f, d=d, s=s, ozet=g.kontrol_ozeti(d, s), belgeler=portfolio.belgeler(kod),
                 turler=BELGE_TURLERI, ipuclari=g.TUR_IPUCLARI, yetkili=v.kisi in KONTROL_YETKILILERI,
                 yetkililer=", ".join(KISILER[k].ad for k in KONTROL_YETKILILERI))


@app.get("/arama", response_class=HTMLResponse)
def arama(request: Request, q: str = "", v: Veri = Depends(veri)):
    q = q.strip()[:120]
    gruplar = g.ara(q, v.durumlar, v.sonuclar) if q else []
    return sayfa(request, v, "arama", q=q, gruplar=gruplar, toplam=sum(len(x["satirlar"]) for x in gruplar))


def _belge(kod: str, sira: int):
    liste = portfolio.belgeler(fatura_kodu(kod))
    if not 0 <= sira < len(liste):
        raise HTTPException(404, "Bu belge bulunamadı.")
    return liste, liste[sira]


@app.get("/belge/{kod}/{sira}", response_class=HTMLResponse)
def belge(request: Request, kod: str, sira: int, v: Veri = Depends(veri)):
    liste, b = _belge(kod, sira)
    satirlar = kayitlar.belgeden(v.durumlar[kod].vaka, b.dosya)
    return sayfa(request, v, "belge", kod=kod, sira=sira, b=b, f=FATURALAR[kod], belgeler=liste, satirlar=satirlar[:60], toplam=len(satirlar),
                 sayfa_sayisi=_sayfalar(str(b.yol), b.yol.stat().st_mtime) if b.bicim == "PDF" else 0)


# PDFium iş parçacığı güvenli değildir; bütün PDF çizimleri bu kilitten geçer.
_pdf_kilidi = threading.Lock()


@lru_cache(maxsize=128)
def _sayfalar(yol: str, _degisim: float) -> int:
    with _pdf_kilidi, pdfium.PdfDocument(yol) as pdf:
        return min(len(pdf), 30)


@lru_cache(maxsize=48)
def _sayfa_resmi(yol: str, _degisim: float, no: int) -> bytes:
    with _pdf_kilidi, pdfium.PdfDocument(yol) as pdf:
        cikti = BytesIO()
        pdf[no].render(scale=2).to_pil().save(cikti, "PNG", optimize=True)
        return cikti.getvalue()


@app.get("/belge/{kod}/{sira}/sayfa/{no}")
def belge_sayfasi(kod: str, sira: int, no: int):
    """Orijinal PDF'in bir sayfası, görüntü olarak (tarayıcıdan bağımsız görünsün diye sunucuda çizilir)."""
    _, b = _belge(kod, sira)
    degisim = b.yol.stat().st_mtime
    if b.bicim != "PDF" or not 0 <= no < _sayfalar(str(b.yol), degisim):
        raise HTTPException(404, "Bu sayfa bulunamadı.")
    return Response(_sayfa_resmi(str(b.yol), degisim, no), media_type="image/png")


@app.get("/dosya/{kod}/{sira}")
def dosya(kod: str, sira: int, indir: bool = False):
    """Belgenin orijinal dosyası."""
    _, b = _belge(kod, sira)
    tur = {".pdf": "application/pdf", ".png": "image/png"}.get(b.yol.suffix.lower(), "image/jpeg")
    return FileResponse(b.yol, media_type=tur, filename=b.yol.name, content_disposition_type="attachment" if indir else "inline")


# ---------------------------------------------------------------- İşlemler

@app.post("/kisi")
def kisi_degistir(k: str = Form()):
    if k not in PERSONALAR:
        raise HTTPException(404, "Bu kullanıcı bulunamadı.")
    yanit = don("/onaylarim" if KISILER[k].rol == "İş sahibi" else "/", f"Kullanıcı: {KISILER[k].ad}, {KISILER[k].unvan}")
    yanit.set_cookie("kisi", k, samesite="lax")
    return yanit


@app.post("/sifirla")
def sifirla():
    with kilit:
        portfolio.sifirla_hepsi()
        _oneriler.clear()
        portfolio.hepsini_hazirla()
    return don("/", "Demo ilk hâline döndü.")


@app.post("/fatura/{kod}/taslak")
def taslak_hazirla(kod: str = Depends(fatura_kodu)):
    with kilit:
        d = portfolio.durum_hazirla(kod)
        runner.soru_taslaklari(d)
        store.kaydet(d)
    return don(f"/fatura/{kod}#soru", "Soru taslağı hazır.")


@app.post("/fatura/{kod}/mesaj/{mid}/gonder")
def mesaj_gonder(request: Request, mid: str, soru: str = Form(), kod: str = Depends(fatura_kodu)):
    kisi = kisi_kodu(request)
    yetki(kisi, *KONTROL_YETKILILERI)
    if not soru.strip():
        return don(f"/fatura/{kod}#soru", "Soru boş olamaz.")
    with kilit:
        d = portfolio.durum_hazirla(kod)
        m = next((m for m in d.mesajlar if m.id == mid and m.durum == "taslak"), None)
        if m is None:
            return don(f"/fatura/{kod}#soru", "Bu soru zaten gönderilmiş.")
        m.soru = soru.strip()
        tools.gelen_kutusuna_gonder(d, m.id, insan_onayi=True)
        runner._kayit(d, "insan", f"{KISILER[kisi].ad} {m.id} mesajını {m.alici_rol} kişisine gönderdi.")
        store.kaydet(d)
    return don(f"/fatura/{kod}#soru", f"Soru {m.alici_rol} kişisine gönderildi.")


@app.post("/fatura/{kod}/karar")
def fatura_karari(request: Request, karar: str = Form(), kod: str = Depends(fatura_kodu)):
    kisi = kisi_kodu(request)
    yetki(kisi, MUHASEBE)
    with kilit:
        d = portfolio.durum_hazirla(kod)
        s = portfolio.sonuc(d)
        if karar == "geri":
            if d.muhasebe_onayi and d.muhasebe_onayi.geri_alinabilir:
                d.muhasebe_onayi = None
            mesaj = "Karar geri alındı."
        elif d.muhasebe_onayi:
            return don(f"/fatura/{kod}#karar", "Bu fatura için karar zaten verilmiş.")
        elif karar == "duzeltme" and s.fark_net > 0:
            d.muhasebe_onayi = store.Onay(
                rol="Muhasebe", karar=f"Düzeltme faturası istendi: {tl_yaz(s.fark_net)} net / {tl_yaz(s.fark_brut)} brüt (simülasyon)",
                zaman=store.zaman_damgasi(), ozet={"dogru_net": str(s.dogru_net), "fark_net": str(s.fark_net)}, not_=KISILER[kisi].ad)
            mesaj = "Düzeltme faturası talebi kaydedildi."
        elif karar == "onay":
            d.muhasebe_onayi = store.Onay(
                rol="Muhasebe", karar=f"Fatura olduğu gibi onaylandı: {tl_yaz(s.faturalanan_net)} net ve ERP'ye aktarıldı (simülasyon)",
                zaman=store.zaman_damgasi(), not_=KISILER[kisi].ad)
            mesaj = "Fatura onaylandı ve ERP'ye gönderildi (simülasyon)."
        else:
            raise HTTPException(404, "Bu karar geçerli değil.")
        store.kaydet(d)
    return don(f"/fatura/{kod}#karar", mesaj)


@app.post("/fatura/{kod}/alan")
def alan_onayla(request: Request, liste: str = Form(), sira: int = Form(), kod: str = Depends(fatura_kodu)):
    kisi = kisi_kodu(request)
    yetki(kisi, *KONTROL_YETKILILERI)
    with kilit:
        d = portfolio.durum_hazirla(kod)
        alan = next((x for x in g.belirsiz_kurallar(d.vaka) if x["liste"] == liste and x["sira"] == sira), None)
        if alan is None:
            return don(f"/fatura/{kod}#alanlar", "Bu alan zaten onaylanmış.")
        hedef = getattr(d.vaka, alan["liste"])
        hedef[sira] = hedef[sira].onayla(KISILER[kisi].ad)
        runner._kayit(d, "insan", f"{KISILER[kisi].ad} belirsiz alanı onayladı: {alan['etiket']} ({alan['kaynak']}).")
        store.kaydet(d)
    return don(f"/fatura/{kod}#alanlar", f"Onaylandı: {alan['etiket']}. Hesap güncellendi.")


@app.post("/onay/{kod}/{mid}")
def soru_cevapla(request: Request, mid: str, karar: str = Form(), not_: str = Form("", alias="not"), kod: str = Depends(fatura_kodu)):
    kisi = kisi_kodu(request)
    with kilit:
        d = portfolio.durum_hazirla(kod)
        m = next((m for m in d.mesajlar if m.id == mid and m.durum == "gonderildi"), None)
        if m is None:
            return don("/onaylarim", "Bu soru zaten cevaplanmış.")
        if m.alici_rol != KISILER[kisi].ad:
            raise HTTPException(403, f"Bu soruyu {m.alici_rol} cevaplayabilir.")
        etiket = next((e for e, k in portfolio.cevap_secenekleri(m, portfolio.sonuc(d)) if k == karar), None)
        if etiket is None:
            raise HTTPException(404, "Bu cevap geçerli değil.")
        m.cevap = etiket + (f". {not_.strip()}" if not_.strip() else "")
        m.acik_karar, m.cevaplayan, m.durum = karar, KISILER[kisi].ad, "cevaplandi"
        runner._kayit(d, "insan", f"{KISILER[kisi].ad} {m.id} mesajını cevapladı (açık karar: {karar}).")
        runner.cevabi_isle(d, m.id)
        store.kaydet(d)
    return don("/onaylarim", "Cevabınız iletildi, hesap güncellendi.")


@app.post("/kritik-tarihler/{kod}/bildirim")
def bildirim_hazirla(request: Request, kod: str = Depends(fatura_kodu)):
    yetki(kisi_kodu(request), SATINALMA)
    with kilit:
        d = portfolio.durum_hazirla(kod)
        d.bildirim_taslagi = g.bildirim_metni(FATURALAR[kod], d, portfolio.sonuc(d))
        store.kaydet(d)
    return don("/kritik-tarihler#taslak", "Fesih bildirimi taslağı hazır.")


@app.post("/yenileme/{kod}/karar")
def yenileme_karari(request: Request, karar: str = Form(), kod: str = Depends(fatura_kodu)):
    kisi = kisi_kodu(request)
    yetki(kisi, SATINALMA)
    with kilit:
        d = portfolio.durum_hazirla(kod)
        if karar == "geri":
            d.yenileme_karari, mesaj = None, "Yenileme kararı geri alındı."
        elif karar in ("0", "1", "2"):
            d.yenileme_karari = store.Onay(rol="Satın Alma", karar=KARARLAR[int(karar)] + " (gönderim simülasyon)",
                                           zaman=store.zaman_damgasi(), not_=KISILER[kisi].ad)
            mesaj = "Yenileme kararı kaydedildi."
        else:
            raise HTTPException(404, "Bu karar geçerli değil.")
        store.kaydet(d)
    return don(f"/yenileme/{kod}#karar", mesaj)


@app.post("/yeni-kontrol/{kod}")
def kontrol_calistir(request: Request, dosyalar: list[UploadFile] = File(default=[]), turler: list[str] = Form(default=[]),
                     kod: str = Depends(fatura_kodu)):
    yetki(kisi_kodu(request), *KONTROL_YETKILILERI)
    adres, yeni = f"/yeni-kontrol/{kod}", []
    for i, x in enumerate(x for x in dosyalar if x.filename):
        ad = Path(x.filename.replace("\\", "/")).name
        icerik = x.file.read(YUKLEME_SINIRI + 1)
        if Path(ad).suffix.lower() not in YUKLEME_UZANTILARI:
            return don(adres, f"{ad} eklenmedi: yalnızca PDF, PNG ve JPG yüklenebilir.")
        if len(icerik) > YUKLEME_SINIRI:
            return don(adres, f"{ad} eklenmedi: dosya 20 MB'tan büyük.")
        yeni.append((ad, icerik, turler[i] if i < len(turler) and turler[i] in BELGE_TURLERI else g.tur_tahmini(ad)))
    kaydedilen: list[str] = []
    with kilit:
        try:
            # Önce yalnızca yeni belgeler okunur; okunamazsa mevcut sorular ve onaylar korunur.
            kalemler = manifest_oku(config.DATA_DIR / kod).kalem_listesi
            for ad, icerik, tur in yeni:
                tanim = portfolio.belge_kaydet(kod, ad, icerik, tur)
                kaydedilen.append(tanim.dosya)
                belge_cikar(config.DATA_DIR / kod / tanim.dosya, tanim.tur, kalemler)
            portfolio.durum_hazirla(kod, yeniden=True)
        except LLMHatasi as hata:
            for x in kaydedilen:
                portfolio.belge_kaldir(kod, x)
            if isinstance(hata, OnbellekteYok):
                return don(adres, "Yeni belge okunamadı: internetsiz modda yalnızca kayıtlı belgeler okunur. Sorular ve onaylar değişmedi.")
            return don(adres, "Belgeler okunamadı. İnternet bağlantısını ve EACHLABS_API_KEY değerini kontrol edin. Sorular ve onaylar değişmedi.")
    return don(adres, "Kontrol tamamlandı." + (f" {len(kaydedilen)} belge eklendi." if kaydedilen else ""))
