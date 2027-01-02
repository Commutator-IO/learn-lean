r"""Produit un document LaTeX lisible à partir d'un fichier Lean de cours.

Rien n'est rédigé ici : tout le texte vient du fichier `.lean` lui-même.

  - le commentaire de tête `/- … -/`      → introduction du document ;
  - les sections `/-! ## Titre -/`        → sections LaTeX ;
  - les docstrings `/-- … -/`             → énoncé et démonstration en français ;
  - la déclaration Lean qui suit          → lien GitHub vers ses lignes ;
  - les commentaires libres `/- … -/`     → remarques entre deux énoncés.

Le document se termine par la citation de Lean recommandée par ses auteurs
(<https://lean-lang.org/learn/#how-to-cite-lean>).

Le code Lean n'est pas recopié dans le document : chaque énoncé renvoie au fichier
source, sur la branche et aux lignes exactes de sa déclaration.

    python3 tools/generate-tex.py                 # courses/ et exams/
    python3 tools/generate-tex.py chemin/vers/Fichier.lean

Le `.tex` est écrit à côté du `.lean`, et **n'est jamais réécrit s'il existe déjà** :
les démonstrations en français qu'on y ajoute (voir la skill `transcribe-lean-proof`)
sont donc conservées. Pour repartir d'un squelette neuf, supprimer le `.tex`.

Modifier une preuve décale les lignes du fichier Lean, et les renvois `\source` du
document deviennent faux. Pour les remettre à jour sans toucher aux transcriptions :

    python3 tools/generate-tex.py --liens

Les renvois sont réécrits dans l'ordre des déclarations. Si leur nombre a changé —
énoncé ajouté ou supprimé — le document concerné est laissé tel quel et signalé :
il faut alors y insérer ou en retirer le bloc à la main.

Il se compile avec `tectonic` ou `pdflatex`.
"""

import re, sys, os, subprocess, unicodedata

# --- conversion des symboles ------------------------------------------------

MATH = {
    "∣": r"\mid", "∤": r"\nmid", "∀": r"\forall", "∃": r"\exists", "≤": r"\le",
    "≥": r"\ge", "≠": r"\ne", "→": r"\to", "↔": r"\leftrightarrow", "⟺": r"\iff",
    "⟹": r"\implies", "∨": r"\lor", "∧": r"\land", "¬": r"\lnot", "∈": r"\in",
    "∉": r"\notin", "×": r"\times", "·": r"\cdot", "∘": r"\circ", "≡": r"\equiv",
    "ℕ": r"\mathbb{N}", "ℤ": r"\mathbb{Z}", "ℚ": r"\mathbb{Q}", "ℝ": r"\mathbb{R}",
    "√": r"\sqrt{}", "π": r"\pi", "ε": r"\varepsilon", "λ": r"\lambda",
    "α": r"\alpha", "β": r"\beta", "γ": r"\gamma", "δ": r"\delta", "σ": r"\sigma",
    "μ": r"\mu", "ℓ": r"\ell", "∑": r"\sum", "∏": r"\prod", "∫": r"\int",
    "⊆": r"\subseteq", "∅": r"\emptyset", "⁻¹": r"^{-1}",
}
# Rendus en mode mathématique dans le code comme dans la prose.
MATH.update({"⟨": r"\langle", "⟩": r"\rangle", "▸": r"\triangleright",
             "≫": r"\gg", "…": r"\dots", "≈": r"\approx", "↦": r"\mapsto",
             "∩": r"\cap", "∪": r"\cup", "∞": r"\infty",
             "°": r"^\circ"})
# Typographie française : guillemets et tiret cadratin, écrits en commandes pour
# rester lisibles quel que soit le moteur TeX.
TEXTE = {"«": r"\og{}", "»": r"\fg{}", "—": r"\textemdash{}", "–": r"\textendash{}",
         "′": "'", "″": "''"}

SPECIAUX = {"\\": r"\textbackslash{}", "{": r"\{", "}": r"\}", "$": r"\$",
            "&": r"\&", "#": r"\#", "%": r"\%", "_": r"\_", "^": r"\textasciicircum{}",
            "~": r"\textasciitilde{}"}

# Les exposants qui traînent sous un radical : `√(a²)` doit donner
# \(\sqrt{a^{2}}\), et non un carré Unicode que la police mathématique n'a pas.
EXPOSANTS = {"²": "^{2}", "³": "^{3}", "⁴": "^{4}", "ⁿ": "^{n}", "ᵐ": "^{m}"}

def racines(latex):
    r"""Referme les radicaux sur leur opérande.

    La conversion se fait caractère par caractère : `√` devient `\sqrt{}`, et
    l'opérande reste dehors — un radical vide suivi d'un `2`. On recolle donc
    après coup ce que `√` gouverne : le groupe parenthésé qui suit, ou le mot
    qui suit.
    """
    vide = r"\(\sqrt{}\)"

    def contenu(x):
        for c, r in EXPOSANTS.items():
            x = x.replace(c, r)
        return x

    sortie, i = [], 0
    while True:
        j = latex.find(vide, i)
        if j == -1:
            sortie.append(latex[i:])
            return "".join(sortie)
        sortie.append(latex[i:j])
        reste = latex[j + len(vide):]
        m = re.match(r"\(([^()]*)\)", reste)          # √(a + b)
        if m is None:
            m = re.match(r"[A-Za-z0-9²³⁴ⁿᵐ]+", reste)   # √2, √ab, √x²
            arg, suite = (m.group(0), reste[m.end():]) if m else ("", reste)
        else:
            arg, suite = m.group(1), reste[m.end():]
        sortie.append(r"\(\sqrt{" + contenu(arg) + r"}\)" if arg else vide)
        latex, i = suite, 0

# Indices et exposants Unicode : aucune police du document ne les porte, et un
# caractère manquant s'imprime en case vide sans que rien ne le signale. On les
# rend donc en mode mathématique, par groupes — `Vₙ₊₁` doit donner un seul indice
# `n+1`, non trois indices collés.
INDICES = {"₀": "0", "₁": "1", "₂": "2", "₃": "3", "₄": "4", "₅": "5", "₆": "6",
           "₇": "7", "₈": "8", "₉": "9", "ₙ": "n", "ₘ": "m", "ₖ": "k", "ᵢ": "i",
           "₊": "+", "₋": "-"}
SCRIPTS = {"⁰": "0", "¹": "1", "²": "2", "³": "3", "⁴": "4", "⁵": "5", "⁶": "6",
           "⁷": "7", "⁸": "8", "⁹": "9", "ⁿ": "n", "ᵐ": "m", "⁻": "-", "⁺": "+"}

def scripts(latex):
    r"""Groupe les suites d'indices et d'exposants Unicode en un seul groupe TeX.

    S'applique **après** `racines`, qui a déjà consommé les exposants qu'un
    radical gouverne : ce qui reste ici est hors radical, et se rend sans risque.
    """
    for table, marque in ((INDICES, "_"), (SCRIPTS, "^")):
        motif = re.compile("[" + "".join(table) + "]+")
        latex = motif.sub(
            lambda m: r"\(" + marque + "{" + "".join(table[c] for c in m.group(0)) + r"}\)",
            latex)
    # Le macron combinant suit sa lettre : `R̄` se rend par une barre au-dessus.
    return re.sub("([A-Za-z])̄", r"\\(\\overline{\1}\\)", latex)

def code_latex(texte):
    """Échappe un extrait de code pour l'environnement `alltt`, en rendant les
    symboles mathématiques Unicode par leur commande LaTeX."""
    sortie = []
    for c in texte:
        if c in SPECIAUX:
            sortie.append(SPECIAUX[c])
        elif c in MATH:
            sortie.append(f"\\({MATH[c]}\\)")
        elif c in TEXTE:
            sortie.append(TEXTE[c])
        else:
            sortie.append(c)
    return scripts(racines("".join(sortie)))

def prose_latex(texte):
    """Rend un commentaire français : `code` en machine à écrire, symboles en math.

    Le gras markdown des commentaires Lean (`**ainsi**`) devient du gras LaTeX :
    imprimé tel quel, il se lisait comme une coquille.
    """
    morceaux = re.split(r"`([^`]*)`", texte)
    sortie = []
    for i, m in enumerate(morceaux):
        if i % 2:
            sortie.append(r"\texttt{" + code_latex(m) + "}")
        else:
            for c, r in SPECIAUX.items():
                if c != "\\":
                    m = m.replace(c, r)
            for c, r in MATH.items():
                m = m.replace(c, f"\\({r}\\)")
            for c, r in TEXTE.items():
                m = m.replace(c, r)
            sortie.append(m)
    # Le gras est rendu en dernier : appliqué plus tôt, ses accolades seraient
    # échappées avec le reste du texte.
    return re.sub(r"\*\*([^*]+)\*\*", r"\\textbf{\1}",
                  scripts(racines("".join(sortie))))

# --- lien vers la source ----------------------------------------------------

def camel(titre):
    """Nom de fichier en CamelCase à partir d'un titre."""
    t = unicodedata.normalize("NFKD", titre).encode("ascii", "ignore").decode()
    t = re.sub(r"^\d+[-_. ]*", "", t)
    return "".join(m.capitalize() for m in re.split(r"[^A-Za-z0-9]+", t) if m)

def racine_depot(chemin):
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

def base_github(racine):
    """URL GitHub du dépôt, sur la branche courante, déduite du remote `origin`."""
    def git(*args):
        return subprocess.run(("git", "-C", racine) + args, capture_output=True,
                              text=True).stdout.strip()
    remote = git("remote", "get-url", "origin")
    branche = git("rev-parse", "--abbrev-ref", "HEAD") or "main"
    if branche == "HEAD":  # dépôt détaché : c'est le cas des vérifications d'une pull request
        branche = "main"
    m = re.match(r"(?:git@github\.com:|https://github\.com/)(.+?)(?:\.git)?$", remote)
    if not m:
        return None
    return f"https://github.com/{m.group(1)}/blob/{branche}"

# --- lecture du fichier Lean ------------------------------------------------

# les modificateurs (noncomputable, private…) précèdent le mot-clé
DECLARATION = re.compile(
    r"^(?:noncomputable |private |protected |partial |unsafe )*"
    r"(theorem|lemma|def|abbrev|instance|structure|inductive|example)\s+([^\s({\[:]*)")

def lire(chemin):
    """Découpe le fichier en blocs : intro, sections, remarques, déclarations."""
    lignes = open(chemin, encoding="utf-8").read().split("\n")
    blocs, i, intro = [], 0, None

    def bloc_commentaire(i, ouvrant, fermant):
        """Renvoie (contenu, index suivant) pour un commentaire multi-lignes."""
        contenu, ligne = [], lignes[i][len(ouvrant):]
        while True:
            if fermant in ligne:
                contenu.append(ligne[:ligne.index(fermant)])
                return "\n".join(contenu).strip(), i + 1
            contenu.append(ligne)
            i += 1
            ligne = lignes[i]

    while i < len(lignes):
        ligne = lignes[i]
        if ligne.startswith("/-!"):
            texte, i = bloc_commentaire(i, "/-!", "-/")
            titre = texte.lstrip("#").strip()
            blocs.append(("section", titre))
        elif ligne.startswith("/--"):
            doc, i = bloc_commentaire(i, "/--", "-/")
            corps = []
            while i < len(lignes) and lignes[i].strip() != "":
                corps.append(lignes[i])
                i += 1
            m = DECLARATION.match(corps[0]) if corps else None
            debut, fin = i - len(corps) + 1, i          # lignes 1-indexées
            blocs.append(("declaration", (m.group(1) if m else "", m.group(2) if m else "",
                                          doc, debut, fin)))
        elif ligne.startswith("/-"):
            texte, i = bloc_commentaire(i, "/-", "-/")
            if intro is None and not blocs:
                intro = texte
            else:
                blocs.append(("remarque", texte))
        else:
            i += 1
    return intro, blocs

# --- écriture du document ---------------------------------------------------

ENTETE = r"""%% Fichier engendré par tools/generate-tex.py à partir de %(source)s.
%% Ne pas éditer à la main : tout le texte provient des commentaires du fichier Lean.
\documentclass[11pt,a4paper]{article}

%% Compile aussi bien avec pdflatex qu'avec xelatex ou tectonic.
\usepackage{iftex}
\ifPDFTeX
  \usepackage[T1]{fontenc}
  \usepackage[utf8]{inputenc}
\else
  \usepackage{fontspec}
\fi
\usepackage[french]{babel}
\usepackage{amsmath,amssymb,amsthm}
\usepackage[margin=2.5cm]{geometry}
%% Les figures : TikZ, pour que leurs étiquettes soient composées dans les
%% polices du document. Voir la skill `illustrate-theorem`.
\usepackage{tikz}
\usetikzlibrary{calc}

\usepackage[hidelinks]{hyperref}

\theoremstyle{definition}
\newtheorem{definition}{Définition}
\newtheorem{exemple}{Exemple}
\theoremstyle{plain}
\newtheorem{theoreme}{Théorème}
\newtheorem{lemme}[theoreme]{Lemme}
%(reponse)s
%% Un exemple ne se démontre pas : on explique ce qu'il montre.
\newenvironment{explication}{\begin{proof}[Explication]}{\end{proof}}

%% Un énoncé écrit mais non démontré : la preuve Lean est un `sorry`.
\newcommand{\admis}{\par\smallskip\noindent\textit{Admis : l'énoncé est écrit en Lean, sa démonstration reste à faire.}\par}

%% Renvoi à la déclaration Lean, une ligne après la démonstration, aligné à droite.
\newcommand{\source}[2]{\par\smallskip\noindent\hfill{\footnotesize\href{#1}{\texttt{#2}}}\par\smallskip}

\title{%(titre)s}
\date{}

\begin{document}
\maketitle
%% Les identifiants Lean en machine à écrire ne se coupent pas : on tolère des
%% espacements plus lâches plutôt que des lignes qui débordent.
\sloppy
"""

# Référence de Lean, donnée discrètement en pied de document
# (https://lean-lang.org/learn/#how-to-cite-lean)
CITATION = r"""\vfill
\noindent\rule{0.35\linewidth}{0.4pt}\par
\noindent{\footnotesize Leonardo de Moura et Sebastian Ullrich,
\emph{The Lean~4 Theorem Prover and Programming Language},
\emph{Automated Deduction — CADE~28}, Springer, 2021, p.~625--635,
\href{https://doi.org/10.1007/978-3-030-79876-5_37}{doi:10.1007/978-3-030-79876-5\_37}.\par}
"""

# Un sujet d'examen ne pose pas de théorèmes : il pose des questions, et ce qui
# est écrit là en est la réponse. L'environnement n'est donc pas numéroté — la
# réponse porte déjà le numéro que le sujet donne à sa question — et son corps
# est droit, non italique : ce n'est pas l'énoncé d'un résultat général.
REPONSE = r"""
%% Un sujet pose des questions, non des théorèmes : voir exams/README.md.
\theoremstyle{definition}
\newtheorem*{reponse}{Réponse}
%% Ce qui remplace une démonstration quand il n'y en a pas : la déclaration Lean
%% porte un `sorry`, et ce qui suit dit pourquoi. Ce n'est pas une preuve.
\newtheorem*{enonceadmis}{Énoncé admis}
"""

def environnement(sorte, nom, sujet=False):
    """L'environnement LaTeX qui convient à une déclaration Lean.

    Un `example` est anonyme en Lean : il ne sert à rien d'autre qu'à montrer un
    cas — un calcul mené jusqu'au bout, un contre-exemple. Il devient donc un
    « Exemple » et non un « Théorème », ce que le lecteur du livre doit voir
    aussi nettement que le lecteur du fichier Lean.

    Dans un dossier de sujets d'examen, `sujet` est vrai : ce qui répond à une
    question du sujet est une « Réponse », jamais un théorème. Les définitions,
    elles, gardent leur nom — la fonction d'un exercice reste une définition.
    """
    if sorte == "example":
        return "exemple"
    if sorte in ("def", "abbrev", "instance", "structure", "inductive"):
        return "definition"
    if sujet:
        return "reponse"
    return "lemme" if nom.startswith("lemme") else "theoreme"

def titre_chapitre(dossier):
    """Titre lisible du chapitre, lu dans son index."""
    index = os.path.join(dossier, "README.md")
    if os.path.exists(index):
        for ligne in open(index, encoding="utf-8"):
            if ligne.startswith("# "):
                return ligne[2:].strip()
    return os.path.basename(dossier)

def document_du_chapitre(dossier):
    """Le chemin du document du chapitre : celui qui existe, sinon celui du titre.

    Le nom vient du titre de l'index — mais un chapitre peut être renommé, et le
    document déjà écrit ne suit pas. Reprendre alors le fichier présent plutôt
    que d'en créer un second : deux documents pour un chapitre, c'est la
    transcription perdue d'un côté et un doublon vide de l'autre.
    """
    presents = [f for f in sorted(os.listdir(dossier)) if f.endswith(".tex")]
    if len(presents) == 1:
        return os.path.join(dossier, presents[0])
    return os.path.join(dossier, camel(titre_chapitre(dossier)) + ".tex")

def est_un_sujet(dossier):
    """Vrai pour un dossier de `exams/` : ses déclarations répondent à des questions."""
    return os.path.sep + "exams" + os.path.sep in os.path.abspath(dossier) + os.path.sep

def section_du_fichier(dossier, fichier, racine, base):
    """Les lignes LaTeX d'une section : un fichier Lean, énoncés et renvois."""
    intro, blocs = lire(os.path.join(dossier, fichier))
    relatif = os.path.relpath(os.path.abspath(os.path.join(dossier, fichier)), racine)
    out = [r"\section{" + code_latex(os.path.splitext(fichier)[0]) + "}", ""]
    if intro:
        out += [r"\noindent", prose_latex(intro), ""]
    return out, ecrire_blocs(out, blocs, base, relatif, fichier, est_un_sujet(dossier))

def convertir(dossier):
    """Un document par chapitre : une section par fichier Lean du dossier.

    Un document déjà écrit n'est jamais réécrit — il porte les transcriptions
    françaises, que rien ne saurait engendrer. Mais un chapitre peut recevoir un
    nouveau fichier Lean après coup ; sa section est alors ajoutée à la fin, avant
    la citation. Sans cela le fichier existerait sans que le livre en sache rien,
    et le manque ne se verrait nulle part.
    """
    fichiers = sorted(f for f in os.listdir(dossier) if f.endswith(".lean"))
    if not fichiers:
        return None, 0
    racine = racine_depot(dossier)
    base = base_github(racine)
    titre = titre_chapitre(dossier)
    chemin_tex = document_du_chapitre(dossier)

    if os.path.exists(chemin_tex):
        texte = open(chemin_tex, encoding="utf-8").read()
        manquants = [f for f in fichiers
                     if r"\section{" + code_latex(os.path.splitext(f)[0]) + "}" not in texte]
        if not manquants:
            return chemin_tex, None
        ajout, total = [], 0
        for fichier in manquants:
            lignes, n = section_du_fichier(dossier, fichier, racine, base)
            ajout += lignes
            total += n
        # La citation ferme le document : les nouvelles sections passent devant.
        coupe = texte.rindex(CITATION)
        open(chemin_tex, "w", encoding="utf-8").write(
            texte[:coupe] + "\n".join(ajout) + "\n" + texte[coupe:])
        return chemin_tex, total

    out = [ENTETE % {"source": os.path.basename(dossier), "titre": prose_latex(titre),
                     "reponse": REPONSE if est_un_sujet(dossier) else ""}]
    total = 0
    for fichier in fichiers:
        lignes, n = section_du_fichier(dossier, fichier, racine, base)
        out += lignes
        total += n
    out += [CITATION, r"\end{document}", ""]
    open(chemin_tex, "w", encoding="utf-8").write("\n".join(out))
    return chemin_tex, total

def ecrire_blocs(out, blocs, base, relatif, source, sujet=False):
    """Ajoute au document les blocs d'un fichier Lean ; renvoie le nombre d'énoncés."""
    total = 0
    for sorte, contenu in blocs:
        if sorte == "section":
            out += [r"\subsection{" + prose_latex(contenu) + "}", ""]
        elif sorte == "remarque":
            out += [r"\noindent", prose_latex(contenu), ""]
        else:
            mot, nom, doc, debut, fin = contenu
            env = environnement(mot, nom, sujet)
            lignes = f"L{debut}"
            # « # » est le caractère de paramètre de TeX : il doit être échappé
            # jusque dans une URL passée à \href.
            lien = f"{base}/{relatif}#{lignes}".replace("#", r"\#") if base else ""
            reperage = code_latex(f"{source}#{lignes}")
            out += [r"\begin{" + env + "}",
                    prose_latex(doc),
                    r"\end{" + env + "}"]
            if env != "definition":
                # la démonstration transcrite vient s'insérer ici, avant le renvoi
                out.append(r"% démonstration à transcrire (skill transcribe-lean-proof)")
            out += [r"\source{" + lien + "}{" + reperage + "}", ""]
            total += 1
    return total

def renvois(dossier, fichier):
    """Les renvois attendus pour un fichier Lean, dans l'ordre de ses déclarations."""
    racine = racine_depot(dossier)
    base = base_github(racine)
    _, blocs = lire(os.path.join(dossier, fichier))
    relatif = os.path.relpath(os.path.abspath(os.path.join(dossier, fichier)), racine)
    attendus = []
    for sorte, contenu in blocs:
        if sorte == "declaration":
            debut = contenu[3]
            lien = f"{base}/{relatif}#L{debut}".replace("#", r"\#") if base else ""
            attendus.append(r"\source{" + lien + "}{"
                            + code_latex(f"{fichier}#L{debut}") + "}")
    return attendus

def ordre_des_sections(lignes, dossier):
    """Les fichiers Lean dans l'ordre où le document les présente.

    Le document ne suit pas forcément l'ordre alphabétique : une section ajoutée
    après coup se pose à la fin. Réattribuer les renvois dans l'ordre des noms de
    fichiers décalerait alors tout le chapitre — chaque énoncé recevrait le lien de
    son voisin, et rien ne le signalerait, puisque le compte total reste juste.
    """
    connus = {os.path.splitext(f)[0]: f
              for f in os.listdir(dossier) if f.endswith(".lean")}
    out = []
    for i, ligne in enumerate(lignes):
        m = re.match(r"\\section\{(.+)\}$", ligne)
        if m and m.group(1) in connus:
            out.append((i, connus[m.group(1)]))
    return out

def rafraichir_liens(dossier):
    """Réécrit les `\\source` d'un `.tex` existant d'après les lignes actuelles du Lean.

    Chaque section est rafraîchie contre son propre fichier Lean : un décalage ne
    peut donc pas traverser une frontière de section, et une section dont le compte
    ne correspond plus fait échouer tout le chapitre plutôt que de le corrompre.

    Renvoie (chemin, nombre de renvois modifiés) ou (chemin, None) si le nombre de
    déclarations ne correspond plus."""
    chemin_tex = document_du_chapitre(dossier)
    if not os.path.exists(chemin_tex):
        return None, 0
    lignes = open(chemin_tex, encoding="utf-8").read().split("\n")
    sections = ordre_des_sections(lignes, dossier)
    if not sections:
        return chemin_tex, None
    bornes = [i for i, _ in sections] + [len(lignes)]
    modifies = 0
    for k, (_, fichier) in enumerate(sections):
        positions = [i for i in range(bornes[k], bornes[k + 1])
                     if lignes[i].startswith(r"\source{")]
        attendus = renvois(dossier, fichier)
        if len(positions) != len(attendus):
            return chemin_tex, None
        for i, nouveau in zip(positions, attendus):
            if lignes[i] != nouveau:
                lignes[i] = nouveau
                modifies += 1
    if modifies:
        open(chemin_tex, "w", encoding="utf-8").write("\n".join(lignes))
    return chemin_tex, modifies

def tous_les_fichiers():
    """Les dossiers contenant au moins un fichier Lean : chapitres et sujets.

    `exams/` est parcouru comme `courses/` : ses sessions ont elles aussi un
    document jumeau, et `--liens` doit pouvoir en rafraîchir les renvois quand
    une preuve décale les lignes du fichier Lean.
    """
    depot = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    for base in ("courses", "exams"):
        for dossier, _, fichiers in os.walk(os.path.join(depot, base)):
            if any(f.endswith(".lean") for f in fichiers):
                yield dossier

if __name__ == "__main__":
    if len(sys.argv) > 2:
        print(__doc__)
        raise SystemExit(1)
    if len(sys.argv) == 2 and sys.argv[1] == "--liens":
        for chemin in tous_les_fichiers():
            tex, n = rafraichir_liens(chemin)
            if tex is None:
                continue
            if n is None:
                print(f"{tex} : le nombre de déclarations a changé, document laissé tel quel")
            elif n:
                print(f"{tex} : {n} renvoi(s) mis à jour")
        raise SystemExit(0)
    fichiers = [sys.argv[1]] if len(sys.argv) == 2 else list(tous_les_fichiers())
    if not fichiers:
        print("aucun fichier .lean dans courses/ ni exams/")
    for chemin in fichiers:
        tex, n = convertir(chemin)
        if n is None:
            print(f"{tex} : déjà présent, laissé tel quel")
        else:
            print(f"{tex} : {n} déclarations")
