"""Robot video de Brazza-Market. Usage : python robot.py generer | publier"""
import base64, io, json, os, random, re, signal, subprocess, sys, time, unicodedata, wave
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


def ecrire_script(historique):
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
Images disponibles (leur nom dit ce qu'elles montrent) : {", ".join(random.sample(lister_medias(), len(lister_medias())))}.
Chaque scene DOIT avoir "media" = le nom exact d'une image de la liste, la plus proche de la phrase.
Quatre images differentes. N'utilise aucune autre image. site_ et app_ sont des captures de Brazza-Market.
Reponds en JSON : {{"sujet": "titre accrocheur de 3 a 6 mots", "legende": "texte de publication avec 3 hashtags",
"scenes": [{{"phrase": "...", "media": "photo_....jpg"}}]}}"""
    retour = ""
    for _ in range(5):
        script = gemini_json(consigne + retour)
        erreurs = problemes(script)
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
def couper(dessin, texte, police, largeur):
    lignes, ligne = [], ""
    for mot in texte.split():
        essai = (ligne + " " + mot).strip()
        if dessin.textlength(essai, font=police) <= largeur or not ligne:
            ligne = essai
        else:
            lignes.append(ligne); ligne = mot
    return lignes + [ligne]


def bloc(d, texte, y, taille, largeur=900, fond=(10, 40, 25, 215)):
    """Texte centre dans une boite ; le mot le plus long est mis en jaune."""
    police = ImageFont.truetype(POLICE, taille)
    lignes, pas = couper(d, texte, police, largeur), int(taille * 1.3)
    large = max(d.textlength(l, font=police) for l in lignes)
    d.rounded_rectangle((L / 2 - large / 2 - 40, y - 25, L / 2 + large / 2 + 40, y + pas * len(lignes) + 25), 36, fill=fond)
    fort = max(texte.split(), key=len)
    for i, ligne in enumerate(lignes):
        x = L / 2 - d.textlength(ligne, font=police) / 2
        for mot in ligne.split():
            d.text((x, y + i * pas), mot, font=police, fill=(255, 205, 40) if mot == fort else "white",
                   stroke_width=3, stroke_fill="black")
            x += d.textlength(mot + " ", font=police)


def morceaux_de_phrase(phrase):
    mots, sortie = phrase.split(), []
    while mots:
        n = len(mots) if len(mots) <= 4 else 3
        sortie.append(" ".join(mots[:n])); mots = mots[n:]
    return sortie


def calque(chemin, dessiner):
    image = Image.new("RGBA", (L, H), (0, 0, 0, 0))
    dessiner(ImageDraw.Draw(image), image)
    image.save(chemin)


def ffmpeg(*args):
    subprocess.run(["ffmpeg", "-nostdin", "-y", "-loglevel", "error", *args], check=True, timeout=600)


def monter(scenes, voix, sortie, titre=""):
    with wave.open(voix) as w:
        duree = w.getnframes() / w.getframerate()
    if not 12 <= duree <= 45:
        sys.exit(f"ERREUR : voix de {duree:.0f} s, hors limites. Rien n'est publie.")
    X, FIN = 0.4, 3.0  # transition et carte de fin
    total = sum(len(s["phrase"]) for s in scenes)
    temps = [duree * len(s["phrase"]) / total for s in scenes]
    mouvements = [("1.0+0.14*on/{n}", "0.5"), ("1.14-0.14*on/{n}", "0.5"), ("1.14", "on/{n}"), ("1.14", "1-on/{n}")]
    for i, s in enumerate(scenes):
        etape(f"Montage de la scene {i + 1}/4 : {s['media']}")
        image = ImageOps.exif_transpose(Image.open(os.path.join("medias", s["media"]))).convert("RGB")
        if not s["media"].lower().startswith("photo_"):  # capture : entiere sur fond vert
            fond = Image.new("RGB", (L, H), (16, 75, 45))
            capture = ImageOps.contain(image, (900, 1100))
            fond.paste(capture, ((L - capture.width) // 2, 200))
            image = fond
        ImageOps.fit(image, (L * 2, H * 2)).save(f"travail/fond{i}.jpg", quality=92)
        longueur = temps[i] + X
        n = int(longueur * 30) + 1
        z, px = (v.format(n=n) for v in mouvements[i % 4])
        filtre = (f"[0:v]zoompan=z='{z}':x='(iw-iw/zoom)*({px})':y='(ih-ih/zoom)/2':d={n}:s={L}x{H}:fps=30[v0]")
        entrees = ["-i", f"travail/fond{i}.jpg"]
        parts = morceaux_de_phrase(s["phrase"])
        poids, debut = sum(len(p) for p in parts), 0.0
        for k, texte in enumerate(parts):
            fin = longueur if k == len(parts) - 1 else debut + temps[i] * len(texte) / poids

            def dessiner(d, _, texte=texte):
                bloc(d, texte, 1180, 80)

            calque(f"travail/t{i}_{k}.png", dessiner)
            entrees += ["-i", f"travail/t{i}_{k}.png"]
            filtre += f";[v{k}][{k + 1}:v]overlay=0:'if(lt(t-{debut:.2f},0.22),70*pow(1-(t-{debut:.2f})/0.22,2),0)':enable='between(t,{debut:.2f},{fin - 0.01:.2f})'[v{k + 1}]"
            debut = fin
        n_v = len(parts)
        if i == 0 and titre:  # le titre glisse depuis la gauche
            calque("travail/titre.png", lambda d, _: bloc(d, titre, 330, 58, 820, (242, 153, 0, 240)))
            entrees += ["-i", "travail/titre.png"]
            filtre += f";[v{n_v}][{n_v + 1}:v]overlay=x='if(lt(t,0.5),-main_w*pow(1-t/0.5,3),0)':y=0[v{n_v + 1}]"
            n_v += 1
        ffmpeg(*entrees, "-filter_complex", filtre + f";[v{n_v}]format=yuv420p[v]", "-map", "[v]",
               "-frames:v", str(n), "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", f"travail/scene{i}.mp4")

    logo = Image.open("medias/logo.png").convert("RGBA")

    calques = [
        lambda d, image: (d.ellipse((L / 2 - 270, 330, L / 2 + 270, 870), fill="white"),
                          image.alpha_composite(ImageOps.contain(logo, (460, 460)),
                                                ((L - ImageOps.contain(logo, (460, 460)).width) // 2,
                                                 600 - ImageOps.contain(logo, (460, 460)).height // 2))),
        lambda d, _: bloc(d, "Inscris ton commerce sur Brazza-Market", 960, 68, fond=(0, 0, 0, 0)),
        lambda d, _: bloc(d, "brazza-market.cg", 1280, 70, fond=(242, 153, 0, 255)),
    ]
    entrees = ["-f", "lavfi", "-i", f"color=c=0x104B2D:s={L}x{H}:r=30:d={FIN}"]
    filtre, courant = [], "0:v"
    for k, (dessin, depart) in enumerate(zip(calques, (0.1, 0.55, 1.0))):
        calque(f"travail/fin{k}.png", dessin)
        entrees += ["-loop", "1", "-framerate", "30", "-t", f"{FIN:.2f}", "-i", f"travail/fin{k}.png"]
        y = f"if(lt(t,{depart}),main_h,if(lt(t-{depart},0.45),600*pow(1-(t-{depart})/0.45,3),0))"
        filtre.append(f"[{courant}][{k + 1}:v]overlay=0:'{y}'[f{k}]")
        courant = f"f{k}"
    ffmpeg(*entrees, "-filter_complex", ";".join(filtre) + f";[{courant}]format=yuv420p[v]", "-map", "[v]",
           "-t", f"{FIN:.2f}", "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "travail/scene4.mp4")

    def coin(d, image):  # logo en haut a droite, sur toute la video
        d.ellipse((L - 240, 90, L - 40, 290), fill="white")
        petit = ImageOps.contain(logo, (170, 170))
        image.alpha_composite(petit, (L - 140 - petit.width // 2, 190 - petit.height // 2))

    calque("travail/logo.png", coin)
    Image.new("RGB", (L, 14), (242, 153, 0)).save("travail/barre.png")
    entrees = [a for i in range(5) for a in ("-i", f"travail/scene{i}.mp4")]
    entrees += ["-i", "travail/logo.png", "-i", "travail/barre.png", "-i", voix]
    filtre, courant, offset = [], "0:v", 0.0
    for i, effet in enumerate(["wipeleft", "slideup", "circleopen", "fade"]):
        offset += temps[i]
        filtre.append(f"[{courant}][{i + 1}:v]xfade=transition={effet}:duration={X}:offset={offset:.3f}[x{i}]")
        courant = f"x{i}"
    longueur = duree + FIN
    filtre.append(f"[{courant}][5:v]overlay=0:0[l];[l][6:v]overlay=x='-W+main_w*t/{longueur:.2f}':y=H-h[v]".replace("-W+", "-w+").replace("y=H-h", "y=main_h-h"))
    if os.path.exists("musique.mp3"):  # facultatif : une musique libre de droits
        entrees += ["-stream_loop", "-1", "-i", "musique.mp3"]
        filtre.append("[7:a]apad[p];[8:a]volume=0.08[m];[p][m]amix=inputs=2:duration=longest[a]")
    else:
        filtre.append("[7:a]apad[a]")
    ffmpeg(*entrees, "-filter_complex", ";".join(filtre), "-map", "[v]", "-map", "[a]", "-r", "30",
           "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
           "-c:a", "aac", "-ar", "44100", "-t", f"{longueur:.2f}", sortie)


def generer():
    historique = lire_historique()
    aujourdhui = datetime.now(HEURE_CONGO).date()
    if os.environ.get("PROGRAMME") == "oui" and historique:
        ecart = (aujourdhui - date.fromisoformat(historique[-1]["date"])).days
        if ecart < JOURS_ENTRE_VIDEOS:
            print(f"Derniere video il y a {ecart} jour(s) : rien a faire aujourd'hui.")
            return
    os.makedirs("travail", exist_ok=True)
    os.makedirs("site", exist_ok=True)
    etape("1/3 Ecriture du texte")
    script = ecrire_script(historique)
    print(json.dumps(script, ensure_ascii=False, indent=2))
    etape("2/3 Voix")
    fabriquer_voix(" ".join(s["phrase"] for s in script["scenes"]), "travail/voix.wav")
    nom = f"video-{int(time.time())}.mp4"
    etape("3/3 Montage")
    monter(script["scenes"], "travail/voix.wav", f"site/{nom}", script["sujet"])
    etape("Video terminee")
    with open("publication.json", "w", encoding="utf-8") as f:
        json.dump({"fichier": nom, "sujet": script["sujet"], "legende": script["legende"]}, f, ensure_ascii=False)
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
        historique.append({"date": datetime.now(HEURE_CONGO).date().isoformat(), "sujet": pub["sujet"]})
        with open("historique.json", "w", encoding="utf-8") as f:
            json.dump(historique, f, ensure_ascii=False, indent=1)
        time.sleep(150)
    for service, ident in envois.items():
        post = donnees(buffer("query($i: PostInput!) { post(input: $i) { status error { message } } }",
                              {"i": {"id": ident}}))["post"]
        print(service, ":", post["status"], post.get("error") or "")
        if post["status"] == "error":
            echecs.append(service)
    if echecs:
        sys.exit("ERREUR : publication en echec sur " + ", ".join(echecs))


if __name__ == "__main__":
    {"generer": generer, "publier": publier}[sys.argv[1]]()
