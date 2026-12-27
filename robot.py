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

RUBRIQUES = [
    "Vendre mieux a Brazzaville : un conseil concret pour un commercant (photo, WhatsApp, prix, livraison, paiement mobile).",
    "Brazza-Market en bref : annuaire gratuit des commerces de Brazzaville, contact WhatsApp direct, recherche par quartier.",
    "Brazzaville, comment ca marche : le commerce dans les arrondissements (Makelekele, Bacongo, Poto-Poto, Moungali, Ouenze, Talangai, Mfilou, Madibou, Djiri).",
    "Appel direct : un commercant de Brazzaville doit inscrire gratuitement sa boutique sur Brazza-Market.",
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
    if len(scenes) != 4 or not all(s.get("phrase") and s.get("image") for s in scenes):
        return ["il faut exactement 4 scenes avec phrase et image"]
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
Rubrique : {rubrique}
Sujets deja traites, a ne pas repeter : {deja}
Regles : francais simple, avec les accents. 4 phrases courtes, 45 a 65 mots au total. La 1re accroche,
les 2 suivantes donnent une idee et une action faisable aujourd'hui, la 4e invite a aller sur Brazza-Market.
Cite un element local (Brazzaville, un arrondissement, WhatsApp, MTN ou Airtel).
Le public utilise un TELEPHONE : ne parle jamais d'ordinateur, et les images ne doivent pas en montrer.
La legende non plus ne promet pas de clients. Ecris "actuellement gratuit", jamais seulement "gratuit".

Aucun chiffre, ni en lettres pour des statistiques, aucun prix, aucune promesse, aucune boutique ni personne
reelle, aucun temoignage, pas de politique ni de religion. N'invente aucune fonction du site.
Images disponibles (leur nom dit ce qu'elles montrent) : {", ".join(lister_medias()) or "aucune"}.
Pour chaque scene, "media" = le nom exact d'une de ces images SEULEMENT si elle correspond a la phrase,
sinon "". N'utilise pas deux fois la meme. site_ et app_ sont des captures de Brazza-Market.
Reponds en JSON : {{"sujet": "...", "legende": "texte de publication avec 3 hashtags",
"scenes": [{{"phrase": "...", "image": "2 mots anglais pour une photo (objet ou lieu)", "media": ""}}]}}"""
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
                "ou un conseil dangereux. Reponds en JSON {\"ok\": true|false, \"raison\": \"...\"}.\n"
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
def choisir_image(candidates, phrase):
    parts = [{"text": "Publicite pour des habitants de Brazzaville (Congo) qui utilisent leur telephone. Phrase : " + phrase +
              "\nChoisis la photo qui montre clairement un contexte africain (personnes africaines, rue ou marche "
              "d'Afrique subsaharienne). A defaut, un gros plan de telephone sans personne ni ordinateur. "
              "Refuse tout ordinateur et tout decor visiblement europeen, americain ou asiatique. "
              "Reponds en JSON {\"choix\": numero} ou {\"choix\": 0} si aucune ne convient."}]
    for n, (_, contenu) in enumerate(candidates, 1):
        parts += [{"text": f"Photo {n}"}, {"inline_data": {"mime_type": "image/jpeg", "data": base64.b64encode(contenu).decode()}}]
    rep = gemini(MODELES_TEXTE, {"contents": [{"parts": parts}], "generationConfig": {"responseMimeType": "application/json"}})
    n = json.loads("".join(p.get("text", "") for p in rep)).get("choix", 0)
    return candidates[n - 1][0] if isinstance(n, int) and 1 <= n <= len(candidates) else None


def photo(mots, deja, phrase):
    candidates = []
    for recherche in ("african " + mots, "african smartphone", "africa market people"):
        r = requests.get("https://pixabay.com/api/", params={
            "key": secret("PIXABAY_API_KEY"), "q": recherche[:100], "image_type": "photo",
            "safesearch": "true", "per_page": 30}, timeout=60)
        r.raise_for_status()
        choix = [h for h in r.json()["hits"] if h["id"] not in deja
                 and h["id"] not in [c[0]["id"] for c in candidates]
                 and not any(x in h.get("tags", "") for x in ("laptop", "computer", "notebook"))]
        for h in choix[:3]:
            apercu = requests.get(h["webformatURL"], timeout=60)
            apercu.raise_for_status()
            candidates.append((h, apercu.content))
    h = choisir_image(candidates, phrase) if candidates else None
    if h:
        deja.add(h["id"])
        contenu = requests.get(h["largeImageURL"], timeout=60)
        contenu.raise_for_status()
        return Image.open(io.BytesIO(contenu.content)).convert("RGB")
    print("Aucune photo adaptee : fond uni.")
    return Image.new("RGB", (L, H), (20, 90, 50))



def couper(dessin, texte, police, largeur):
    lignes, ligne = [], ""
    for mot in texte.split():
        essai = (ligne + " " + mot).strip()
        if dessin.textlength(essai, font=police) <= largeur:
            ligne = essai
        else:
            lignes.append(ligne); ligne = mot
    return [l for l in lignes + [ligne] if l]


def habillage(phrase, chemin, capture=None):
    """Calque pose sur le fond : logo, texte, adresse et, le cas echeant, la capture entiere."""
    calque = Image.new("RGBA", (L, H), (0, 0, 0, 0 if capture else 90))
    d = ImageDraw.Draw(calque)
    if os.path.exists("medias/logo.png"):  # le logo est toujours affiche
        logo = ImageOps.contain(Image.open("medias/logo.png").convert("RGBA"), (270, 270))
        cx, cy = L // 2, 235
        d.ellipse((cx - 145, cy - 145, cx + 145, cy + 145), fill="white")
        calque.alpha_composite(logo, (cx - logo.width // 2, cy - logo.height // 2))
    else:
        d.rounded_rectangle((210, 180, 870, 290), 30, fill=(27, 122, 61, 255))
        d.text((L / 2, 235), "BRAZZA-MARKET", font=ImageFont.truetype(POLICE, 60), fill="white", anchor="mm")
    if capture:
        image = ImageOps.contain(capture, (900, 700))
        calque.paste(image, ((L - image.width) // 2, 410 + (700 - image.height) // 2))
    taille, pas = (52, 70) if capture else (72, 96)
    police = ImageFont.truetype(POLICE, taille)
    lignes = couper(d, phrase, police, 880)
    centre = 1300 if capture else 900
    haut = centre - len(lignes) * pas // 2
    d.rounded_rectangle((60, haut - 30, 1020, haut + len(lignes) * pas + 30), 40, fill=(0, 0, 0, 170))
    for i, ligne in enumerate(lignes):
        d.text((L / 2, haut + i * pas + pas / 2), ligne, font=police, fill="white", anchor="mm")
    bas = 1520 if capture else 1420
    d.rounded_rectangle((230, bas, 850, bas + 90), 45, fill=(242, 153, 0, 255))
    d.text((L / 2, bas + 45), "brazza-market.cg", font=ImageFont.truetype(POLICE, 52), fill="white", anchor="mm")
    calque.save(chemin)


def ffmpeg(*args):
    subprocess.run(["ffmpeg", "-nostdin", "-y", "-loglevel", "error", *args], check=True, timeout=300)


def monter(scenes, voix, sortie):
    with wave.open(voix) as w:
        duree = w.getnframes() / w.getframerate()
    if not 12 <= duree <= 45:
        sys.exit(f"ERREUR : voix de {duree:.0f} s, hors limites. Rien n'est publie.")
    total = sum(len(s["phrase"]) for s in scenes)
    deja, morceaux = set(), []
    for i, s in enumerate(scenes):
        t = duree * len(s["phrase"]) / total + (1.0 if i == 3 else 0)
        images = int(t * 30) + 1
        nom_media, capture = s.get("media") or "", None
        if nom_media in lister_medias() and nom_media not in deja:
            deja.add(nom_media)
            image = ImageOps.exif_transpose(Image.open(os.path.join("medias", nom_media))).convert("RGB")
            if nom_media.lower().startswith("photo_"):
                fond = image
            else:
                capture, fond = image, Image.new("RGB", (L, H), (20, 90, 50))
            etape(f"Image de l'album : {nom_media}")
        else:
            fond = photo(s["image"], deja, s["phrase"])
        ImageOps.fit(fond, (L, H)).save(f"travail/fond{i}.jpg", quality=92)
        habillage(s["phrase"], f"travail/texte{i}.png", capture)
        etape(f"Montage de la scene {i + 1}/4")
        filtre = (f"[0:v]scale={L*2}:{H*2},zoompan=z='min(zoom+0.0006,1.15)':d={images}:"
                  f"x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s={L}x{H}:fps=30[f];"
                  f"[f][1:v]overlay=0:0,format=yuv420p[v]")
        ffmpeg("-i", f"travail/fond{i}.jpg", "-i", f"travail/texte{i}.png", "-filter_complex", filtre,
               "-map", "[v]", "-frames:v", str(images), "-c:v", "libx264", "-preset", "veryfast",
               f"travail/scene{i}.mp4")
        morceaux.append(f"file 'scene{i}.mp4'")
    with open("travail/liste.txt", "w") as f:
        f.write("\n".join(morceaux))
    ffmpeg("-f", "concat", "-safe", "0", "-i", "travail/liste.txt", "-c", "copy", "travail/muet.mp4")
    entrees = ["-i", "travail/muet.mp4", "-i", voix]
    audio = ["-af", "apad", "-map", "0:v", "-map", "1:a"]
    if os.path.exists("musique.mp3"):  # facultatif : une musique libre de droits
        entrees += ["-stream_loop", "-1", "-i", "musique.mp3"]
        audio = ["-filter_complex", "[2:a]volume=0.08[m];[1:a]apad[v];[v][m]amix=inputs=2:duration=shortest[a]",
                 "-map", "0:v", "-map", "[a]"]
    ffmpeg(*entrees, *audio, "-c:v", "copy", "-c:a", "aac", "-ar", "44100", "-t", f"{duree + 1:.2f}", sortie)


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
    monter(script["scenes"], "travail/voix.wav", f"site/{nom}")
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
