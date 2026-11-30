// Login / Sign up / mot de passe oublié. Les comptes vivent sur le serveur (session HttpOnly + CSRF) ;
// le navigateur ne garde plus aucun mot de passe ni session.
(async () => {
  const $a = s => document.querySelector(s);
  const t = (k, v) => I18N.t(k, v);

  // Anciennes données de l'époque « tout dans le navigateur » : les comptes (avec leurs hash) et la
  // session ne servent plus et ne doivent pas rester lisibles. Les recettes/favoris/notes par e-mail
  // restent le temps d'être importés (voir script.js).
  try { ["sa7ni_users", "sa7ni_session", "sa7ni_admin", "sa7ni_tr"].forEach(k => localStorage.removeItem(k)); } catch (e) { }

  const done = () => document.body.classList.remove("booting");
  let me = null, bootErr = "";
  try { me = await API.get("auth/me/", { auth401: false }); }
  catch (e) { if (e.status !== 401) bootErr = API.message(e); }

  if (me) {
    window.APP_USER = me;
    document.body.classList.remove("guest");
    const s = document.createElement("script");
    s.src = "script.js?v=18";
    s.onload = done;
    document.body.appendChild(s);
    return;
  }
  done();

  // ----- Formulaire : login | signup | forgot (demande de lien) | reset (nouveau mot de passe) -----
  let mode = "login", resetArgs = null;
  const err = m => { $a("#aErr").textContent = m || ""; };
  const info = m => { $a("#aInfo").textContent = m || ""; $a("#aInfo").hidden = !m; };
  const btn = $a("#aGo");
  const BTN = { login: "auth.login", signup: "auth.create", forgot: "auth.sendReset", reset: "auth.setPw" };

  function setMode(m) {
    mode = m;
    document.querySelectorAll(".tab").forEach(x => x.classList.toggle("sel", x.dataset.mode === m));
    $a(".tabs").hidden = m === "forgot" || m === "reset";
    $a("#nameRow").hidden = m !== "signup";
    $a("#emailRow").hidden = m === "reset";
    $a("#pwRow").hidden = m === "forgot";
    $a("#pwLabel").dataset.i = m === "reset" ? "auth.newPw" : "auth.pw";
    $a("#aForgot").hidden = m !== "login";
    $a("#aBack").hidden = !(m === "forgot" || m === "reset");
    btn.dataset.i = BTN[m];
    $a("#aPw").autocomplete = m === "login" ? "current-password" : "new-password";
    I18N.apply();
    err("");
  }
  I18N.onChange(() => err(""));
  document.querySelectorAll(".tab").forEach(tb => tb.onclick = () => { info(""); setMode(tb.dataset.mode); });
  $a("#aForgot").onclick = () => { info(""); setMode("forgot"); $a("#aEmail").focus(); };
  $a("#aBack").onclick = () => { info(""); history.replaceState(null, "", location.pathname); setMode("login"); };
  document.querySelectorAll("#authForm input").forEach(i => i.addEventListener("input", () => err("")));

  const m = location.hash.match(/^#reset\/([^/]+)\/([^/]+)$/);
  if (m) { resetArgs = { uid: m[1], token: m[2] }; setMode("reset"); }
  if (bootErr) err(bootErr);

  $a("#authForm").addEventListener("submit", async e => {
    e.preventDefault();
    if (btn.disabled) return;                                    // pas de double envoi
    const name = $a("#aName").value.replace(/[<>&"]/g, "").trim().slice(0, 30);
    const email = $a("#aEmail").value.trim().toLowerCase();
    const pw = $a("#aPw").value;
    if (mode !== "reset" && !/^\S+@\S+\.\S+$/.test(email)) return err(t("a.email"));
    if (mode !== "forgot" && mode !== "login" && pw.length < 8) return err(t("a.pw"));
    if (mode === "login" && !pw) return err(t("a.pw"));
    if (mode === "signup" && !name) return err(t("a.name"));
    btn.disabled = true; btn.classList.add("busy");
    try {
      if (mode === "signup") await API.post("auth/register/", { display_name: name, email, password: pw });
      else if (mode === "login") await API.post("auth/login/", { email, password: pw });
      else if (mode === "forgot") { await API.post("auth/password/reset/", { email }); info(t("auth.resetSent")); return; }
      else {
        await API.post("auth/password/reset/confirm/", { ...resetArgs, new_password: pw });
        history.replaceState(null, "", location.pathname);
        $a("#aPw").value = "";
        setMode("login"); info(t("auth.pwSet"));
        return;
      }
      history.replaceState(null, "", location.pathname + "#home");
      location.reload();
    } catch (ex) {
      err(API.message(ex));
    } finally {
      btn.disabled = false; btn.classList.remove("busy");
    }
  });
})();
