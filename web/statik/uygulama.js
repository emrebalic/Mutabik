// Küçük davranışlar: menüler, sekmeler, satır tıklama, bildirim, dosya seçimi. Bütün sayfalar JS olmadan da okunur.
const $$ = (s, k = document) => [...k.querySelectorAll(s)];

// Açılır menüler: aynı anda tek menü açık kalır; dışarı tıklama ve Esc kapatır.
const menuler = $$("details.menu");
menuler.forEach((m) => m.addEventListener("toggle", () => m.open && menuler.forEach((d) => d !== m && (d.open = false))));
document.addEventListener("click", (e) => menuler.forEach((m) => !m.contains(e.target) && (m.open = false)));
document.addEventListener("keydown", (e) => {
  if (e.key !== "Escape") return;
  menuler.forEach((m) => { if (m.open) { m.open = false; m.querySelector("summary").focus(); } });
});

document.querySelector(".menu-ac")?.addEventListener("click", (e) => {
  e.currentTarget.setAttribute("aria-expanded", document.querySelector(".yan-menu").classList.toggle("acik"));
});

// Sayfa çubuğu: bölümlerin listesi; kaydırdıkça içinde bulunulan bölüm işaretlenir.
const cubuk = document.getElementById("bolum-menusu"), bolumler = $$("main [data-bolum]").filter((b) => b.offsetParent);
if (cubuk && bolumler.length > 1) {
  const baglar = bolumler.map((b) => {
    const a = document.createElement("a");
    a.href = "#" + b.id; a.textContent = b.dataset.bolum;
    cubuk.append(a);
    return a;
  });
  let etkin = -1;
  const isaretle = () => {
    const sonda = innerHeight + scrollY >= document.documentElement.scrollHeight - 4 && scrollY > 0;
    const i = sonda ? bolumler.length - 1 : bolumler.findLastIndex((b) => b.getBoundingClientRect().top < 140);
    if (i === etkin) return;
    baglar[etkin]?.removeAttribute("aria-current");
    etkin = i;
    if (i < 0) return;
    baglar[i].setAttribute("aria-current", "true");
    cubuk.scrollLeft = baglar[i].offsetLeft - cubuk.offsetLeft - 40;
  };
  addEventListener("scroll", isaretle, { passive: true });
  isaretle();
}

// Sekmeler: data-sekme bir bölümü açar; data-suz ise tablodaki satırları gruba göre süzer.
$$("[role=tablist]").forEach((liste) => {
  const sekmeler = $$("[role=tab]", liste);
  const sec = (s, odak) => {
    sekmeler.forEach((x) => { x.setAttribute("aria-selected", x === s); x.tabIndex = x === s ? 0 : -1; });
    if (s.dataset.sekme) sekmeler.forEach((x) => (document.getElementById(x.dataset.sekme).hidden = x !== s));
    else $$("tr[data-grup]", document.getElementById(liste.dataset.tablo)).forEach((r) => (r.hidden = !!s.dataset.suz && r.dataset.grup !== s.dataset.suz));
    if (odak) s.focus();
  };
  sekmeler.forEach((s, i) => {
    s.addEventListener("click", () => sec(s));
    s.addEventListener("keydown", (e) => {
      const y = { ArrowRight: 1, ArrowLeft: -1 }[e.key];
      if (y) { e.preventDefault(); sec(sekmeler[(i + y + sekmeler.length) % sekmeler.length], true); }
    });
  });
  const hedef = sekmeler.find((s) => s.dataset.sekme && "#" + s.dataset.sekme === location.hash);
  if (hedef) sec(hedef);
});

// Satırın tamamı tıklanır (içindeki bağlantı klavye için durur).
$$("tr[data-git]").forEach((r) => r.addEventListener("click", (e) => {
  if (e.target.closest("a, button") || String(getSelection())) return;
  e.ctrlKey || e.metaKey ? open(r.dataset.git) : (location.href = r.dataset.git);
}));

const bildirim = document.querySelector(".bildirim");
if (bildirim) setTimeout(() => { bildirim.style.opacity = 0; setTimeout(() => bildirim.remove(), 500); }, 4500);

$$("[data-pencere]").forEach((b) => b.addEventListener("click", () => document.getElementById(b.dataset.pencere).showModal()));
$$("dialog [data-vazgec]").forEach((b) => b.addEventListener("click", () => b.closest("dialog").close()));

// Uzun süren işlemlerde düğme beklediğini söyler ve ikinci gönderimi engeller.
$$("form[method=post]").forEach((f) => f.addEventListener("submit", (e) => {
  if (f.dataset.gonderildi) return e.preventDefault();
  f.dataset.gonderildi = 1;
  const d = e.submitter;
  if (d?.dataset.bekle) d.textContent = d.dataset.bekle;
}));
addEventListener("pageshow", (e) => e.persisted && $$("form").forEach((f) => delete f.dataset.gonderildi));

// Yeni kontrol: seçilen her dosya için tür seçimi (dosya adından tahmin edilir, kullanıcı değiştirebilir).
const girdi = document.getElementById("dosyalar");
if (girdi) {
  const alan = girdi.closest(".dosya-alani"), yer = document.getElementById("turler");
  const { turler, ipuclari } = JSON.parse(document.getElementById("tur-verisi").textContent);
  const ciz = () => {
    yer.replaceChildren(...[...girdi.files].map((d) => {
      const ad = d.name.toLocaleLowerCase("tr");
      const tahmin = ipuclari.find(([i]) => ad.includes(i))?.[1] ?? (/\.(png|jpe?g)$/.test(ad) ? "saha_fisi" : "fatura");
      const l = document.createElement("label"), s = document.createElement("select");
      l.textContent = d.name; s.name = "turler";
      for (const [k, v] of Object.entries(turler)) s.add(new Option(v, k, false, k === tahmin));
      l.append(s);
      return l;
    }));
    yer.hidden = !girdi.files.length;
  };
  girdi.addEventListener("change", ciz);
  ["dragover", "dragleave", "drop"].forEach((t) => alan.addEventListener(t, (e) => {
    e.preventDefault();
    alan.classList.toggle("uzerinde", t === "dragover");
    if (t === "drop") { girdi.files = e.dataTransfer.files; ciz(); }
  }));
}
