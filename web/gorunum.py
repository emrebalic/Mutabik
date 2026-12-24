"""Sayfaların görünüm verileri: motorun sonuçlarını şablonların kullandığı düz yapılara çevirir.

Burada para, oran veya tarih hesabı yapılmaz; bütün rakamlar `mutabik/engine/` sonuçlarından gelir.
"""

from __future__ import annotations

import calendar
import re
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

from mutabik import config, renewal, store
from mutabik.agent import tools
from mutabik.engine.conflicts import ALAN_ADLARI, deger_yaz
from mutabik.engine.deadlines import yenileme_tutari
from mutabik.engine.money import KDV_ORANI, D, kdv, tarih_yaz, tl, tl_yaz, yuzde_yaz
from mutabik.explain import aciklama_yaz
from mutabik.portfolio import (
    AYLAR,
    FATURALAR,
    KISILER,
    KONTROL_YETKILILERI,
    MUHASEBE,
    PROJELER,
    SATINALMA,
    belgeler,
    bulgu_kalemi,
    cevap_secenekleri,
    donem_adi,
)

from . import kayitlar

PARA_TURLERI = ("miktar_farki", "fiyat_farki", "sla_indirimi", "eksik_kanit")


# ---------------------------------------------------------------- Biçim

def kisa_tarih(t: date) -> str:
    return f"{t.day} {AYLAR[t.month - 1]} {t.year}"


def tutar2(x) -> str:
    return f"{tl(x):,.2f}".replace(",", "_").replace(".", ",").replace("_", ".")


def madde_kisa(kaynak: str) -> str:
    """'Ana sözleşme, Madde 7.1' → 'md. 7.1'; 'Ek Protokol 2, Madde 1' → 'EP2 md. 1'; 'Ek-1 …, Satır 3' → 'Ek-1 s. 3'."""
    m = re.search(r"Madde\s*([\d.]+)", kaynak)
    ep = re.search(r"Ek Protokol\s*(\d+)", kaynak)
    if m:
        return (f"EP{ep.group(1)} " if ep else "") + f"md. {m.group(1).rstrip('.')}"
    s = re.search(r"Ek-(\d+).*?Satır\s*(\d+)", kaynak)
    if s:
        return f"Ek-{s.group(1)} s. {s.group(2)}"
    return re.split(r",| — ", kaynak)[0]


def kisa_ad(kod: str) -> str:
    return FATURALAR[kod].tedarikci.split()[0]


def buyuk_bas(s: str) -> str:
    return s[0].upper() + s[1:]


# ---------------------------------------------------------------- Durumlar
# Ton: kritik (kırmızı) · uyari (turuncu) · bekle (mavi) · ok (yeşil) · notr

@dataclass
class Durum:
    metin: str
    ton: str


def kalan_tonu(kalan: int, uzar: bool = True) -> str:
    if kalan < 0:
        return "notr"
    if kalan <= 30 and uzar:
        return "kritik"
    return "uyari" if kalan <= 90 else "notr"


def kritik_tonu(k) -> str:
    return kalan_tonu(k.kalan_gun, bool(k.otomatik_yenileme_ay))


def sozlesme_durumu(d, s) -> Durum:
    k = s.kritik
    if k and k.bulgu and k.kalan_gun >= 0:
        return Durum("Fesih kararı", "kritik")
    if s.fark_net > 0:
        return Durum("Faturada fark", "uyari")
    if k and 0 <= k.kalan_gun <= 90:
        return Durum("Yenileme yaklaşıyor", "uyari")
    return Durum("Onaylandı" if d.muhasebe_onayi else "Uyumlu", "ok")


# ---------------------------------------------------------------- Akış
# Her fatura tek bir adımdadır: kontrol (belirsiz alan onayı) → soru (iş sahibi) → karar (Muhasebe) → tamam.

ADIMLAR = {
    "kontrol": ("Kontrol", "Yapay zekânın emin olamadığı alanlar. Belgeyle karşılaştırılıp onaylanacak."),
    "soru": ("Soru", "Kanıtı eksik kalemler. İş sahibi cevaplayınca karar verilecek."),
    "karar": ("Karar", "Kontrolü ve soruları biten faturalar. Muhasebe düzeltme ister ya da onaylar."),
    "tamam": ("Tamam", "Kararı verilmiş faturalar."),
}


def adim(d) -> str:
    if d.muhasebe_onayi:
        return "tamam"
    if belirsiz_kurallar(d.vaka):
        return "kontrol"
    return "soru" if any(m.durum != "cevaplandi" for m in d.mesajlar) else "karar"


@dataclass
class Is:
    """Bir faturanın (veya sözleşmenin) sıradaki işi: ne yapılacak, sıra kimde, nerede yapılır."""
    kod: str
    adim: str
    metin: str
    kimde: tuple[str, ...]
    adres: str
    neden: str = ""

    def kisiler(self) -> str:
        return " veya ".join(KISILER[k].ad for k in self.kimde)


def siradaki_is(kod: str, d, s) -> Is:
    a, yol = adim(d), f"/fatura/{kod}"
    if a == "kontrol":
        n = len(belirsiz_kurallar(d.vaka))
        return Is(kod, a, f"{n} belirsiz alanı onaylayın", KONTROL_YETKILILERI, yol + "#alanlar", "Yapay zekâ emin olamadı")
    if a == "soru":
        neden = ", ".join(bulgu_basligi(s, b) for b in s.bulgular if any(m.bulgu_id == b.id and m.durum != "cevaplandi" for m in d.mesajlar))
        if any(m.durum == "taslak" for m in d.mesajlar):
            return Is(kod, a, "Soru taslağını okuyup gönderin", KONTROL_YETKILILERI, yol + "#soru", neden)
        return Is(kod, a, "Gelen soruyu cevaplayın", (FATURALAR[kod].sorumlu,), "/onaylarim", neden)
    if a == "karar":
        if s.fark_net > 0:
            return Is(kod, a, "Düzeltme faturası isteyin", (MUHASEBE,), yol + "#karar", f"{tl_yaz(s.fark_net)} fark var")
        return Is(kod, a, "Onaylayıp ERP'ye gönderin", (MUHASEBE,), yol + "#karar", "Fatura sözleşmeyle uyumlu")
    return Is(kod, a, "İş kalmadı", (), yol)


def akis(durumlar, sonuclar, kisi: str) -> dict:
    """Sol menüdeki akış, faturaların sıradaki işleri ve kullanıcının kendi iş listesi."""
    isler = {kod: siradaki_is(kod, d, sonuclar[kod]) for kod, d in durumlar.items()}
    fatura = [{"kod": a, "ad": ad, "sayi": sum(1 for x in isler.values() if x.adim == a),
               "bende": sum(1 for x in isler.values() if x.adim == a and kisi in x.kimde),
               "adres": "/onaylarim" if a == "soru" and KISILER[kisi].rol == "İş sahibi" else f"/faturalar?adim={a}"}
              for a, (ad, _) in ADIMLAR.items()]
    acil_kodlar = [k for k in acil(sonuclar) if not durumlar[k].yenileme_karari]
    yenileme = [Is(k, "yenileme", "Yenileme kararını verin", (SATINALMA,), f"/yenileme/{k}#karar",
                   f"Fesih bildirimine {sonuclar[k].kritik.kalan_gun} gün kaldı") for k in acil_kodlar]
    benim = [x for x in yenileme + sorted(isler.values(), key=lambda x: list(ADIMLAR).index(x.adim)) if kisi in x.kimde]
    return {"fatura": fatura, "isler": isler, "benim": benim, "ilk": benim[0] if benim else None,
            "baskasinda": [x for x in yenileme + list(isler.values()) if x.kimde and kisi not in x.kimde],
            "kalan_gun": sonuclar[acil_kodlar[0]].kritik.kalan_gun if acil_kodlar else None,
            "yenileme_bende": sum(1 for x in yenileme if kisi in x.kimde),
            "yenileme_adres": f"/yenileme/{(acil_kodlar or acil(sonuclar) or [next(iter(FATURALAR))])[0]}"}


def adim_cubugu(d) -> list[dict]:
    """Bir faturanın dört adımı ve her birinin durumu: bitti | simdi | sirada."""
    sira = list(ADIMLAR).index(adim(d))
    return [{"ad": ad, "durum": "bitti" if i < sira or (i == sira == 3) else "simdi" if i == sira else "sirada"}
            for i, (ad, _) in enumerate(ADIMLAR.values())]


# ---------------------------------------------------------------- Bulgular

def para_bulgulari(s) -> list:
    return [b for b in s.bulgular if b.tur in PARA_TURLERI]


def bulgu_birimi(s, b) -> str:
    k = bulgu_kalemi(b.id, s)
    return k.birim if k else ""


def bulgu_basligi(s, b) -> str:
    birim = bulgu_birimi(s, b)
    if b.tur == "miktar_farki":
        return f"Kanıtsız {b.detay.get('fark_miktar')} {birim}".strip()
    if b.tur == "sla_indirimi":
        return "Uygulanmayan SLA indirimi"
    if b.tur == "fiyat_farki":
        if b.detay.get("alt_tur") == "yanlis_fiyat":
            return f"Yanlış birim fiyat: {b.detay.get('kalem', '')}".strip(": ")
        return "Yeni fiyat yürürlükten önce uygulanmış"
    if b.tur == "eksik_kanit" and b.detay.get("miktar"):
        return f"Doğrulanamayan {b.detay['miktar']} {b.detay.get('birim', birim)}"
    return b.baslik


def bulgu_tonu(b) -> str:
    return {"sla_indirimi": "kritik", "eksik_kanit": "bekle"}.get(b.tur, "uyari")


def aciklama(d, b) -> str:
    """Yapay zekâ açıklaması; bir kez yazılır ve demo durumunda saklanır."""
    anahtar = f"{b.id}|{b.tutar_net}|{b.aciklama}"
    if anahtar not in d.aciklamalar:
        d.aciklamalar[anahtar], _ = aciklama_yaz(b)
        store.kaydet(d)
    return d.aciklamalar[anahtar]


def bulgu_karti(d, s, b) -> dict:
    birim = bulgu_birimi(s, b)
    m = next((m for m in d.mesajlar if m.bulgu_id == b.id), None)
    durum = None
    if m:
        durum = {"gonderildi": Durum("İş sahibine soruldu", "bekle"), "taslak": Durum("Soru taslağı hazır", "yz"),
                 "cevaplandi": Durum(f"{m.cevaplayan or 'İş sahibi'} cevapladı", "ok")}[m.durum]
    dip = None
    if b.tur == "miktar_farki":
        kisa = f"Faturada {b.detay.get('faturalanan_miktar')} {birim}, onaylı hizmet kabulünde {b.detay.get('onayli_miktar')} {birim}."
    elif b.tur == "sla_indirimi":
        if b.detay.get("yontem") == "birlesik":
            dayanak = f"{s.sla.toplam} kaydın {s.sla.birlesik_basarili}'i tüm hedefleri tuttu: {yuzde_yaz(s.sla.birlesik_oran)}"
        else:
            dayanak = f"Hedef bazlı en düşük oran {yuzde_yaz(b.detay['kullanilan_oran'])}"
        kisa = (f"{dayanak} (hedef {yuzde_yaz(b.detay['hedef'])}). Sözleşmeye göre {yuzde_yaz(b.detay['indirim_orani'])} "
                "indirim uygulanmalı.")
        yontem = kayitlar.YONTEM.get(b.detay.get("yontem"), b.detay.get("yontem"))
        dip = (f"İlk yanıt {yuzde_yaz(s.sla.ilk_yanit_oran)}, çözüm {yuzde_yaz(s.sla.cozum_oran)}, birleşik "
               f"{yuzde_yaz(s.sla.birlesik_oran)}. Sözleşmedeki yöntem: {yontem}.")
    else:
        kisa = b.aciklama
    return {"baslik": bulgu_basligi(s, b), "ton": bulgu_tonu(b), "tutar": b.tutar_net, "durum": durum, "kisa": kisa, "dip": dip,
            "yz": aciklama(d, b), "kaynak": " · ".join(madde_kisa(k) for k in dict.fromkeys(b.kaynaklar))}


def uyumlar(s, v) -> list[tuple[str, str]]:
    out = []
    if s.fiyat_farki == 0:
        for k in v.fiyat_kurallari[:1]:
            out.append((f"Birim fiyat {tl_yaz(k.birim_fiyat)}/{k.birim}", f"{madde_kisa(k.kaynak)} ile uyumlu"))
    if s.sla and s.sla_indirimi == 0 and s.sla.birlesik_oran is not None:
        out.append((f"SLA {yuzde_yaz(s.sla.birlesik_oran)}", "hedefin üzerinde"))
    elif not s.sla:
        out.append(("SLA maddesi yok", "yalnızca miktar ve fiyat kontrol edildi"))
    if s.miktar_farki == 0 and not s.belirsiz_bedel:
        out += [(f"{k.kalem}: {k.faturalanan_miktar} {k.birim}", "kabul kaydıyla uyumlu") for k in s.kalemler]
    return out


def hesap(s) -> list[tuple[str, str]]:
    satirlar, cok = [], len(s.kalemler) > 1
    for k in s.kalemler:
        on = f"{k.kalem}: " if cok else ""
        for f in k.kabuller:
            if f.kayit.durum == "onayli" and f.bedel is not None:
                ek = (f" ({tarih_yaz(f.kayit.baslangic)[:5]}–{tarih_yaz(f.kayit.bitis)[:5]})"
                      if len(k.kabuller) > 1 and not cok else "")
                satirlar.append((f"{on}{f.kayit.miktar} {k.birim} × {tl_yaz(f.birim_fiyat)}{ek}", tutar2(f.bedel)))
        if k.belirsiz_miktar:
            satirlar.append((f"{on}Doğrulanamayan {k.belirsiz_miktar} {k.birim}, onay bekliyor (hesaba katılmadı)", "0,00"))
    if s.sla_indirimi:
        satirlar.append((f"SLA indirimi {yuzde_yaz(s.sla_indirim.indirim_orani)}", "−" + tutar2(s.sla_indirimi)))
    satirlar.append((f"KDV {yuzde_yaz(KDV_ORANI)}", tutar2(kdv(s.dogru_net))))
    return satirlar


def alanlar(v) -> list[dict]:
    """Çıkarılan bütün alanlar; olay / destek kayıtları tek satırda özetlenir."""
    kanit = kayitlar.kanitlar(v)
    out = [{"grup": x.grup, "ne": x.ne, "deger": x.deger, "kaynak": x.kaynak, "guven": f"{x.kayit.guven:.2f}",
            "durum": x.durum, "belirsiz": x.belirsiz}
           for x in kayitlar.kurallar(v) + [x for x in kanit if x.grup != "Kayıt"]]
    kayit = [x for x in kanit if x.grup == "Kayıt"]
    if kayit:
        ort = sum(x.kayit.guven for x in kayit) / len(kayit)
        belirsiz = sum(1 for x in kayit if x.belirsiz)
        out.append({"grup": "Kayıt", "ne": "Olay, destek ve teslimat kayıtları", "deger": f"{len(kayit)} kayıt, zaman damgalarıyla",
                    "kaynak": kayit[0].kaynak.rsplit(",", 1)[0], "guven": f"{ort:.2f}",
                    "durum": f"{belirsiz} belirsiz" if belirsiz else "Net", "belirsiz": bool(belirsiz)})
    return out


def belirsiz_kurallar(v) -> list[dict]:
    """İnsan onayı bekleyen sözleşme / kayıt alanları. Belirsiz kabul kayıtlarını takip ajanı iş sahibine sorar."""
    adlar = {
        "fiyat_kurallari": lambda k: f"Birim fiyat {tl_yaz(k.birim_fiyat)}/{k.birim}",
        "sla_kurallari": lambda k: f"SLA kuralı (hedef {yuzde_yaz(k.hedef_oran)})",
        "sure_alanlari": lambda a: f"{ALAN_ADLARI[a.alan]}: {deger_yaz(a.alan, a.deger)}",
        "destek_talepleri": lambda t: f"Kayıt {t.id}",
    }
    return [{"etiket": ad(x), "liste": liste, "sira": i, "kaynak": x.kaynak, "guven": f"{x.guven:.2f}"}
            for liste, ad in adlar.items() for i, x in enumerate(getattr(v, liste)) if x.belirsiz]


def talep_metni(v, f, s) -> str:
    kalemler = [f"- {ad}: {tl_yaz(t)}" for ad, t in (("Miktar farkı", s.miktar_farki), ("Fiyat farkı", s.fiyat_farki),
                                                     ("Uygulanmamış SLA indirimi", s.sla_indirimi)) if t]
    return (f"Sayın {v.tedarikci} yetkilisi,\n\n{f.fatura_no} numaralı {donem_adi(v)} faturanız sözleşme, hizmet kabul ve "
            f"SLA kayıtlarına göre kontrol edilmiştir. Faturalanan {tl_yaz(s.faturalanan_net)} net tutar yerine "
            f"{tl_yaz(s.dogru_net)} net ({tl_yaz(s.dogru_brut)} KDV dahil) faturalanması gerekmektedir.\n\n"
            "Fark kalemleri:\n" + "\n".join(kalemler) +
            f"\n\nToplam fark: {tl_yaz(s.fark_net)} net / {tl_yaz(s.fark_brut)} KDV dahil. Düzeltme faturası "
            f"düzenlemenizi rica ederiz.\n\nSaygılarımızla,\n{v.musteri} — Muhasebe")


def bildirim_metni(f, d, s) -> str:
    k = s.kritik
    sla = (f" {donem_adi(d.vaka)} döneminde birleşik SLA oranı {yuzde_yaz(s.sla.birlesik_oran)} olarak gerçekleşmiş, "
           "sözleşmedeki hedefin altında kalmıştır.") if s.sla and s.sla_indirimi else ""
    return (f"Sayın {f.tedarikci} yetkilisi,\n\n{f.sozlesme_no} sayılı {f.sozlesme_adi} kapsamında, sözleşmenin "
            f"{tarih_yaz(k.bitis)} tarihinde sona ermesinin ardından aynı şartlarla otomatik olarak yenilenmesini "
            f"istemediğimizi, {s.sure.fesih_ihbar_gun} günlük bildirim süresine uygun olarak bildiririz.{sla}\n\n"
            "Hizmet seviyesi, faturalama kanıtı ve indirim kademelerine ilişkin güncellenmiş şartlarla yeni bir "
            "sözleşme için görüşmeye açığız.\n\nSaygılarımızla,\nAtlas Lojistik A.Ş. — Satın Alma")


# ---------------------------------------------------------------- Liste satırları

def fatura_gruplari(durumlar, sonuclar, isler: dict, yalniz: str | None = None) -> list[dict]:
    """Faturalar, bulundukları adıma göre; `yalniz` verilirse tek adım."""
    out = []
    for a, (ad, aciklama_) in ADIMLAR.items():
        satirlar = [{"kod": kod, "f": f, "s": sonuclar[kod], "is": isler[kod],
                     "bulgu": ", ".join(dict.fromkeys(bulgu_basligi(sonuclar[kod], b) for b in para_bulgulari(sonuclar[kod]))) or "Fark yok",
                     "karar": durumlar[kod].muhasebe_onayi}
                    for kod, f in FATURALAR.items() if isler[kod].adim == a]
        if satirlar and yalniz in (None, a):
            out.append({"kod": a, "ad": ad, "aciklama": aciklama_, "satirlar": satirlar})
    return out


def sozlesme_satirlari(durumlar, sonuclar) -> list[dict]:
    out = []
    for kod, f in FATURALAR.items():
        d, s = durumlar[kod], sonuclar[kod]
        ekler = [b.ad for b in belgeler(kod) if b.tur in ("ek_protokol", "fiyat_cetveli")]
        out.append({"kod": kod, "f": f, "s": s, "proje": PROJELER[f.proje].ad, "durum": sozlesme_durumu(d, s),
                    "ad": buyuk_bas(f.sozlesme_adi), "kural": len(kayitlar.kurallar(d.vaka)), "ekler": ", ".join(ekler),
                    "cakisma": sum(1 for b in s.bulgular if b.tur == "cakisma"),
                    "temsilci": KISILER[f.tedarikci_kisi], "sla_hedef": d.vaka.sla_kurallari[0].hedef_oran if d.vaka.sla_kurallari else None})
    return out


def riskler(durumlar, sonuclar) -> list[dict]:
    out = []
    for kod, s in sonuclar.items():
        for b in para_bulgulari(s):
            out.append({"kod": kod, "ted": FATURALAR[kod].tedarikci, "baslik": bulgu_basligi(s, b), "ton": bulgu_tonu(b),
                        "tutar": b.tutar_net, "kaynak": madde_kisa(b.kaynaklar[-1]) if b.kaynaklar else ""})
        for b in s.bulgular:
            if b.tur == "cakisma":
                out.append({"kod": kod, "ted": FATURALAR[kod].tedarikci, "ton": "uyari", "tutar": None,
                            "baslik": f"Madde çakışması: {' ↔ '.join(t['deger'] for t in b.detay['taraflar'])}",
                            "kaynak": madde_kisa(b.kaynaklar[-1]) if b.kaynaklar else ""})
    return sorted(out, key=lambda r: r["tutar"] or Decimal(0), reverse=True)


def tarihler(sonuclar) -> list[dict]:
    out = [{"kod": kod, "ted": FATURALAR[kod].tedarikci, "k": s.kritik, "ton": kritik_tonu(s.kritik),
            "uzama": yenileme_tutari(s.faturalanan_net, s.kritik.otomatik_yenileme_ay)}
           for kod, s in sonuclar.items() if s.kritik]
    return sorted(out, key=lambda x: x["k"].kalan_gun)


def yukumlulukler(durumlar) -> list[dict]:
    return [{"kod": kod, "ted": FATURALAR[kod].tedarikci, "kim": y.kim, "ne": y.ne, "kaynak": madde_kisa(y.kaynak)}
            for kod, d in durumlar.items() for y in d.vaka.yukumlulukler]


def acil(sonuclar) -> list[str]:
    return [t["kod"] for t in tarihler(sonuclar) if t["k"].bulgu and t["k"].kalan_gun >= 0]


# ---------------------------------------------------------------- Takip ve onay

def takip(kod: str, d) -> dict:
    durumlar = {m.durum for m in d.mesajlar}
    durum = (Durum("Cevap bekleniyor", "bekle") if "gonderildi" in durumlar else Durum("Taslak hazır", "yz")
             if "taslak" in durumlar else Durum("Cevaplandı", "ok") if durumlar else Durum("Soru yok", "notr"))
    sorulmamis = [b for b in tools.bulgulari_getir(d)["sorulacak_bulgular"] if not b["zaten_soruldu"]]
    return {"durum": durum, "sahip": KISILER[FATURALAR[kod].sorumlu], "sorulmamis": sorulmamis, "mesajlar": d.mesajlar}


def bekleyen_mesajlar(durumlar, kisi: str, durum: str = "gonderildi") -> list[tuple]:
    return [(kod, d, m) for kod, d in durumlar.items() for m in d.mesajlar
            if m.durum == durum and m.alici_rol == KISILER[kisi].ad]


def karsilastirma(s, m) -> tuple[str, str, str, str]:
    k = bulgu_kalemi(m.bulgu_id, s)
    birim = k.birim if k else ""
    if m.bulgu_id.startswith("miktar_farki:") and k:
        return "Faturada", f"{k.faturalanan_miktar} {birim}", "Onaylı kabul", f"{k.onayli_miktar} {birim}"
    b = next((x for x in s.bulgular if x.id == m.bulgu_id), None)
    miktar = b.detay.get("miktar") if b else ""
    kaynak = (m.hedef_kayit or "").casefold()
    if "fiş" in kaynak or "fis" in kaynak:
        return "Saha fişinde, el yazısı", f"+{miktar} {birim}", "İmza", "Okunaksız"
    return "Doğrulanamayan kayıt", f"+{miktar} {birim}", "Durum", "Onay bekliyor"


def onay_kartlari(durumlar, sonuclar, kisi: str) -> list[dict]:
    return [{"kod": kod, "f": FATURALAR[kod], "m": m, "donem": donem_adi(d.vaka), "k": karsilastirma(sonuclar[kod], m),
             "secenek": cevap_secenekleri(m, sonuclar[kod]), "kaynak": " · ".join(madde_kisa(x) for x in m.kaynaklar)}
            for kod, d, m in bekleyen_mesajlar(durumlar, kisi)]


# ---------------------------------------------------------------- Sözleşme, SLA, yenileme

def kural_satirlari(v, s) -> list[dict]:
    cakismalar = [b for b in s.bulgular if b.tur == "cakisma"]
    gecersiz = {(t["kaynak"], ALAN_ADLARI[c.detay["alan"]]) for c in cakismalar for t in c.detay["taraflar"]
                if t["kaynak"] != c.detay.get("gecerli_kaynak")}
    out = []
    for x in kayitlar.kurallar(v):
        gecmedi = (x.kaynak, x.ne) in gecersiz
        out.append({"madde": madde_kisa(x.kaynak), "grup": x.grup, "ne": x.ne, "deger": x.deger, "kaynak": x.kaynak,
                    "guven": f"{x.kayit.guven:.2f}", "gecersiz": gecmedi, "belirsiz": x.belirsiz,
                    "durum": Durum("Geçersiz, ek protokolle değişti", "notr") if gecmedi
                    else Durum(x.durum, "uyari" if x.belirsiz else "ok")})
    return out


def sla_olcutleri(v, s) -> list[dict]:
    if not (s.sla and s.sla.birlesik_oran is not None):
        return []
    k = v.sla_kurallari[0]
    return [
        {"ad": "İlk yanıt", "hedef": f"en geç {k.ilk_yanit_dk} dk", "tutan": f"{s.sla.ilk_yanit_basarili}/{s.sla.toplam}",
         "oran": yuzde_yaz(s.sla.ilk_yanit_oran)},
        {"ad": "Çözüm", "hedef": f"en geç {k.cozum_dk} dk", "tutan": f"{s.sla.cozum_basarili}/{s.sla.toplam}",
         "oran": yuzde_yaz(s.sla.cozum_oran)},
        {"ad": "Birleşik, iki hedef birlikte", "hedef": f"en az {yuzde_yaz(k.hedef_oran)}",
         "tutan": f"{s.sla.birlesik_basarili}/{s.sla.toplam}", "oran": yuzde_yaz(s.sla.birlesik_oran),
         "alti": s.sla.birlesik_oran < k.hedef_oran},
    ]


def grafik(a, g: int = 500) -> dict:
    """SLA çizgi grafiğinin SVG noktaları. float yalnızca çizim içindir; oranlar motorda Decimal kalır."""
    y0, alt, ust = 24, 80.0, 100.0
    boy = 200

    def y(oran) -> float:
        return round(y0 + (ust - float(oran) * 100) / (ust - alt) * boy, 1)

    adim = (g - 80) / max(1, len(a.aylar) - 1)
    noktalar = [{"x": round(40 + i * adim, 1), "y": y(D(x["birlesik_sla"])), "oran": yuzde_yaz(D(x["birlesik_sla"])),
                 "ay": renewal._ay_adi(x["ay"]).split()[0]} for i, x in enumerate(a.aylar)]
    return {"g": g, "b": y0 + boy + 44, "noktalar": noktalar, "yol": " ".join(f"{n['x']},{n['y']}" for n in noktalar),
            "hedef_y": y(a.sla_hedef), "hedef": yuzde_yaz(a.sla_hedef)}


def gecmis_satirlari(a) -> list[dict]:
    return [{"ay": renewal._ay_adi(x["ay"]), "sla": yuzde_yaz(D(x["birlesik_sla"])), "alti": D(x["birlesik_sla"]) < a.sla_hedef,
             "saat": f"{D(x['kanitsiz_saat'])} saat", "tutar": tl_yaz(D(x["kanitsiz_tl"]))} for x in a.aylar]


# ---------------------------------------------------------------- Takvim

GUNLER = ["Pzt", "Sal", "Çar", "Per", "Cum", "Cmt", "Paz"]


def olaylar(durumlar, sonuclar) -> list[dict]:
    bugun, out = config.demo_today(), []
    for kod, f in FATURALAR.items():
        s, v, kisa = sonuclar[kod], durumlar[kod].vaka, kisa_ad(kod)
        proje = PROJELER[f.proje].ad
        if s.kritik:
            ton = kalan_tonu((s.kritik.son_bildirim - bugun).days, bool(s.kritik.otomatik_yenileme_ay))
            out.append({"tarih": s.kritik.son_bildirim, "baslik": f"{kisa}: fesih bildirimi son gün", "proje": proje, "ton": ton})
        out.append({"tarih": v.donem_bitis + timedelta(days=f.vade_gun), "baslik": f"{kisa}: ödeme vadesi", "proje": proje, "ton": "notr"})
        out += [{"tarih": y.son_tarih, "baslik": f"{kisa}: {y.ne[:40]}", "proje": proje, "ton": "notr"}
                for y in v.yukumlulukler if y.son_tarih]
    ilk = next(iter(durumlar.values())).vaka.donem_bitis
    y, a = ilk.year + ilk.month // 12, ilk.month % 12 + 1
    son = date(y, a, calendar.monthrange(y, a)[1])
    out.append({"tarih": son, "baslik": f"{AYLAR[a - 1]} faturaları bekleniyor", "proje": "Tüm projeler", "ton": "notr"})
    return sorted(out, key=lambda o: o["tarih"])


def ay_coz(ay: str | None) -> tuple[int, int]:
    """'2026-12' → (2026, 12). Geçersizse demo tarihinden sonraki ay (fesih son günleri orada)."""
    m = re.fullmatch(r"(20\d\d)-(0[1-9]|1[0-2])", ay or "")
    if m:
        return int(m.group(1)), int(m.group(2))
    b = config.demo_today()
    return b.year + b.month // 12, b.month % 12 + 1


def takvim(durumlar, sonuclar, ay: str | None) -> dict:
    yil, a = ay_coz(ay)
    hepsi = olaylar(durumlar, sonuclar)
    onceki, sonraki = date(yil, a, 1) - timedelta(days=1), date(yil, a, 28) + timedelta(days=5)
    gunler = [{"g": g, "disari": g.month != a, "bugun": g == config.demo_today(), "olaylar": [o for o in hepsi if o["tarih"] == g]}
              for g in calendar.Calendar(firstweekday=0).itermonthdates(yil, a)]
    return {"ad": f"{AYLAR[a - 1]} {yil}", "gunler": gunler, "olaylar": [o for o in hepsi if (o["tarih"].year, o["tarih"].month) == (yil, a)],
            "onceki": f"{onceki:%Y-%m}", "sonraki": f"{sonraki:%Y-%m}", "gun_adlari": GUNLER}


# ---------------------------------------------------------------- Yeni kontrol

TUR_IPUCLARI = [("cetvel", "fiyat_cetveli"), ("protokol", "ek_protokol"), ("sozlesme", "sozlesme"), ("sözleşme", "sozlesme"),
                ("fatura", "fatura"), ("kabul", "kabul"), ("cizelge", "kabul"), ("çizelge", "kabul"), ("sayim", "kabul"),
                ("destek", "destek"), ("sla", "destek"), ("olay", "hizmet_kayitlari"), ("teslimat", "hizmet_kayitlari"),
                ("fis", "saha_fisi"), ("fiş", "saha_fisi")]


def tur_tahmini(dosya_adi: str) -> str:
    ad = dosya_adi.casefold()
    for ipucu, tur in TUR_IPUCLARI:
        if ipucu in ad:
            return tur
    return "saha_fisi" if Path(ad).suffix in {".png", ".jpg", ".jpeg"} else "fatura"


def kontrol_ozeti(d, s) -> list[tuple[str, str]]:
    v = d.vaka
    if not s.kalemler:
        return [("Okundu", "Belgelerde fatura satırı bulunamadı.")]
    belirsiz = sum(1 for x in v.fiyat_kurallari + v.sla_kurallari + v.sure_alanlari + v.kabul_kayitlari if x.belirsiz)
    okundu = "; ".join(f"{k.kalem}: {k.faturalanan_miktar} {k.birim} faturada, {k.onayli_miktar} onaylı" for k in s.kalemler)
    if s.sla:
        okundu += f"; {s.sla.birlesik_basarili}/{s.sla.toplam} kayıt SLA hedefinde"
    okundu += f". {f'{belirsiz} belirsiz alan insan onayına ayrıldı' if belirsiz else 'Belirsiz alan yok'}."
    eslesti = ", ".join([f"fiyat {madde_kisa(x.kaynak)}" for x in v.fiyat_kurallari]
                        + [f"SLA {madde_kisa(x.kaynak)}" for x in v.sla_kurallari])
    out = [("Okundu", okundu), ("Eşleşti", eslesti + "."), ("Hesaplandı", "Miktar, fiyat, SLA ve KDV ayrı ayrı, kodla.")]
    for m in d.mesajlar:
        out.append(("Soruldu", f"{m.alici_rol}: " + {
            "taslak": "soru taslağı hazır, gönderim onayınızı bekliyor.", "gonderildi": "mesaj gitti, cevap bekleniyor.",
            "cevaplandi": "cevap geldi, hesap güncellendi."}[m.durum]))
    return out


# ---------------------------------------------------------------- Arama

def _norm(s: str) -> str:
    return s.replace("İ", "i").replace("I", "ı").lower()


def ara(sorgu: str, durumlar, sonuclar) -> list[dict]:
    """Her grup: başlık + satırlar (başlık, açıklama, etiket, adres)."""
    parcalar = _norm(sorgu).split()

    def eslesir(*alanlar) -> bool:
        metin = _norm(" ".join(a for a in alanlar if a))
        return all(p in metin for p in parcalar)

    ted, kural, bulgu, belge, kisi = [], [], [], [], []
    for kod, f in FATURALAR.items():
        d, s = durumlar[kod], sonuclar[kod]
        if eslesir(f.tedarikci, f.tedarikci_unvan, f.hizmet, f.fatura_no, f.sozlesme_no, f.sozlesme_adi):
            ted += [(f.tedarikci, f.hizmet, "Tedarikçi", f"/tedarikci/{kod}"),
                    (f.fatura_no, f"{f.tedarikci}, {donem_adi(d.vaka)} faturası", "Fatura", f"/fatura/{kod}"),
                    (f.sozlesme_no, buyuk_bas(f.sozlesme_adi), "Sözleşme", f"/sozlesme/{kod}")]
        kural += [(x.ne, f"{f.tedarikci}: {x.deger}", madde_kisa(x.kaynak), f"/sozlesme/{kod}")
                  for x in kayitlar.kurallar(d.vaka) if eslesir(x.grup, x.ne, x.deger, x.kaynak, f.tedarikci)]
        for b in para_bulgulari(s) + [x for x in s.bulgular if x.tur in ("cakisma", "kritik_tarih")]:
            baslik = bulgu_basligi(s, b)
            if eslesir(baslik, b.aciklama, f.tedarikci, " ".join(b.kaynaklar)):
                bulgu.append((baslik, f"{f.tedarikci}: {b.aciklama}", tl_yaz(b.tutar_net) if b.tutar_net else "",
                              f"/fatura/{kod}" if b.tur in PARA_TURLERI else f"/sozlesme/{kod}"))
        belge += [(b.ad, f"{f.tedarikci}, {b.yol.name}", b.tur_adi, f"/belge/{kod}/{i}")
                  for i, b in enumerate(belgeler(kod)) if eslesir(b.ad, b.yol.name, b.tur_adi, f.tedarikci)]
    for kk, k in KISILER.items():
        if eslesir(k.ad, k.unvan, k.rol):
            ilgili = next((kod for kod, f in FATURALAR.items() if kk in (f.sorumlu, f.tedarikci_kisi)), None)
            kisi.append((k.ad, k.unvan, k.rol, f"/tedarikci/{ilgili}" if ilgili else None))
    return [{"ad": ad, "satirlar": x[:40]} for ad, x in (("Tedarikçi, fatura ve sözleşmeler", ted), ("Sözleşme maddeleri", kural),
                                                         ("Bulgular", bulgu), ("Belgeler", belge), ("Kişiler", kisi)) if x]
