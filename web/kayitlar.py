"""Belgelerden çıkarılan kayıtların okunur hâli (sözleşme kuralları tablosu, belge görüntüleyici, arama)."""

from __future__ import annotations

from dataclasses import dataclass

from mutabik.engine.conflicts import ALAN_ADLARI, deger_yaz
from mutabik.engine.money import tarih_yaz, tl_yaz, yuzde_yaz

YONTEM = {"birlesik": "birleşik", "hedef_bazli": "hedef bazlı", "belirsiz": "yöntem belirsiz"}


@dataclass
class Satir:
    grup: str  # Fiyat | SLA | Süre | Yükümlülük | Fatura | Kabul | Kayıt
    ne: str
    deger: str
    kayit: object
    kural: bool  # sözleşmeden gelen kural mı (kanıt değil)

    @property
    def kaynak(self) -> str:
        return self.kayit.kaynak

    @property
    def belirsiz(self) -> bool:
        return bool(getattr(self.kayit, "belirsiz", False))

    @property
    def durum(self) -> str:
        if getattr(self.kayit, "insan_onayi", False):
            return f"Onaylandı ({self.kayit.onaylayan})"
        return "Belirsiz, insan onayı bekliyor" if self.belirsiz else "Net"


def kurallar(v) -> list[Satir]:
    out = []
    for k in v.fiyat_kurallari:
        gec = f", {tarih_yaz(k.gecerlilik_baslangic)}'dan itibaren" if k.gecerlilik_baslangic else ""
        out.append(Satir("Fiyat", f"Birim fiyat: {k.kalem}{gec}", f"{tl_yaz(k.birim_fiyat)}/{k.birim}", k, True))
    for k in v.sla_kurallari:
        out.append(Satir("SLA", "Hedef süreler", f"İlk yanıt ≤ {k.ilk_yanit_dk} dk · çözüm ≤ {k.cozum_dk} dk", k, True))
        out.append(Satir("SLA", f"Hedefi tutan kayıt oranı ({YONTEM[k.hesaplama_yontemi]})",
                         f"En az {yuzde_yaz(k.hedef_oran)}", k, True))
        for c in k.ceza_kademeleri:
            out.append(Satir("SLA", f"Oran {yuzde_yaz(c.esik_oran)} altındaysa",
                             f"Aylık bedelden {yuzde_yaz(c.indirim_orani)} indirim", k, True))
    for a in v.sure_alanlari:
        out.append(Satir("Süre", ALAN_ADLARI[a.alan], deger_yaz(a.alan, a.deger), a, True))
    for y in v.yukumlulukler:
        son = f" (son tarih {tarih_yaz(y.son_tarih)})" if y.son_tarih else ""
        out.append(Satir("Yükümlülük", y.kim, y.ne + son, y, True))
    return out


def kanitlar(v) -> list[Satir]:
    out = []
    for f in v.fatura_satirlari:
        out.append(Satir("Fatura", f"Fatura satırı: {f.kalem}", f"{f.miktar} {f.birim} × {tl_yaz(f.birim_fiyat)}", f, False))
    for k in v.kabul_kayitlari:
        out.append(Satir("Kabul", f"Hizmet kabulü: {k.kalem}",
                         f"{k.miktar} ({tarih_yaz(k.baslangic)}–{tarih_yaz(k.bitis)})", k, False))
    for t in v.destek_talepleri:
        out.append(Satir("Kayıt", f"Kayıt {t.id}",
                         f"açılış {t.acilis:%d.%m %H:%M} · ilk yanıt {t.ilk_yanit:%H:%M} · kapanış {t.cozum:%H:%M}"
                         if t.ilk_yanit and t.cozum else f"açılış {t.acilis:%d.%m %H:%M}", t, False))
    return out


def hepsi(v) -> list[Satir]:
    return kurallar(v) + kanitlar(v)


def belgeden(v, dosya: str) -> list[Satir]:
    """Bir belgeden (dosyadan) çıkarılan kayıtlar."""
    return [s for s in hepsi(v) if getattr(s.kayit, "belge", None) == dosya]
