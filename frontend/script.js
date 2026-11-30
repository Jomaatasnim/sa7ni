// Application SA7NI. Toutes les données (recettes, notes, favoris, notifications) viennent de l'API ;
// le navigateur ne garde que les préférences d'affichage (langue, mode sombre).

// Utilisateur connecté (défini par auth.js à partir de /api/v1/auth/me/)
const ME = window.APP_USER;
const t = (k, v) => I18N.t(k, v);                       // traduction des textes de l'interface
const isAdmin = !!ME.is_admin;                          // droit donné par le serveur (is_staff / rôle)
let editing = null;                                     // id de la recette en cours de modification

// Session expirée pendant l'utilisation : on revient à l'écran de connexion
let kicked = false;
API.onUnauthorized = () => { if (!kicked) { kicked = true; alert(t("err.401")); location.reload(); } };

// ===== Helpers de base =====
const $ = s => document.querySelector(s);
const empty = msg => `<p class="empty">${msg}</p>`;
const loadingBox = () => `<p class="empty loading">${esc(t("loading"))}</p>`;
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const debounce = (fn, ms) => { let h; return (...a) => { clearTimeout(h); h = setTimeout(() => fn(...a), ms); }; };
async function busy(btn, fn) {                          // désactive le bouton le temps de la requête
  if (btn.disabled) return;
  btn.disabled = true; btn.classList.add("busy");
  try { return await fn(); } finally { btn.disabled = false; btn.classList.remove("busy"); }
}

// Titre affiché : traduit pour les recettes du site (tant que le titre n'a pas été modifié)
const dispTitle = r => (r.title_i18n && r.title_i18n[I18N.lang]) || r.title;
const rt = r => r.rating_count ? `${r.rating_avg} · ${r.rating_count} ${r.rating_count > 1 ? t("reviews") : t("review")}` : t("new");

// Sécurité : tout texte venant du serveur passe par esc() ; l'image a un repli emoji si elle ne charge pas
const pic = src => src ? `<img src="${esc(src)}" alt="" data-fallback>` : "🍽️";
document.addEventListener("error", e => {               // remplace onerror="" (interdit par la CSP)
  const img = e.target;
  if (img.tagName === "IMG" && img.hasAttribute("data-fallback")) img.replaceWith("🍽️");
}, true);
const hiddenTag = r => r.is_hidden ? ` <span class="badge">${esc(t("hidden"))}</span>` : "";
const card = r => `<article class="card"><div class="thumb">${pic(r.image)}</div><h3>${esc(dispTitle(r))}${hiddenTag(r)}</h3>
  <p class="author">${esc(t("by"))} ${esc(r.author.name)}</p><p class="rating"><i>★</i> ${esc(rt(r))}</p>
  <a href="#recipe/${esc(r.id)}" class="btn">${esc(t("card.recipe"))}</a></article>`;
const mini = r => `<a href="#recipe/${esc(r.id)}" class="card m"><div class="thumb">${pic(r.image)}</div><h3>${esc(dispTitle(r))}${hiddenTag(r)}</h3>
  <p class="rating"><i>★</i> ${esc(rt(r))}</p></a>`;

// ===== Listes paginées (Home, Favoris, Profil) =====
// Chaque liste garde ses résultats pour pouvoir se redessiner (changement de langue) sans recharger.
function makeList({ el, more, path, params = () => ({}), render, emptyMsg, pageSize }) {
  let items = [], next = null, seq = 0, loaded = false, lastErr = "";
  const draw = () => {
    if (lastErr && !items.length) { $(el).innerHTML = empty(esc(lastErr)); }
    else if (!loaded) { $(el).innerHTML = loadingBox(); }
    else $(el).innerHTML = items.length ? items.map(render).join("") : empty(esc(emptyMsg()));
    if (more) $(more).hidden = !next;
  };
  async function load(page) {
    const my = ++seq;
    if (page === 1 && !loaded) draw();
    try {
      const q = { ...params(), page };
      if (pageSize) q.page_size = pageSize;
      const d = await API.get(path, { query: q });
      if (my !== seq) return;                           // une réponse plus récente a déjà été demandée
      items = page === 1 ? d.results : items.concat(d.results);
      next = d.next ? page + 1 : null; loaded = true; lastErr = "";
    } catch (e) {
      if (my !== seq) return;
      lastErr = API.message(e);
      if (page !== 1) alert(lastErr);
    }
    draw();
  }
  if (more) $(more).addEventListener("click", () => next && busy($(more), () => load(next)));
  return { reload: () => load(1), draw, get count() { return items.length; } };
}

// Home : recettes publiques (recherche + catégorie côté serveur)
let activeCat = "";                                     // catégorie choisie sur Home ("" = toutes)
const catLabel = c => t("cat." + c).replace(/\s+\S+$/, "");   // nom de la catégorie sans l'emoji
const popular = makeList({
  el: "#popular", more: "#popMore", path: "recipes/", render: card,
  params: () => ({ search: $("#q").value.trim(), category: activeCat }),
  emptyMsg: () => t("e.none"),
});
const drawPopTitle = () => { $("#popTitle").textContent = activeCat ? catLabel(activeCat) : t("popular"); };
$("#q").addEventListener("input", debounce(() => popular.reload(), 250));

// Favoris + profil
const favList = makeList({
  el: "#favs", more: "#favMore", path: "me/favorites/", render: card,
  params: () => ({ search: $("#qf").value.trim() }),
  emptyMsg: () => $("#qf").value.trim() ? t("e.nomatch") : t("e.nofav"),
});
$("#qf").addEventListener("input", debounce(() => favList.reload(), 250));
const savedMini = makeList({ el: "#saved", path: "me/favorites/", render: mini, emptyMsg: () => t("e.nosaved"), pageSize: 12 });
const mineMini = makeList({ el: "#mine", path: "me/recipes/", render: mini, emptyMsg: () => t("e.mine"), pageSize: 24 });
async function drawStats() {
  try {
    const s = await API.get("me/stats/");
    $("#recipesCount").textContent = s.recipes; $("#savedCount").textContent = s.saved; $("#reviewsCount").textContent = s.reviews;
  } catch (e) { /* les compteurs gardent leur dernière valeur */ }
}
const drawProfile = () => { mineMini.reload(); savedMini.reload(); drawStats(); loadNotifs(); };

// Filtre Home : "All" montre tout ; un 2e clic sur une catégorie revient à "All"
const homeChips = document.querySelectorAll("#home .chip");
homeChips.forEach(c => c.onclick = () => {
  const again = c.classList.contains("sel") && c.dataset.all === undefined;
  const target = again ? homeChips[0] : c;
  homeChips.forEach(x => x.classList.toggle("sel", x === target));
  activeCat = target.dataset.all !== undefined ? "" : target.dataset.cat;
  drawPopTitle(); popular.reload();
});

// Dark mode : préférence d'affichage, mémorisée dans le navigateur
try { if (localStorage.getItem("sa7ni_night") === "1") document.body.classList.add("night"); } catch (e) { }
$("#dark").onclick = () => {
  const on = document.body.classList.toggle("night");
  try { localStorage.setItem("sa7ni_night", on ? "1" : "0"); } catch (e) { }
};

// ===== Page recette =====
let cur = null;                                         // recette affichée (détail renvoyé par l'API)
let note = 0;
const drawStars = () => $("#stars").innerHTML = [1, 2, 3, 4, 5].map(n =>
  `<button type="button" data-n="${n}" aria-label="${n}/5">${n <= note ? "★" : "☆"}</button>`).join("");
drawStars();
const showRateMsg = () => { $("#rateMsg").textContent = cur && cur.my_rating ? t("rate.thanks", { n: cur.my_rating }) : t("rate.tap"); };
function setFavBtn() {
  const on = !!(cur && cur.is_favorite);
  $("#favBtn").classList.toggle("on", on);
  $("#favBtn").dataset.i = on ? "fav.in" : "fav.add";
  $("#favBtn").textContent = t(on ? "fav.in" : "fav.add");
}

let rating = false;
$("#stars").onclick = async e => {
  const n = +(e.target.dataset && e.target.dataset.n);
  if (!n || !cur || rating) return;
  rating = true;
  const id = cur.id;
  try {
    const d = cur.my_rating === n ? await API.del(`recipes/${id}/rating/`) : await API.put(`recipes/${id}/rating/`, { value: n });
    if (!cur || cur.id !== id) return;
    Object.assign(cur, d);
    note = cur.my_rating || 0; drawStars(); showRateMsg();
    $("#rRate").textContent = rt(cur);
    loadNotifs();
  } catch (ex) { $("#rateMsg").textContent = API.message(ex); }
  finally { rating = false; }
};

$("#favBtn").onclick = () => busy($("#favBtn"), async () => {
  if (!cur) return;
  const id = cur.id;
  try {
    const d = cur.is_favorite ? await API.del(`recipes/${id}/favorite/`) : await API.put(`recipes/${id}/favorite/`);
    if (cur && cur.id === id) { cur.is_favorite = d.is_favorite; setFavBtn(); }
    loadNotifs();
  } catch (ex) { $("#rateMsg").textContent = API.message(ex); }
});

// ===== Traduction du contenu des recettes (ingrédients, étapes) =====
// Passe par le proxy du serveur (/api/v1/translate/) qui découpe, met en cache et limite le débit.
// Ici on ne garde qu'un cache mémoire pour la session en cours.
const trMem = new Map(), trBad = new Set(), trPending = new Set();
let trFail = false;
const trKey = (src, dst, s) => src + ">" + dst + "|" + s;
function getTr(text, src, dst, want) {                // traduction si connue, sinon l'original (et on la demande)
  if (!text || src === dst) return text;
  const k = trKey(src, dst, text);
  if (trMem.has(k)) return trMem.get(k);
  if (!trBad.has(k) && !trPending.has(k)) want.push(text);
  return text;
}
async function requestTr(texts, src, dst, id) {
  const uniq = [...new Set(texts)];
  uniq.forEach(s => trPending.add(trKey(src, dst, s)));
  for (let i = 0; i < uniq.length; i += 80) {          // 80 lignes max par requête
    const batch = uniq.slice(i, i + 80);
    try {
      const d = await API.post("translate/", { source: src, target: dst, texts: batch });
      batch.forEach((s, j) => {
        const k = trKey(src, dst, s);
        if (d.translations[j] == null) { trBad.add(k); trFail = true; } else trMem.set(k, d.translations[j]);
      });
    } catch (e) {
      batch.forEach(s => trBad.add(trKey(src, dst, s))); trFail = true;
    } finally {
      batch.forEach(s => trPending.delete(trKey(src, dst, s)));
    }
  }
  if (cur && cur.id === id && $("#recipe").classList.contains("show")) renderBody();
}
// Temps et nombre de personnes : traduits localement
const localServ = s => String(s || "—").replace(/(\d+)\s*(personnes?|persons?|people|أشخاص|اشخاص)/i, (_, n) => t("persons", { n }));
const localTime = s => String(s || "—")
  .replace(/(\d+)\s*h\b/gi, (_, n) => n + " " + t("w.h"))
  .replace(/\bmin\b/gi, t("w.min"))
  .replace(/cuisson|cooking|طهي/gi, t("w.cook"))
  .replace(/repos|\brest\b|راحة/gi, t("w.rest"));
function renderBody() {
  const r = cur, L = I18N.lang, src = r.content_lang || "auto", want = [];
  const x = s => esc(getTr(s, src, L, want));
  $("#rTime").textContent = localTime(r.prep_time); $("#rServ").textContent = localServ(r.servings);
  $("#rIng").innerHTML = r.ingredients.map(s => `<li dir="auto">${x(s)}</li>`).join("");
  $("#rSteps").innerHTML = r.steps.map(s => {
    const k = s.indexOf("|");
    return `<li dir="auto">${k < 0 ? x(s) : `<b>${x(s.slice(0, k))}</b> ${x(s.slice(k + 1))}`}</li>`;
  }).join("");
  if (want.length) requestTr(want, src, L, r.id);
  const busyTr = want.length > 0 || trPending.size > 0;
  const m = $("#trMsg");
  m.textContent = busyTr ? t("tr.busy") : trFail ? t("tr.fail") : "";
  m.hidden = !(busyTr || trFail);
}

function drawRecipe() {
  const r = cur;
  $("#rHero").innerHTML = pic(r.image); $("#rTitle").textContent = dispTitle(r); $("#rBy").textContent = r.author.name;
  $("#rRate").textContent = rt(r);
  renderBody();
  setFavBtn();
  $("#editBtn").hidden = !r.can_edit; $("#delBtn").hidden = !r.can_edit;
  note = r.my_rating || 0; drawStars(); showRateMsg();
}
let recipeSeq = 0;
async function showRecipe(id) {
  const my = ++recipeSeq;
  if (!cur || cur.id !== id) {
    trFail = false;
    cur = null;
    $("#rHero").innerHTML = ""; $("#rTitle").textContent = t("loading"); $("#rBy").textContent = "";
    ["#rRate", "#rTime", "#rServ"].forEach(s => $(s).textContent = "");
    $("#rIng").innerHTML = ""; $("#rSteps").innerHTML = ""; $("#trMsg").hidden = true;
    $("#editBtn").hidden = $("#delBtn").hidden = true;
  }
  try {
    const r = await API.get(`recipes/${encodeURIComponent(id)}/`);
    if (my !== recipeSeq) return;
    cur = r; drawRecipe();
  } catch (e) {
    if (my !== recipeSeq) return;
    if (e.status === 404) { location.hash = "#home"; return; }   // supprimée ou masquée
    $("#rTitle").textContent = API.message(e);
  }
}

// Navigation par #hash  (ex: #recipe/3f2c…)
function route() {
  const [id, arg] = (location.hash.slice(1) || "home").split("/");
  const view = document.getElementById(id) && document.getElementById(id).classList.contains("view") ? id : "home";
  if (view !== "add" && editing !== null) resetAdd();
  document.querySelectorAll(".view").forEach(v => v.classList.toggle("show", v.id === view));
  document.querySelectorAll("[data-nav]").forEach(a => a.classList.toggle("active", a.dataset.nav === view));
  if (view === "recipe") { if (arg) showRecipe(arg); else location.hash = "#home"; }
  if (view === "home") popular.reload();
  if (view === "favorites") favList.reload();
  if (view === "profile") drawProfile();
  scrollTo(0, 0);
}
addEventListener("hashchange", route);

// ===== Page Add : photo, catégorie, publier, annuler =====
let photoBlob = null, photoUrl = "";                    // nouvelle photo choisie (Blob) + aperçu
const box = $("#add .photo");
const fileIn = $("#add input[type=file]");
const addChips = document.querySelectorAll("#add .chip");
const err = msg => { $("#addErr").textContent = msg || ""; };
const line = (ph, v = "") => `<div class="line"><svg class="ic"><use href="#i-chef"/></svg><input maxlength="2000" placeholder="${esc(ph)}" value="${esc(v)}"></div>`;
const holders = { get ing() { return t("ph.ing"); }, get step() { return t("ph.step"); } };
for (const k in holders) { $("#" + k).innerHTML = line(holders[k]).repeat(3); }
document.querySelectorAll("[data-add]").forEach(b => b.onclick = () =>
  $("#" + b.dataset.add).insertAdjacentHTML("beforeend", line(holders[b.dataset.add])));

function setAddMode(on) {                            // textes du formulaire : ajout ou modification
  $("#add .add-title").dataset.i = on ? "add.edit" : "add.heading";
  $("#add .publish").dataset.i = on ? "add.save" : "add.publish";
  I18N.apply();
}
function showPhoto(src) {
  if (photoUrl && photoUrl.startsWith("blob:")) URL.revokeObjectURL(photoUrl);
  photoUrl = src || "";
  const old = box.querySelector("img"); if (old) old.remove();
  if (src) box.insertAdjacentHTML("afterbegin", `<img src="${esc(src)}" alt="Preview">`);
}
// Réduit la photo à 1000px côté navigateur (optimisation) ; le serveur revalide et réencode de toute façon.
function readPhoto(f) {
  if (!f) return;
  err("");
  if (f.type && !/^image\/(jpeg|png|webp|gif)$/.test(f.type)) { err(t("err.imgType")); return; }
  if (f.size > 20 * 1024 * 1024) { err(t("err.imgSize")); return; }
  const url = URL.createObjectURL(f), im = new Image();
  im.onload = () => {
    const k = Math.min(1, 1000 / Math.max(im.width, im.height));
    const cv = document.createElement("canvas");
    cv.width = Math.round(im.width * k); cv.height = Math.round(im.height * k);
    const cx = cv.getContext("2d");
    cx.fillStyle = "#fff"; cx.fillRect(0, 0, cv.width, cv.height);
    cx.drawImage(im, 0, 0, cv.width, cv.height);
    URL.revokeObjectURL(url);
    cv.toBlob(b => {
      photoBlob = b || f;
      showPhoto(URL.createObjectURL(photoBlob));
    }, "image/jpeg", 0.85);
  };
  im.onerror = () => { URL.revokeObjectURL(url); err(t("err.imgFmt")); };
  im.src = url;
}
fileIn.addEventListener("click", () => { fileIn.value = ""; });   // permet de rechoisir la même image
fileIn.addEventListener("change", () => readPhoto(fileIn.files[0]));
box.addEventListener("dragover", e => e.preventDefault());
box.addEventListener("drop", e => { e.preventDefault(); readPhoto(e.dataTransfer.files[0]); });

addChips.forEach(c => c.addEventListener("click", () => {
  addChips.forEach(x => x.classList.remove("sel")); c.classList.add("sel");
}));
document.querySelector("#add .in").addEventListener("input", () => err(""));

// Remet tout le formulaire à zéro
function resetAdd() {
  document.querySelectorAll("#add .in").forEach(i => i.value = "");
  fileIn.value = "";
  addChips.forEach(x => x.classList.remove("sel"));
  photoBlob = null; showPhoto("");
  for (const k in holders) $("#" + k).innerHTML = line(holders[k]).repeat(3);
  editing = null;
  setAddMode(false);
  err("");
}
$("#cancelAdd").addEventListener("click", () => {
  const was = editing;
  resetAdd();
  if (was !== null) location.hash = "#recipe/" + was; else scrollTo(0, 0);
});

$("#add .publish").addEventListener("click", e => busy(e.currentTarget, async () => {
  const [ti, time, serv] = document.querySelectorAll("#add .in");
  const title = ti.value.trim();
  if (!title) { err(t("err.title")); ti.focus(); return; }
  const vals = id => [...document.querySelectorAll(`#${id} input`)].map(i => i.value.trim()).filter(Boolean);
  const sel = document.querySelector("#add .chip.sel");
  if (!sel) { err(t("err.cat")); return; }
  const fd = new FormData();
  fd.append("title", title);
  fd.append("category", sel.dataset.cat);
  fd.append("prep_time", time.value.trim());
  fd.append("servings", serv.value.trim());
  fd.append("ingredients", JSON.stringify(vals("ing")));
  fd.append("steps", JSON.stringify(vals("step")));
  if (photoBlob) fd.append("image", photoBlob, "photo.jpg");
  try {
    const r = editing !== null
      ? await API.send("PATCH", `recipes/${editing}/`, fd)
      : await API.send("POST", "recipes/", fd);
    resetAdd();
    cur = r;
    loadNotifs();
    location.hash = "#recipe/" + r.id;
  } catch (ex) {
    err(ex.fields && ex.fields.category ? t("err.cat") : API.message(ex));
  }
}));

// ===== Notifications (créées par le serveur, affichées dans la langue choisie) =====
let notifs = [], unread = 0;
const NKEY = { welcome: "n.welcome", published: "n.pub", updated: "n.upd", deleted: "n.del", rated: "n.rated",
  favorited: "n.fav", hidden: "n.hidden", unhidden: "n.unhidden", imported: "n.imported" };
function notifText(n) {
  const p = n.payload || {};
  const title = (p.ti && p.ti[I18N.lang]) || p.t || "";
  let key = NKEY[n.type] || "n.upd";
  if (p.by_admin && n.type === "updated") key = "n.updAdmin";
  if (p.by_admin && n.type === "deleted") key = "n.delAdmin";
  return t(key, { t: title, n: p.n, name: p.name || ME.display_name, r: p.recipes, f: p.favorites, s: p.ratings });
}
const ago = iso => {
  const m = Math.floor((Date.now() - Date.parse(iso)) / 60000);
  return m < 1 ? t("ago.now") : m < 60 ? t("ago.min", { n: m }) : m < 1440 ? t("ago.h", { n: Math.floor(m / 60) }) : t("ago.d", { n: Math.floor(m / 1440) });
};
function drawNotifs() {
  $("#nList").innerHTML = notifs.length
    ? notifs.map(n => `<li class="${n.is_read ? "" : "new"}">${esc(notifText(n))}<small>${esc(ago(n.created_at))}</small></li>`).join("")
    : empty(esc(t("notif.none")));
  $("#notifBadge").textContent = unread; $("#notifBadge").hidden = !unread;
}
async function loadNotifs() {
  try { const d = await API.get("notifications/"); notifs = d.results; unread = d.unread_count; drawNotifs(); }
  catch (e) { /* le badge garde sa valeur */ }
}

const nd = $("#notifDlg"), hd = $("#helpDlg"), pd = $("#pwDlg"), ad = $("#adminDlg");
[nd, hd, pd, ad].forEach(d => {
  d.addEventListener("click", e => { if (e.target === d || e.target.dataset.close !== undefined) d.close(); });
});
$("#notifBtn").onclick = () => { drawNotifs(); nd.showModal(); loadNotifs(); };
nd.addEventListener("close", async () => {
  if (!unread) return;
  notifs.forEach(n => n.is_read = true); unread = 0; drawNotifs();
  try { await API.post("notifications/mark-all-read/"); } catch (e) { loadNotifs(); }
});
$("#nClear").onclick = () => busy($("#nClear"), async () => {
  try { await API.del("notifications/"); notifs = []; unread = 0; drawNotifs(); }
  catch (e) { alert(API.message(e)); }
});

// Help & Support : message enregistré par le serveur puis envoyé par e-mail à l'équipe
$("#helpBtn").onclick = () => { $("#helpErr").textContent = ""; $("#helpOk").hidden = true; hd.showModal(); };
$("#helpSend").onclick = () => busy($("#helpSend"), async () => {
  const m = $("#helpMsg").value.trim();
  $("#helpOk").hidden = true;
  if (!m) { $("#helpErr").textContent = t("help.err"); return; }
  try {
    await API.post("support/", { message: m, language: I18N.lang });
    $("#helpMsg").value = ""; $("#helpErr").textContent = "";
    $("#helpOk").textContent = t("help.sent"); $("#helpOk").hidden = false;
  } catch (e) { $("#helpErr").textContent = API.message(e); }
});

// Changer le mot de passe
$("#pwBtn").onclick = () => {
  $("#pwForm").reset(); $("#pwUser").value = ME.email; $("#pwErr").textContent = ""; $("#pwOk").hidden = true; pd.showModal();
};
$("#pwForm").addEventListener("submit", e => {
  e.preventDefault();
  busy($("#pwSave"), async () => {
    $("#pwErr").textContent = ""; $("#pwOk").hidden = true;
    const cur_ = $("#pwCur").value, nw = $("#pwNew").value;
    if (nw.length < 8) { $("#pwErr").textContent = t("a.pw"); return; }
    try {
      await API.post("auth/password/change/", { current_password: cur_, new_password: nw });
      $("#pwForm").reset(); $("#pwOk").textContent = t("pw.done"); $("#pwOk").hidden = false;
    } catch (ex) { $("#pwErr").textContent = API.message(ex); }
  });
});

// ===== Profil + Admin + Log out =====
$("#pName").textContent = ME.display_name;
if (isAdmin) $("#pName").insertAdjacentHTML("beforeend", ' <span class="badge" data-i="admin"></span>');
$("#adminReset").hidden = !isAdmin;
async function drawHidden() {
  $("#hiddenList").innerHTML = loadingBox(); $("#adminErr").textContent = "";
  try {
    const d = await API.get("recipes/", { query: { hidden: "only", page_size: 100 } });
    $("#hiddenList").innerHTML = d.results.length ? d.results.map(r =>
      `<li class="row"><span><a href="#recipe/${esc(r.id)}">${esc(dispTitle(r))}</a><small>${esc(t("by"))} ${esc(r.author.name)}</small></span>
       <button class="btn restore" type="button" data-id="${esc(r.id)}" data-i="admin.restore">${esc(t("admin.restore"))}</button></li>`).join("")
      : empty(esc(t("admin.none")));
  } catch (e) { $("#hiddenList").innerHTML = ""; $("#adminErr").textContent = API.message(e); }
}
$("#adminReset").onclick = () => { ad.showModal(); drawHidden(); };
$("#hiddenList").addEventListener("click", e => {
  const b = e.target.closest("button[data-id]");
  if (b) busy(b, async () => {
    try { await API.post(`recipes/${b.dataset.id}/unhide/`); drawHidden(); popular.reload(); }
    catch (ex) { $("#adminErr").textContent = API.message(ex); }
  });
  if (e.target.closest("a")) ad.close();
});
$("#logoutBtn").onclick = async () => {
  try { await API.post("auth/logout/"); } catch (e) { /* on recharge quand même */ }
  history.replaceState(null, "", location.pathname);
  location.reload();
};

// ===== Supprimer une recette : les siennes (définitif) ; admin sur celles des autres = masquer =====
$("#delBtn").onclick = () => busy($("#delBtn"), async () => {
  if (!cur || !cur.can_edit) return;
  const own = cur.author.id === ME.id, title = dispTitle(cur), id = cur.id;
  if (!confirm(t(own ? "del.confirm" : "del.confirmAdmin", { t: title }))) return;
  try {
    if (own) await API.del(`recipes/${id}/`); else await API.post(`recipes/${id}/hide/`);
    cur = null;
    loadNotifs();
    location.hash = own ? "#profile" : "#home";
  } catch (e) { alert(API.message(e)); }
});

// ===== Modifier une recette : ses propres recettes, ou n'importe laquelle si on est admin =====
const stepText = s => {                              // "Titre|texte" -> "Titre texte" (pour le formulaire)
  const k = s.indexOf("|");
  if (k < 0) return s;
  const head = s.slice(0, k);
  return /^Step \d+:$/.test(head) ? s.slice(k + 1) : head + " " + s.slice(k + 1);
};
$("#editBtn").onclick = () => {
  if (!cur || !cur.can_edit) return;
  const r = cur;
  const [ti, time, serv] = document.querySelectorAll("#add .in");
  ti.value = r.title; time.value = r.prep_time; serv.value = r.servings;
  addChips.forEach(x => x.classList.toggle("sel", x.dataset.cat === r.category));
  photoBlob = null; showPhoto(r.image || "");
  $("#ing").innerHTML = r.ingredients.length ? r.ingredients.map(x => line(holders.ing, x)).join("") : line(holders.ing).repeat(3);
  $("#step").innerHTML = r.steps.length ? r.steps.map(s => line(holders.step, stepText(s))).join("") : line(holders.step).repeat(3);
  setAddMode(true);
  err("");
  editing = r.id;
  location.hash = "#add";
};

// ===== Import unique des données de l'ancienne version (gardées dans ce navigateur) =====
async function legacyImport() {
  if (ME.legacy_import_done) return;
  const K = k => "sa7ni_" + k + ":" + ME.email;
  const read = (k, d) => { try { return JSON.parse(localStorage.getItem(K(k))) || d; } catch (e) { return d; } };
  const mine = read("mine", []), favs = read("favs", []), rates = read("rates", {});
  if (!mine.length && !favs.length && !Object.keys(rates).length) return;
  const forget = () => { try { ["mine", "favs", "rates", "notifs", "base"].forEach(k => localStorage.removeItem(K(k))); } catch (e) { } };
  const fd = new FormData();
  if (!confirm(t("import.ask"))) {
    fd.append("data", "{}");                          // refus : on ne redemande plus
    try { await API.send("POST", "me/import/", fd); forget(); } catch (e) { }
    return;
  }
  const dataUrlBlob = u => {                          // data:image/...;base64 -> Blob (sans fetch : CSP)
    const [head, b64] = u.split(","), bin = atob(b64), arr = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) arr[i] = bin.charCodeAt(i);
    return new Blob([arr], { type: (head.match(/data:([^;]+)/) || [])[1] || "image/jpeg" });
  };
  const recipes = mine.slice(0, 50).map((m, i) => {
    const r = m.r || [], d = m.d || [];
    let image = null;
    if (/^data:image\//.test(r[4] || "")) {
      try { fd.append("image_" + i, dataUrlBlob(r[4]), "photo.jpg"); image = "image_" + i; } catch (e) { }
    }
    return { title: String(r[0] || "").slice(0, 200), category: r[5] || "", prep_time: String(d[0] || ""),
      servings: String(d[1] || ""), ingredients: (d[2] || []).map(String), steps: (d[3] || []).map(String), image };
  });
  const base = +localStorage.getItem(K("base")) || 18;
  fd.append("data", JSON.stringify({ base, recipes, favorites: favs.filter(Number.isInteger), ratings: rates }));
  try {
    await API.send("POST", "me/import/", fd);
    forget();
    ME.legacy_import_done = true;
    loadNotifs(); route();
  } catch (e) {
    if (e.code === "already_imported") forget(); else alert(t("import.fail"));
  }
}

// ===== Changement de langue : on redessine tout (sans recharger les listes) =====
I18N.onChange(() => {
  document.querySelectorAll("#ing input").forEach(i => i.placeholder = t("ph.ing"));
  document.querySelectorAll("#step input").forEach(i => i.placeholder = t("ph.step"));
  err("");
  drawPopTitle(); popular.draw(); favList.draw(); mineMini.draw(); savedMini.draw(); drawNotifs();
  if ($("#recipe").classList.contains("show") && cur) { trFail = false; drawRecipe(); }
});

I18N.apply();
drawPopTitle();
route();
loadNotifs();
legacyImport();
