/* Démo Enterprise BI Discovery : analyse d'impact sur la collecte de donnees.js, sans serveur. */
(function () {
  const D = window.DEMO, S = window.Socle, $ = (s) => document.querySelector(s);
  const el = (tag, texte, attrs = {}) => { const n = document.createElement(tag); if (texte != null) n.textContent = texte; Object.entries(attrs).forEach(([k, v]) => n.setAttribute(k, v)); return n; };
  // Les noms longs se coupent après un tiret bas, jamais au milieu d'un mot.
  const nomme = (n, nom) => { nom.split(/(?<=_)/).forEach((m, i) => n.append(...(i ? [el("wbr"), m] : [m]))); return n; };
  const O = Object.fromEntries(D.objets.map((o) => [o.nom, o]));
  const voisins = (nom, de, vers) => D.liens.filter((l) => l[de] === nom).map((l) => l[vers]);
  const suite = (nom, de, vers) => { const vus = new Set(), file = [nom]; while (file.length) voisins(file.pop(), de, vers).forEach((v) => { if (!vus.has(v)) { vus.add(v); file.push(v); } }); return vus; };
  const aval = (nom) => suite(nom, 0, 1), amont = (nom) => suite(nom, 1, 0);
  const niveau = (nom) => Math.max(0, ...voisins(nom, 1, 0).map((p) => niveau(p) + 1));
  const isole = (nom) => !D.liens.some((l) => l.includes(nom));
  const ISOLES = D.objets.filter((o) => isole(o.nom)).sort((a, b) => b.lectures - a.lectures || a.nom.localeCompare(b.nom));

  let choisi = "dim_lot";
  const loc = () => (S.lang === "en" ? "en-GB" : "fr-FR");
  const date = (iso) => new Date(`${iso}T12:00:00Z`).toLocaleDateString(loc(), { day: "numeric", month: "long", year: "numeric", timeZone: "UTC" });
  const liste = (noms) => new Intl.ListFormat(loc(), { type: "conjunction" }).format([...noms].sort());
  const jours = (iso) => Math.round((new Date(D.fin) - new Date(iso)) / 864e5);

  function construire() {
    const case_ = (nom) => {
      const lab = el("label", null, { "data-nom": nom }), inp = el("input", null, { type: "radio", name: "objet", value: nom });
      inp.checked = nom === choisi; inp.addEventListener("change", () => { choisi = nom; afficher(true); });
      lab.append(inp, nomme(el("span"), nom)); return lab;
    };
    const colonnes = [[], [], [], []];
    D.objets.filter((o) => !isole(o.nom)).forEach((o) => colonnes[niveau(o.nom)].push(o.nom));
    $("#graphe").append(...colonnes.map((noms) => { const c = el("div", null, { class: "colonne" }); c.append(...noms.map(case_)); return c; }));
    $("#isoles").append(...ISOLES.map((o) => case_(o.nom)));
  }

  function tracer(anime) {
    const svg = $("#traits"), cadre = $("#graphe").getBoundingClientRect(); svg.replaceChildren();
    if (getComputedStyle(svg).display === "none") return;
    const bas = new Set([choisi, ...aval(choisi)]), haut = new Set([choisi, ...amont(choisi)]);
    const boite = (nom) => $(`#graphe [data-nom="${nom}"]`).getBoundingClientRect();
    const traits = D.liens.map(([a, b]) => {
      const p = boite(a), q = boite(b), x1 = p.right - cadre.left, y1 = p.top + p.height / 2 - cadre.top, x2 = q.left - cadre.left, y2 = q.top + q.height / 2 - cadre.top;
      const n = document.createElementNS("http://www.w3.org/2000/svg", "path");
      // Courbe concentrée juste avant la cible, pour ne pas traverser les colonnes intermédiaires en biais.
      n.setAttribute("d", `M${x1},${y1} C${x1 + 45},${y1} ${x2 - 45},${y2} ${x2},${y2}`);
      const role = bas.has(a) && bas.has(b) ? "casse" : haut.has(a) && haut.has(b) ? "amont" : "";
      if (role) n.setAttribute("class", role);
      return [role, n];
    }).sort((x, y) => (x[0] ? 1 : 0) - (y[0] ? 1 : 0));
    svg.append(...traits.map((t) => t[1]));
    if (anime && S.motion) traits.filter((t) => t[0]).forEach((t) => S.motion.animate(t[1], { opacity: [0, 1] }, { duration: 0.25 }));
  }

  function afficher(anime) {
    const o = O[choisi], directs = voisins(choisi, 0, 1), tous = aval(choisi), autres = [...tous].filter((n) => !directs.includes(n)), sources = amont(choisi);
    document.querySelectorAll("#carte label").forEach((lab) => { const n = lab.dataset.nom; lab.className = tous.has(n) ? "casse" : sources.has(n) ? "amont" : ""; });
    let titre, texte, fin = "";
    if (tous.size) {
      titre = tous.size > 1 ? S.t(`Supprimer ${o.nom} arrête ${tous.size} vues`, `Deleting ${o.nom} stops ${tous.size} views`) : S.t(`Supprimer ${o.nom} arrête une vue`, `Deleting ${o.nom} stops one view`);
      texte = S.t(`Touchée${directs.length > 1 ? "s" : ""} directement : ${liste(directs)}.`, `Directly affected: ${liste(directs)}.`);
      if (autres.length > 1) fin = S.t(`Par ricochet : ${liste(autres)}. Ces vues ne lisent pas ${o.nom} elles-mêmes : il faut suivre toute la chaîne pour les trouver.`, `Indirectly: ${liste(autres)}. These views do not read ${o.nom} themselves: you have to follow the whole chain to find them.`);
      else if (autres.length) fin = S.t(`Par ricochet : ${autres[0]}. Cette vue ne lit pas ${o.nom} elle-même : il faut suivre toute la chaîne pour la trouver.`, `Indirectly: ${autres[0]}. This view does not read ${o.nom} itself: you have to follow the whole chain to find it.`);
    } else if (o.systeme) {
      titre = S.t(`${o.nom} lit une table interne de BigQuery`, `${o.nom} reads an internal BigQuery table`);
      texte = S.t("Aucune vue n'en dépend. Sa source n'existe que dans BigQuery, et l'inventaire ne la contient pas.", "No view depends on it. Its source only exists in BigQuery and is not in the inventory.");
      fin = S.t("En cas de changement de plateforme, cette vue devra être réécrite.", "If you change platform, this view will have to be rewritten.");
    } else if (o.vue) {
      titre = S.t(`Aucune vue ne dépend de ${o.nom}, mais c'est un point d'arrivée`, `No view depends on ${o.nom}, but it is an end point`);
      texte = S.t(`Elle rassemble ${sources.size} objets. C'est le genre de vue qu'un rapport peut lire directement.`, `It brings together ${sources.size} objects. This is the kind of view a report may read directly.`);
      fin = S.t("Ses lectures directes ne sont pas visibles dans ce relevé. Il faut demander qui l'utilise.", "Its direct reads are not visible in this record. You have to ask who uses it.");
    } else if (o.lectures) {
      const recent = jours(o.derniere) <= 7;
      titre = recent ? S.t(`Aucune vue ne dépend de ${o.nom}, mais elle est lue`, `No view depends on ${o.nom}, yet it is read`) : S.t(`${o.nom} n'est plus lue depuis ${jours(o.derniere)} jours`, `${o.nom} has not been read for ${jours(o.derniere)} days`);
      texte = S.t(`L'historique montre ${o.lectures} lectures en 90 jours, la dernière le ${date(o.derniere)}.`, `The history shows ${o.lectures} reads in 90 days, the last on ${date(o.derniere)}.`);
      fin = recent ? S.t("Le graphe seul l'aurait fait passer pour inutile. Il faut trouver qui la lit avant de décider.", "The graph alone would have made it look useless. You have to find out who reads it before deciding.") : S.t("C'est une candidate à la suppression, à faire confirmer par le métier.", "It is a candidate for deletion, to be confirmed by the business.");
    } else {
      titre = S.t(`${o.nom} n'a aucune trace d'usage`, `${o.nom} shows no trace of use`);
      texte = S.t("Aucune vue n'en dépend, et aucune lecture n'apparaît sur 90 jours.", "No view depends on it, and no read appears over 90 days.");
      fin = S.t("Ce n'est pas une preuve qu'elle est inutile. C'est une question à poser au métier avant de la laisser de côté.", "This does not prove it is useless. It is a question to ask the business before leaving it behind.");
    }
    $("#titre").textContent = titre; $("#texte").textContent = texte; $("#suite").textContent = fin;
    const faits = [
      [S.t("Type", "Type"), o.vue ? S.t("Vue", "View") : S.t("Table", "Table")], [S.t("Jeu de données", "Dataset"), o.jeu], [S.t("Colonnes", "Columns"), S.nombre(o.colonnes)],
      [S.t("Vues arrêtées", "Views stopped"), S.nombre(tous.size)], [S.t("Objets utilisés", "Objects used"), S.nombre(sources.size)],
      [S.t("Lectures en 90 jours", "Reads in 90 days"), o.vue ? S.t("Non mesuré", "Not measured") : S.nombre(o.lectures)],
    ];
    $("#faits").replaceChildren(...faits.flatMap(([a, b]) => [el("dt", a), el("dd", b)]));
    tracer(anime);
  }

  function textes() {
    const lus = ISOLES.filter((o) => o.lectures);
    $("#titreAbsents").textContent = S.t(`${ISOLES.length} objets sont absents du graphe, et ${lus.length} ont pourtant été lus`, `${ISOLES.length} objects are off the graph, yet ${lus.length} of them were read`);
    $("#tableau tbody").replaceChildren(...ISOLES.map((o) => {
      const tr = el("tr", null, { class: o.lectures ? "lue" : "" });
      const action = o.systeme ? S.t("Réécrire si la plateforme change", "Rewrite if the platform changes") : !o.lectures ? S.t("Demander au métier", "Ask the business") : jours(o.derniere) <= 7 ? S.t("Garder et trouver qui la lit", "Keep, and find who reads it") : S.t("Confirmer qu'elle ne sert plus", "Confirm it is no longer used");
      tr.append(nomme(el("th", null, { scope: "row" }), o.nom), o.vue ? el("td", S.t("Non mesuré", "Not measured"), { class: "n mot" }) : el("td", S.nombre(o.lectures), { class: "n" }),
        o.derniere ? el("td", date(o.derniere), { class: "n" }) : el("td", o.vue ? S.t("Non mesuré", "Not measured") : S.t("Aucune", "None"), { class: "n mot" }), el("td", action));
      const titres = [...document.querySelectorAll("#tableau thead th")].map((h) => h.querySelector(`[lang="${S.lang}"]`).textContent);
      [...tr.children].forEach((c, i) => { c.dataset.titre = titres[i]; }); return tr;
    }));
    $("#titreCollecte").textContent = S.t(`${S.nombre(D.inventaire)} objets inventoriés, ${S.nombre(D.traitements)} traitements relus`, `${S.nombre(D.inventaire)} objects inventoried, ${S.nombre(D.traitements)} jobs reviewed`);
    const T = D.types, mesures = [
      [["Jeux de données", "Datasets"], T.dataset], [["Tables", "Tables"], T.table], [["Vues", "Views"], T.view], [["Colonnes", "Columns"], T.column],
      [["Liens entre objets, tirés du code des vues", "Links between objects, taken from the view code"], D.liens.length], [["Traitements sur 90 jours", "Jobs over 90 days"], D.traitements], [["Traitements en échec", "Failed jobs"], D.echecs],
    ].map(([n, v]) => [S.t(n[0], n[1]), S.nombre(v)]);
    mesures.push([S.t("Temps pour collecter l'historique", "Time to collect the history"), `${S.nombre(D.secondes, 1)} s`]);
    $("#mesures tbody").replaceChildren(...mesures.map(([n, v]) => { const tr = el("tr"); tr.append(el("th", n, { scope: "row" }), el("td", v, { class: "n" })); return tr; }));
    $("#limiteSource").textContent = S.t(`${D.sansSource} traitements sur ${D.traitements} n'indiquent pas de table lue. L'historique couvre la période du ${date(D.debut)} au ${date(D.fin)}.`, `${D.sansSource} of ${D.traitements} jobs do not state which table was read. The history covers ${date(D.debut)} to ${date(D.fin)}.`);
  }

  construire();
  const tout = (anime) => { textes(); afficher(anime); };
  S.onLang(() => tout(false));
  addEventListener("resize", () => tracer(false));
  document.fonts?.ready.then(() => tracer(false));
  tout(true);
})();
