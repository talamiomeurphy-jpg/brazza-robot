"""Robot video de Brazza-Market. Usage : python robot.py generer | publier"""
import base64, io, json, os, random, re, shutil, signal, subprocess, sys, time, unicodedata, wave
from datetime import date, datetime, timedelta, timezone
import requests
from PIL import Image, ImageDraw, ImageFont, ImageOps

MODELES_TEXTE = ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "gemini-3.6-flash", "gemini-3.8-flash"]
MODELES_VOIX = ["gemini-3.8-flash-tts", "gemini-3.8-flash-lite-tts"]
VOIX = "Kore"
JOURS_ENTRE_VIDEOS = 3
L, H = 1080, 1920
POLICE = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
HEURE_CONGO = timezone(timedelta(hours=1))

FICHE = """CE QU'EST BRAZZA-MARKET : un annuaire en ligne des commerces de Brazzaville (brazza-market.cg).
Un client y cherche un commerce par arrondissement ou par categorie, puis le contacte directement, par exemple sur WhatsApp.
Un commercant y inscrit sa boutique ; l'inscription est actuellement gratuite. Public : des habitants qui utilisent leur telephone.
CE QUE CE N'EST PAS : pas une boutique en ligne, pas une place de marche. Brazza-Market ne vend rien, ne livre rien,
n'encaisse aucun paiement, n'a ni panier ni commande, ne fixe aucun prix et ne garantit ni clients ni ventes."""

RUBRIQUES = [
    "Commercant : des habitants cherchent des commerces sur leur telephone, presente ta boutique dans l'annuaire.",
    "Client : comment trouver un commerce a Brazzaville par arrondissement ou categorie, puis le contacter.",
    "Conseil au commercant : de belles photos et une description claire de son activite.",
    "Conseil au commercant : repondre vite et poliment aux messages WhatsApp.",
]
REPERES_LOCAUX = ["brazzaville", "bacongo", "poto-poto", "moungali", "ouenze", "talangai",
                  "makelekele", "mfilou", "madibou", "djiri", "mtn", "airtel", "whatsapp", "mbote"]
INTERDITS = ["election", "president", "gouvernement", "politique", "dieu", "eglise", "priere",
             "garanti", "meilleur prix", "numero un", "des milliers", "des centaines", "fcfa"]


def sans_accents(texte):
    return "".join(c for c in unicodedata.normalize("NFD", texte.lower()) if unicodedata.category(c) != "Mn")


def secret(nom):
    valeur = os.environ.get(nom, "").strip()
    if not valeur:
        sys.exit(f"ERREUR : le secret {nom} est vide ou absent.")
    return valeur


def lire_historique():
    try:
        with open("historique.json", encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return []


def sortie_github(nom, valeur):
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as f:
            f.write(f"{nom}={valeur}\n")


# ---------- Suivi pour le tableau de bord ----------
def github(methode, chemin, **options):
    depot = os.environ.get("GITHUB_REPOSITORY", "")
    base = chemin if chemin.startswith("https://") else f"https://api.github.com/repos/{depot}/{chemin}"
    entetes = {"Authorization": "Bearer " + os.environ.get("GH_TOKEN", ""), "Accept": "application/vnd.github+json"}
    entetes.update(options.pop("headers", {}))
    return requests.request(methode, base, headers=entetes, timeout=options.pop("timeout", 30), **options)


def signaler(nom_etape, erreur=None):
    """Ecrit etat.json sur la branche 'etat'. Ne doit jamais faire echouer le robot."""
    if not os.environ.get("GH_TOKEN"):
        return
    try:
        r = github("GET", "contents/etat.json?ref=etat")
        ancien, sha = {}, None
        if r.ok:
            sha = r.json()["sha"]
            ancien = json.loads(base64.b64decode(r.json()["content"]))
        else:
            github("POST", "git/refs", json={"ref": "refs/heads/etat", "sha": os.environ.get("GITHUB_SHA", "")})
            r = github("GET", "contents/etat.json?ref=etat")
            if r.ok:
                sha = r.json()["sha"]
        maintenant = datetime.now(HEURE_CONGO).isoformat(timespec="seconds")
        echecs = ancien.get("echecs", [])
        if erreur:
            echecs = (echecs + [{"date": maintenant, "etape": ancien.get("etape", ""), "erreur": erreur[:300]}])[-60:]
        contenu = {"etape": nom_etape, "maj": maintenant, "run": os.environ.get("GITHUB_RUN_ID", ""),
                   "mode": "production" if os.environ.get("PUBLIER") == "oui" else "essai",
                   "erreur": (erreur or "")[:300], "echecs": echecs}
        corps = {"message": "etat", "branch": "etat",
                 "content": base64.b64encode(json.dumps(contenu, ensure_ascii=False).encode()).decode()}
        if sha:
            corps["sha"] = sha
        github("PUT", "contents/etat.json", json=corps)
    except Exception as e:  # le suivi est secondaire
        print("Suivi indisponible :", type(e).__name__)


def archiver(chemin, nom, sujet):
    """Garde la video publiee dans les Releases GitHub."""
    try:
        r = github("POST", "releases", json={"tag_name": nom[:-4], "name": sujet, "body": sujet})
        r.raise_for_status()
        url = r.json()["upload_url"].split("{")[0] + "?name=" + nom
        with open(chemin, "rb") as f:
            github("POST", url, data=f.read(), headers={"Content-Type": "video/mp4"}, timeout=300).raise_for_status()
        return True
    except Exception as e:
        print("Attention : archivage impossible :", type(e).__name__, e)
        return False


def archives():
    """Remet en ligne les videos archivees, pour les regarder dans le tableau de bord."""
    os.makedirs("site", exist_ok=True)
    recentes = [h["fichier"] for h in lire_historique() if h.get("fichier")][-20:]
    for nom in recentes:
        try:
            r = requests.get(f"https://github.com/{os.environ['GITHUB_REPOSITORY']}/releases/download/{nom[:-4]}/{nom}",
                             timeout=120)
            r.raise_for_status()
            with open(os.path.join("site", nom), "wb") as f:
                f.write(r.content)
        except Exception as e:
            print("Archive absente :", nom, type(e).__name__)


# ---------- Gemini ----------
def etape(message):
    print(datetime.now(HEURE_CONGO).strftime("%H:%M:%S"), message, flush=True)


class TropLong(Exception):
    pass


def _stop(*_):
    raise TropLong()


def gemini(modeles, corps):
    """Essaie chaque modele. Surcharge ou lenteur : on patiente, puis on passe au suivant."""
    erreur = ""
    for tour in range(3):
        for modele in list(modeles):
            etape(f"Appel a {modele}...")
            signal.signal(signal.SIGALRM, _stop)
            signal.alarm(100)  # limite stricte par appel
            try:
                r = requests.post(
                    f"https://generativelanguage.googleapis.com/v1beta/models/{modele}:generateContent",
                    headers={"x-goog-api-key": secret("GEMINI_API_KEY")}, json=corps, timeout=90)
                if r.ok:
                    parts = r.json()["candidates"][0]["content"]["parts"]
                    modeles.remove(modele)
                    modeles.insert(0, modele)  # ce modele repond : on le garde en premier
                    return parts
                erreur = f"{modele} : {r.status_code} {r.text[:300]}"
            except (requests.RequestException, KeyError, IndexError, ValueError) as e:
                erreur = f"{modele} : {type(e).__name__}"
            except TropLong:
                erreur = f"{modele} : aucune reponse complete en 100 s"
            finally:
                signal.alarm(0)
            print("Gemini :", erreur, flush=True)
        if tour < 2:
            time.sleep(60 * (tour + 1))
    sys.exit("ERREUR Gemini : " + erreur)


def gemini_json(consigne):
    parts = gemini(MODELES_TEXTE, {
        "contents": [{"parts": [{"text": consigne}]}],
        "generationConfig": {"responseMimeType": "application/json"}})
    return json.loads("".join(p.get("text", "") for p in parts))


def problemes(script):
    """Controles automatiques. Liste vide = script accepte."""
    scenes = script.get("scenes", [])
    if len(scenes) != 4 or not all(s.get("phrase") and s.get("media") in lister_medias() for s in scenes) or len({s["media"] for s in scenes}) != 4:
        return ["il faut 4 scenes, chacune avec une phrase et une image DIFFERENTE de la liste"]
    texte = " ".join(s["phrase"] for s in scenes)
    tout = sans_accents(texte + " " + script.get("legende", ""))
    liste = []
    if not 35 <= len(texte.split()) <= 80:
        liste.append(f"{len(texte.split())} mots au lieu de 45 a 65")
    if re.search(r"\d", texte + script.get("legende", "")):
        liste.append("aucun chiffre autorise")
    if not any(mot in tout for mot in REPERES_LOCAUX):
        liste.append("aucun repere local")
    liste += [f"mot interdit : {m}" for m in INTERDITS if re.search(rf"\b{m}\b", tout)]
    return liste


def lister_medias():
    """Fichiers de medias/ : photo_* = fond plein ecran, site_* ou app_* = capture affichee en entier."""
    if not os.path.isdir("medias"):
        return []
    return sorted(f for f in os.listdir("medias")
                  if f.lower().startswith(("photo_", "site_", "app_")) and f.lower().endswith((".png", ".jpg", ".jpeg")))


def images_fraiches(historique):
    """4 images : les moins utilisees d'abord, et au plus 2 venant d'une meme video passee."""
    toutes = lister_medias()
    random.shuffle(toutes)
    videos = [set(h.get("medias") or []) for h in historique]
    usages = {m: sum(m in v for v in videos) for m in toutes}
    dernier = {m: max((i for i, v in enumerate(videos) if m in v), default=-1) for m in toutes}
    toutes.sort(key=lambda m: (usages[m], dernier[m] if usages[m] else 0))
    choix = []
    for m in toutes:
        if all(len(v & set(choix + [m])) <= 2 for v in videos):
            choix.append(m)
        if len(choix) == 4:
            return choix
    return toutes[:4]


def ecrire_script(historique):
    fraiches = images_fraiches(historique)
    rubrique = RUBRIQUES[int(os.environ.get("GITHUB_RUN_NUMBER", "0")) % len(RUBRIQUES)]
    deja = "; ".join(h["sujet"] for h in historique[-30:]) or "aucun"
    consigne = f"""Tu ecris une video verticale de 20 a 30 secondes pour Brazza-Market (brazza-market.cg),
annuaire des commerces de Brazzaville. Public principal : les commercants.
{FICHE}
N'affirme RIEN sur Brazza-Market qui ne soit pas dans cette fiche.
Rubrique : {rubrique}
Sujets deja traites, a ne pas repeter : {deja}
Regles : francais simple, avec les accents. 4 phrases courtes, 45 a 65 mots au total. La 1re accroche,
les 2 suivantes donnent une idee et une action faisable aujourd'hui, la 4e invite a aller sur Brazza-Market.
Cite un element local (Brazzaville, un arrondissement, WhatsApp, MTN ou Airtel).
Le public utilise un TELEPHONE : ne parle jamais d'ordinateur, et les images ne doivent pas en montrer.
La legende non plus ne promet pas de clients. Ecris "actuellement gratuit", jamais seulement "gratuit".

Aucun chiffre, ni en lettres pour des statistiques, aucun prix, aucune promesse, aucune boutique ni personne
reelle, aucun temoignage, pas de politique ni de religion. N'invente aucune fonction du site.
Images disponibles (leur nom dit ce qu'elles montrent) : {", ".join(random.sample(fraiches, len(fraiches)))}.
Utilise CHACUNE de ces quatre images une fois et adapte tes phrases a ce qu'elles montrent.
Chaque scene DOIT avoir "media" = le nom exact d'une image de la liste, la plus proche de la phrase.
Quatre images differentes. N'utilise aucune autre image. site_ et app_ sont des captures de Brazza-Market.
Reponds en JSON : {{"sujet": "titre accrocheur de 3 a 6 mots", "legende": "texte de publication avec 3 hashtags",
"scenes": [{{"phrase": "...", "media": "photo_....jpg"}}]}}"""
    retour = ""
    for _ in range(5):
        script = gemini_json(consigne + retour)
        erreurs = problemes(script)
        if not erreurs and any(x["media"] not in fraiches for x in script["scenes"]):
            erreurs = ["une image ne figure pas dans la liste proposee"]
        if not erreurs:
            avis = gemini_json(
                "Relis cette publicite de Brazza-Market. Brazza-Market est L'ANNONCEUR : son nom, brazza-market.cg, "
                "'notre annuaire', ses hashtags, Brazzaville, ses arrondissements, WhatsApp, MTN, Airtel et "
                "l'inscription actuellement gratuite sont AUTORISES. Encourager (etre visible, etre trouve) est autorise. "
                "Refuse seulement : un resultat garanti, un chiffre ou un prix invente, une fonction inventee, "
                "une personne ou une AUTRE boutique nommee, un temoignage, un sujet politique ou religieux, une faute de francais, "
                "ou un conseil dangereux. Refuse aussi toute affirmation sur Brazza-Market absente de cette fiche ou contraire : " + FICHE + " "
                "Reponds en JSON {\"ok\": true|false, \"raison\": \"...\"}.\n"
                + json.dumps(script, ensure_ascii=False))
            if avis.get("ok") is True:
                return script
            erreurs = [str(avis.get("raison", "refuse par la relecture"))]
        print("Script refuse :", erreurs)
        retour = "\nTa version precedente a ete refusee : " + "; ".join(erreurs)
    sys.exit("ERREUR : aucun script acceptable apres 5 essais. Rien n'est publie.")


def fabriquer_voix(texte, chemin):
    base = {"contents": [{"role": "user", "parts": [{"text": texte}]}]}
    base["generationConfig"] = {"responseModalities": ["AUDIO"],
                                "speechConfig": {"voiceConfig": {"voice": VOIX}}}
    donnees = base64.b64decode(next(p["inlineData"]["data"] for p in gemini(MODELES_VOIX, base) if "inlineData" in p))
    if donnees[:4] == b"RIFF":
        with open(chemin, "wb") as f:
            f.write(donnees)
    else:  # audio brut 24 kHz mono 16 bits
        with wave.open(chemin, "wb") as w:
            w.setnchannels(1); w.setsampwidth(2); w.setframerate(24000); w.writeframes(donnees)


# ---------- Images et montage ----------
def choisir_musique():
    """Fait tourner les fichiers .mp3 du dossier musique, un par publication."""
    pistes = sorted(f for f in os.listdir("musique") if f.lower().endswith(".mp3")) if os.path.isdir("musique") else []
    return os.path.join("musique", pistes[len(lire_historique()) % len(pistes)]) if pistes else None


def monter(scenes, voix, sortie, titre=""):
    piste = choisir_musique()
    with wave.open(voix) as w:
        duree = w.getnframes() / w.getframerate()
    if not 12 <= duree <= 45:
        sys.exit(f"ERREUR : voix de {duree:.0f} s, hors limites. Rien n'est publie.")
    public = "remotion/public"
    shutil.rmtree(public, ignore_errors=True)
    os.makedirs(public)
    total = sum(len(s["phrase"]) for s in scenes)
    donnees_video = {"titre": titre, "musique": bool(piste), "scenes": []}
    for s in scenes:
        shutil.copy(os.path.join("medias", s["media"]), public)
        donnees_video["scenes"].append({"media": s["media"], "phrase": s["phrase"],
                                        "duree": round(duree * len(s["phrase"]) / total * 30)})
    shutil.copy("medias/logo.png", public)
    shutil.copy(voix, os.path.join(public, "voix.wav"))
    if donnees_video["musique"]:
        shutil.copy(piste, os.path.join(public, "musique.mp3"))
    with open("remotion/donnees.json", "w", encoding="utf-8") as f:
        json.dump(donnees_video, f, ensure_ascii=False)
    etape("Animation avec Remotion (quelques minutes)")
    subprocess.run(["npx", "remotion", "render", "src/index.jsx", "exemple", os.path.abspath(sortie),
                    "--props=donnees.json", "--log=error"], cwd="remotion", check=True, timeout=900)


def date_prevue(historique, choisie):
    """La date choisie dans le tableau de bord passe avant la regle des 3 jours, jusqu'a la publication."""
    dernier = date.fromisoformat(historique[-1]["date"]) if historique else None
    try:
        voulue = date.fromisoformat(choisie.strip())
        if not dernier or voulue > dernier:
            return voulue
    except ValueError:
        pass
    return dernier + timedelta(days=JOURS_ENTRE_VIDEOS) if dernier else None


def generer():
    historique = lire_historique()
    aujourdhui = datetime.now(HEURE_CONGO).date()
    if os.environ.get("PROGRAMME") == "oui":
        prevue = date_prevue(historique, os.environ.get("PROCHAINE", ""))
        if prevue and aujourdhui < prevue:
            print(f"Prochaine video prevue le {prevue} : rien a faire aujourd'hui.")
            return
    os.makedirs("travail", exist_ok=True)
    os.makedirs("site", exist_ok=True)
    etape("1/3 Ecriture du texte")
    signaler("texte")
    script = ecrire_script(historique)
    print(json.dumps(script, ensure_ascii=False, indent=2))
    etape("2/3 Voix")
    signaler("voix")
    fabriquer_voix(" ".join(s["phrase"] for s in script["scenes"]), "travail/voix.wav")
    nom = f"video-{int(time.time())}.mp4"
    etape("3/3 Montage")
    signaler("montage")
    monter(script["scenes"], "travail/voix.wav", f"site/{nom}", script["sujet"])
    etape("Video terminee")
    signaler("mise_en_ligne")
    with open("publication.json", "w", encoding="utf-8") as f:
        json.dump({"fichier": nom, "sujet": script["sujet"], "legende": script["legende"],
                   "medias": [s["media"] for s in script["scenes"]]}, f, ensure_ascii=False)
    sortie_github("video", nom)


# ---------- Buffer ----------
def buffer(requete, variables=None):
    r = requests.post("https://api.buffer.com", json={"query": requete, "variables": variables or {}},
                      headers={"Authorization": "Bearer " + secret("BUFFER_API_KEY")}, timeout=120)
    try:
        return r.json()
    except ValueError:
        sys.exit(f"ERREUR Buffer : {r.status_code} {r.text[:300]}")


def donnees(reponse):
    if reponse.get("errors") or not reponse.get("data"):
        sys.exit("ERREUR Buffer : " + json.dumps(reponse)[:600])
    return reponse["data"]


def creer(canal, service, texte, url):
    meta = {"facebook": {"type": "reel"}} if service == "facebook" else {"tiktok": {"isAiGenerated": True}}
    requete = """mutation($input: CreatePostInput!) { createPost(input: $input) {
      ... on PostActionSuccess { post { id } } ... on MutationError { message } } }"""
    entree = {"channelId": canal, "text": texte, "schedulingType": "automatic", "mode": "shareNow",
              "assets": [{"video": {"url": url}}], "metadata": meta}
    rep = buffer(requete, {"input": entree})
    if service == "tiktok" and "isAiGenerated" in json.dumps(rep.get("errors", "")):
        print("Attention : Buffer refuse l'etiquette IA pour TikTok, envoi sans elle.")
        del entree["metadata"]
        rep = buffer(requete, {"input": entree})
    res = (rep.get("data") or {}).get("createPost") or {}
    if "post" in res:
        return res["post"]["id"]
    print(f"Echec {service} :", json.dumps(rep)[:600])
    return None


def publier():
    with open("publication.json", encoding="utf-8") as f:
        pub = json.load(f)
    url = os.environ["URL_SITE"].rstrip("/") + "/" + pub["fichier"]
    for _ in range(30):
        if requests.head(url, timeout=30).status_code == 200:
            break
        time.sleep(10)
    else:
        sys.exit("ERREUR : la video n'est pas accessible en ligne : " + url)
    orgs = donnees(buffer("{ account { organizations { id } } }"))["account"]["organizations"]
    canaux = []
    for org in orgs:
        canaux += donnees(buffer("query($i: ChannelsInput!) { channels(input: $i) { id service name } }",
                                 {"i": {"organizationId": org["id"]}}))["channels"]
    signaler("publication")
    envois, echecs = {}, []
    for service in ("facebook", "tiktok"):
        canal = next((c for c in canaux if c["service"] == service), None)
        ident = canal and creer(canal["id"], service, pub["legende"], url)
        if ident:
            envois[service] = ident
        else:
            echecs.append(service)
    if envois:  # on note tout de suite, pour ne jamais publier deux fois
        historique = lire_historique()
        entree = {"date": datetime.now(HEURE_CONGO).date().isoformat(), "sujet": pub["sujet"],
                  "legende": pub["legende"], "medias": pub.get("medias", []),
                  "reseaux": {s: ("envoyé" if s in envois else "échec") for s in ("facebook", "tiktok")}}
        historique.append(entree)
        ecrire_historique(historique)
        if archiver(os.path.join("site", pub["fichier"]), pub["fichier"], pub["sujet"]):
            entree["fichier"] = pub["fichier"]
            ecrire_historique(historique)
        time.sleep(150)
        for service, ident in envois.items():
            try:
                post = donnees(buffer("query($i: PostInput!) { post(input: $i) { status error { message } } }",
                                      {"i": {"id": ident}}))["post"]
            except (SystemExit, Exception) as e:
                print(service, ": statut illisible", e)
                continue
            print(service, ":", post["status"], post.get("error") or "")
            if post["status"] == "error":
                echecs.append(service)
                entree["reseaux"][service] = "échec"
            elif post["status"] == "sent":
                entree["reseaux"][service] = "publié"
        ecrire_historique(historique)
    if echecs:
        sys.exit("ERREUR : publication en echec sur " + ", ".join(echecs))
    signaler("termine")


def ecrire_historique(historique):
    with open("historique.json", "w", encoding="utf-8") as f:
        json.dump(historique, f, ensure_ascii=False, indent=1)


if __name__ == "__main__":
    commande = sys.argv[1]
    try:
        {"generer": generer, "publier": publier, "archives": archives, "essai_fini": lambda: signaler("essai_termine")}[commande]()
    except SystemExit as e:
        if isinstance(e.code, str):
            signaler("echec", e.code)
        raise
    except Exception as e:
        signaler("echec", f"{type(e).__name__} : {e}")
        raise
