"""Shorts "histoire + choix moral" en manga couleur.

Pipeline : Gemini (scénario) -> Pollinations (images) -> edge-tts (voix)
           -> FFmpeg (montage vertical 9:16) -> Telegram (envoi).
"""
import asyncio
import hashlib
import json
import os
import random
import re
import subprocess
import sys
import time
import urllib.parse
from pathlib import Path

import edge_tts
import requests
from PIL import Image, ImageDraw, ImageFont, ImageOps

# --------------------------------------------------------------------------
# Configuration (tout se change par variables d'environnement)
# --------------------------------------------------------------------------
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "")
# Plusieurs modèles séparés par des virgules : le script passe au suivant si l'un est introuvable (404)
# ou si son quota gratuit est épuisé (429).
GEMINI_MODELS = [
    m.strip()
    for m in os.environ.get(
        "GEMINI_MODEL", "gemini-3.8-flash,gemini-3.5-flash-lite,gemini-3.1-flash-lite"
    ).split(",")
    if m.strip()
]
POLLINATIONS_API_KEY = os.environ.get("POLLINATIONS_API_KEY", "")
# Autre fournisseur que Gemini (tout service « compatible OpenAI » : Groq, Mistral, OpenRouter...).
# Chaque service est essayé à son tour si le précédent échoue ou n'a plus de quota.
# Ordre d'essai : Gemini, puis LLM_*, puis LLM2_* (si leurs clés sont renseignées).
IMAGES_PER_SCENE = max(1, min(2, int(os.environ.get("IMAGES_PER_SCENE", "2"))))
TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "")
VIDEOS_PER_RUN = int(os.environ.get("VIDEOS_PER_RUN", "3"))
VOICE = os.environ.get("TTS_VOICE", "fr-FR-HenriNeural")  # voix du narrateur


def _pool(name, default):
    return [v.strip() for v in os.environ.get(name, default).split(",") if v.strip()]


# Voix attribuées aux personnages selon leur genre (listes séparées par des virgules).
VOICES_M = _pool("VOICES_MALE", "fr-BE-GerardNeural,fr-FR-RemyMultilingualNeural")
VOICES_F = _pool("VOICES_FEMALE", "fr-FR-DeniseNeural,fr-FR-VivienneMultilingualNeural,fr-BE-CharlineNeural")
VOICES_C = _pool("VOICES_CHILD", "fr-FR-EloiseNeural")
NARRATOR = "Narrateur"
SHOT_NEXT = {"wide": "full", "full": "medium", "medium": "low", "low": "full", "closeup": "medium"}
SHOTS = {
    "wide": "extreme wide establishing shot, vast dramatic environment, small figures in the scene, full background visible",
    "full": "full body shot, dynamic action pose, whole bodies visible from head to feet, detailed background, motion",
    "medium": "medium shot, characters visible from the waist up, expressive pose, environment visible behind",
    "low": "dramatic low angle shot looking up at the character, full figure, towering composition",
    "closeup": "close-up on the face, intense emotion",
}
GAP = 0.3  # silence entre deux répliques (secondes)
LANGUAGE = os.environ.get("LANGUAGE", "français")
FOOTER = os.environ.get("FOOTER_TEXT", "A ou B ? Dis-le en commentaire")

W, H = 1080, 1920
FPS = 30
SUB_H = 420
SUB_Y = 1300
OUT = Path("output")
HISTORY = Path("history.json")

STYLE = (
    "dark fantasy seinen manga illustration, rich saturated colors, dramatic cinematic lighting, "
    "heavy ink linework and hatching, detailed, gritty atmosphere, no text, no speech bubbles, "
    "vertical composition"
)

# Axes de variété : chaque short tire un univers, une forme de récit et un dilemme différents.
SETTINGS = [
    "une forteresse de montagne assiégée en plein hiver",
    "un village de pêcheurs maudit au bord d'une mer noire",
    "une cité marchande corrompue bâtie sur d'anciens ossuaires",
    "une forêt où chaque arbre cache un serment brisé",
    "un monastère isolé qui garde un secret interdit",
    "un champ de bataille deux jours après la défaite",
    "une mine abandonnée d'où montent des murmures",
    "un royaume rongé par une peste étrange",
    "un cirque itinérant qui ne dort jamais deux nuits au même endroit",
    "un port de contrebandiers où la brume ne se lève jamais",
]
STRUCTURES = [
    "récit linéaire en tension croissante, avec une chute au dernier moment",
    "récit raconté après coup par un témoin peu fiable",
    "récit à deux époques qui se rejoignent dans la dernière scène",
    "récit centré sur un objet maudit qui change de mains",
    "récit à la première personne, comme une confession",
    "récit où un ennemi supplie le héros de l'épargner",
    "récit où le héros découvre que le 'méchant' avait peut-être raison",
]
MORALS = [
    "sacrifier une personne pour en sauver plusieurs",
    "pardonner ou se venger",
    "dire une vérité cruelle ou un mensonge qui apaise",
    "loyauté envers un ami ou devoir envers son peuple",
    "voler pour survivre ou rester honnête",
    "protéger un secret ou sauver un innocent",
]

PROMPT = """Tu es scénariste de shorts verticaux (environ 50 secondes) : des histoires de dark fantasy \
avec plusieurs personnages qui se parlent, et un dilemme moral à la fin.
Langue : __LANG__.
Univers imposé : __SETTING__
Forme du récit imposée : __STRUCTURE__
Nature du dilemme final : __MORAL__
Histoires déjà faites (ne pas répéter, ni les thèmes ni les titres) : __HISTORY__

Règles :
- Personnages, lieux et objets 100 % originaux. Ne cite aucune œuvre, marque ou personnage existant.
- 2 à 4 personnages nommés (noms originaux, courts, faciles à prononcer) qui se parlent. Le narrateur s'appelle exactement "Narrateur".
- Exactement 6 scènes. Chaque scène a 2 à 4 répliques courtes, 25 à 35 mots en tout. Une seule personne parle par réplique.
- Les répliques sont lues à voix haute : pas de didascalies, pas de guillemets, pas de nom du personnage dans le texte.
- Première réplique = accroche forte. La noirceur vient des choix et des conséquences, pas de gore gratuit.
- La dernière scène pose le dilemme moral, sans bonne réponse évidente.
- "mood" de la scène : "calm", "tense" ou "action" (sert à animer l'image).
- "shot" de la scène (cadrage de l'image) : "wide" (plan large, décor immense), "full" (personnages en pied en pleine action),
  "medium" (plan moyen), "low" (contre-plongée dramatique) ou "closeup" (visage). Varie les cadrages : au plus 1 "closeup" dans
  toute l'histoire, jamais deux plans identiques d'affilée, au moins 2 "wide" et 2 "full".
- "image_prompt" décrit l'ACTION et le DÉCOR (lieu, lumière, gestes, mouvement), pas seulement des visages.
- "image_prompt_2" montre la MÊME scène quelques secondes plus tard : l'action a avancé (autre geste, autre expression).
- Pas de contenu sexuel.

Réponds uniquement avec ce JSON :
{
  "title": "titre court et intrigant",
  "characters": [
    {"name": "Prénom", "gender": "m ou f ou child", "look": "description visuelle EN ANGLAIS (âge, visage, cheveux, vêtements, signe distinctif), toujours identique"}
  ],
  "scenes": [
    {
      "mood": "calm",
      "shot": "wide",
      "image_prompt": "description visuelle EN ANGLAIS de la case (cadrage, action, décor), sans nom de personnage",
      "image_prompt_2": "la même scène un instant plus tard, EN ANGLAIS, sans nom de personnage",
      "present": ["Prénom"],
      "lines": [{"speaker": "Narrateur ou Prénom", "text": "texte lu à voix haute"}]
    }
  ],
  "dilemma": {"question": "question finale courte", "option_a": "choix A court", "option_b": "choix B court"},
  "description": "description courte pour la vidéo",
  "hashtags": ["#shorts", "#histoire"]
}"""

FONT_CANDIDATES = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/dejavu/DejaVuSans-Bold.ttf",
    "DejaVuSans-Bold.ttf",
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    "arialbd.ttf",
]


# --------------------------------------------------------------------------
# 1. Scénario (LLM)
# --------------------------------------------------------------------------
def ask_gemini(prompt):
    body = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 1.1, "responseMimeType": "application/json"},
    }
    errors = []
    for model in GEMINI_MODELS:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        for attempt in range(3):
            try:
                r = requests.post(url, headers={"x-goog-api-key": GEMINI_API_KEY}, json=body, timeout=120)
                if r.status_code == 404:
                    errors.append(f"{model} : introuvable (404)")
                    break  # modèle suivant
                if r.status_code == 429:
                    errors.append(f"{model} : quota atteint (429)")
                    break  # modèle suivant, puis autre fournisseur
                if not r.ok:
                    errors.append(f"{model} : erreur {r.status_code} {r.text[:300]}")
                    break
                text = r.json()["candidates"][0]["content"]["parts"][0]["text"]
                data = json.loads(text)
                print(f"  modèle utilisé : {model}")
                return data[0] if isinstance(data, list) else data
            except Exception as e:  # noqa: BLE001
                errors.append(f"{model} : {e}")
                time.sleep(5 * (attempt + 1))
    raise RuntimeError("Gemini a échoué : " + " | ".join(errors[-6:]))


def parse_json(text):
    text = text.strip()
    m = re.search(r"\{.*\}", text, re.S)
    return json.loads(m.group(0) if m else text)


def ask_openai_compatible(prompt, base, key, model):
    url = f"{base}/chat/completions"
    headers = {"Authorization": f"Bearer {key}"}
    errors = []
    for json_mode in (True, False):  # certains services refusent le mode JSON : on réessaie sans
        body = {"model": model, "messages": [{"role": "user", "content": prompt}], "temperature": 1.0}
        if json_mode:
            body["response_format"] = {"type": "json_object"}
        for attempt in range(2):
            try:
                r = requests.post(url, headers=headers, json=body, timeout=180)
                if r.status_code == 429:
                    errors.append("quota atteint (429)")
                    time.sleep(20)
                    continue
                if not r.ok:
                    errors.append(f"erreur {r.status_code} {r.text[:300]}")
                    break
                data = parse_json(r.json()["choices"][0]["message"]["content"])
                print(f"  modèle utilisé : {model}")
                return data[0] if isinstance(data, list) else data
            except Exception as e:  # noqa: BLE001
                errors.append(str(e))
                time.sleep(5)
    try:  # aide au diagnostic : liste des modèles proposés par le service
        ids = [m["id"] for m in requests.get(f"{base}/models", headers=headers, timeout=30).json()["data"]]
        errors.append("modèles disponibles : " + ", ".join(ids[:40]))
    except Exception:  # noqa: BLE001
        pass
    raise RuntimeError(" | ".join(errors[-5:]))


def llm_providers():
    """Liste ordonnée des IA à essayer : Gemini, puis LLM_*, puis LLM2_*."""
    providers = []
    if GEMINI_API_KEY:
        providers.append(("Gemini", ask_gemini))
    for tag in ("LLM", "LLM2"):
        base = os.environ.get(f"{tag}_BASE_URL", "").strip().rstrip("/")
        key = os.environ.get(f"{tag}_API_KEY", "").strip()
        model = os.environ.get(f"{tag}_MODEL", "").strip()
        if base and key and model:
            providers.append(
                (f"{tag} ({model})", lambda p, b=base, k=key, m=model: ask_openai_compatible(p, b, k, m))
            )
    return providers


def ask_llm(prompt):
    providers = llm_providers()
    if not providers:
        raise RuntimeError("Aucune IA configurée : ajoute GEMINI_API_KEY ou LLM_API_KEY, LLM_BASE_URL et LLM_MODEL.")
    errors = []
    for name, fn in providers:
        try:
            return fn(prompt)
        except Exception as e:  # noqa: BLE001
            print(f"  {name} indisponible, on passe à la suivante : {str(e)[:200]}", file=sys.stderr)
            errors.append(f"{name} : {str(e)[:200]}")
    raise RuntimeError("Aucune IA n'a répondu : " + " || ".join(errors))


def story_is_valid(s):
    try:
        return (
            len(s["scenes"]) >= 4
            and len(s["characters"]) >= 1
            and all(c["name"] and c["look"] for c in s["characters"])
            and all(
                sc["image_prompt"] and sc["lines"] and all(ln["speaker"] and ln["text"] for ln in sc["lines"])
                for sc in s["scenes"]
            )
            and s["title"]
            and s["dilemma"]["question"]
            and s["dilemma"]["option_a"]
            and s["dilemma"]["option_b"]
        )
    except (KeyError, TypeError):
        return False


def normalize_story(story):
    chars, seen = [], set()
    for c in story["characters"]:
        name = str(c["name"]).strip()
        if not name or name.lower() in ("narrateur", "narrator") or name in seen:
            continue
        seen.add(name)
        chars.append({"name": name, "gender": str(c.get("gender", "m")).strip().lower(), "look": c["look"]})
    story["characters"] = chars
    lookup = {c["name"].lower(): c["name"] for c in chars}
    for sc in story["scenes"]:
        for ln in sc["lines"]:
            ln["speaker"] = lookup.get(str(ln["speaker"]).strip().lower(), NARRATOR)
            ln["text"] = str(ln["text"]).strip()
        sc["present"] = [lookup[str(p).strip().lower()] for p in sc.get("present", []) if str(p).strip().lower() in lookup]
        sc["mood"] = sc.get("mood") if sc.get("mood") in ("calm", "tense", "action") else "calm"
        sc["shot"] = sc.get("shot") if sc.get("shot") in SHOTS else "medium"
        sc["image_prompt_2"] = str(sc.get("image_prompt_2") or sc["image_prompt"]).strip()
    return story


def assign_voices(story):
    """Un narrateur + une voix par personnage (voix et hauteur variées pour les distinguer)."""
    voices = {NARRATOR: (VOICE, "-5%", "+0Hz")}
    pools = {"m": VOICES_M, "f": VOICES_F, "child": VOICES_C}
    used = {"m": 0, "f": 0, "child": 0}
    for c in story["characters"]:
        g = c["gender"] if c["gender"] in pools else "m"
        pool = pools[g]
        k = used[g]
        used[g] += 1
        pitch = ["+0Hz", "-8Hz", "+8Hz"][(k // len(pool)) % 3]
        voices[c["name"]] = (pool[k % len(pool)], "+0%", pitch)
    return voices


def generate_story(history, setting, structure, moral):
    prompt = (
        PROMPT.replace("__LANG__", LANGUAGE)
        .replace("__SETTING__", setting)
        .replace("__STRUCTURE__", structure)
        .replace("__MORAL__", moral)
        .replace("__HISTORY__", "; ".join(history[-30:]) or "aucune")
    )
    for _ in range(3):
        story = ask_llm(prompt)
        if story_is_valid(story):
            return normalize_story(story)
    raise RuntimeError("Le LLM n'a pas renvoyé un scénario valide.")


# --------------------------------------------------------------------------
# 2. Images (couleur)
# --------------------------------------------------------------------------
_last_image_call = 0.0


def make_image(prompt, seed, path):
    global _last_image_call
    params = {"width": 768, "height": 1344, "seed": seed, "model": "flux"}
    if POLLINATIONS_API_KEY:
        url = "https://gen.pollinations.ai/image/" + urllib.parse.quote(prompt)
        params["key"] = POLLINATIONS_API_KEY
        pause = 2
    else:
        # Ancien accès sans clé : limité (~1 requête / 15 s) et peut répondre 402.
        url = "https://image.pollinations.ai/prompt/" + urllib.parse.quote(prompt)
        params["nologo"] = "true"
        pause = 16
    for attempt in range(5):
        wait = pause - (time.time() - _last_image_call)
        if wait > 0:
            time.sleep(wait)
        _last_image_call = time.time()
        try:
            r = requests.get(url, params=params, timeout=180)
            if r.status_code == 200 and r.headers.get("content-type", "").startswith("image"):
                path.write_bytes(r.content)
                return
            msg = f"statut {r.status_code} {r.text[:200]!r}"
            if r.status_code in (401, 402, 403):
                raise RuntimeError(
                    f"Pollinations refuse la requête ({msg}). Crée une clé gratuite sur "
                    "enter.pollinations.ai et ajoute-la dans le secret POLLINATIONS_API_KEY."
                )
            print(f"  image : {msg}, nouvel essai", file=sys.stderr)
        except requests.RequestException as e:
            print(f"  image : {e}, nouvel essai", file=sys.stderr)
        time.sleep(10 * (attempt + 1))
    raise RuntimeError("Impossible de générer l'image.")


def prepare_image(src, dst):
    img = Image.open(src).convert("RGB")
    img = ImageOps.autocontrast(img, cutoff=1)
    img = ImageOps.fit(img, (W, H), Image.LANCZOS)
    img.save(dst)


# --------------------------------------------------------------------------
# 3. Voix et sous-titres
# --------------------------------------------------------------------------
async def tts(text, path, voice=None, rate="-5%", pitch="+0Hz"):
    await edge_tts.Communicate(text, voice or VOICE, rate=rate, pitch=pitch).save(str(path))


def audio_duration(path):
    out = subprocess.check_output(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", str(path)]
    )
    return float(out)


def build_scene_audio(lines, voices, work, i):
    """Une réplique = un fichier voix. Renvoie (audio de la scène, [(début, fin) par réplique], durée)."""
    sil = work / "silence.mp3"
    if not sil.exists():
        subprocess.run(
            ["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "anullsrc=r=24000:cl=mono",
             "-t", str(GAP), "-c:a", "libmp3lame", str(sil)],
            check=True,
        )
    files, timings, t = [], [], 0.0
    for j, ln in enumerate(lines):
        f = work / f"v_{i}_{j}.mp3"
        voice, rate, pitch = voices.get(ln["speaker"], voices[NARRATOR])
        try:
            asyncio.run(tts(ln["text"], f, voice, rate, pitch))
        except Exception as e:  # noqa: BLE001
            print(f"  voix {voice} indisponible ({e}), voix du narrateur utilisée", file=sys.stderr)
            asyncio.run(tts(ln["text"], f, VOICE, "-5%", "+0Hz"))
        d = audio_duration(f)
        timings.append((t, t + d))
        t += d + GAP
        files += [f, sil]
    out = work / f"voice_{i}.mp3"
    cmd = ["ffmpeg", "-y", "-loglevel", "error"]
    for f in files:
        cmd += ["-i", str(f)]
    chain = "".join(f"[{k}:a]aresample=44100,aformat=channel_layouts=stereo[a{k}];" for k in range(len(files)))
    chain += "".join(f"[a{k}]" for k in range(len(files))) + f"concat=n={len(files)}:v=0:a=1[out]"
    cmd += ["-filter_complex", chain, "-map", "[out]", "-c:a", "libmp3lame", "-b:a", "128k", str(out)]
    subprocess.run(cmd, check=True)
    return out, timings, audio_duration(out)


def load_font(size):
    for p in FONT_CANDIDATES:
        try:
            return ImageFont.truetype(p, size)
        except OSError:
            continue
    return ImageFont.load_default(size)


def wrap(draw, text, font, max_w):
    lines, cur = [], ""
    for word in text.split():
        trial = (cur + " " + word).strip()
        if draw.textlength(trial, font=font) <= max_w:
            cur = trial
        else:
            if cur:
                lines.append(cur)
            cur = word
    if cur:
        lines.append(cur)
    return lines


def draw_lines(d, lines, font, size, y, fill="white", stroke=6, gap=14):
    for line in lines:
        tw = d.textlength(line, font=font)
        d.text(((W - tw) / 2, y), line, font=font, fill=fill, stroke_width=stroke, stroke_fill="black")
        y += size + gap
    return y


def chunk_text(text, max_words=7):
    chunks, cur = [], []
    for w in text.split():
        cur.append(w)
        if len(cur) >= max_words or (re.search(r"[.!?…:;,]$", w) and len(cur) >= 3):
            chunks.append(" ".join(cur))
            cur = []
    if cur:
        if len(cur) == 1 and chunks:  # un mot isolé est rattaché au morceau précédent
            chunks[-1] += " " + cur[0]
        else:
            chunks.append(" ".join(cur))
    return chunks


def subtitle_png(text, path, speaker=None):
    size = 66
    font = load_font(size)
    img = Image.new("RGBA", (W, SUB_H), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    lines = wrap(d, text, font, W - 140)
    label_h = 62 if speaker else 0
    block = label_h + len(lines) * (size + 14)
    y = max(0, (SUB_H - block) // 2)
    if speaker:
        draw_lines(d, [speaker.upper()], load_font(44), 44, y, fill="#cccccc", stroke=5)
        y += label_h
    draw_lines(d, lines, font, size, y)
    img.save(path)


def endcard_png(dilemma, path):
    img = Image.new("RGBA", (W, H), (0, 0, 0, 185))
    d = ImageDraw.Draw(img)
    fq, fo, ff = load_font(72), load_font(62), load_font(54)
    y = 330
    y = draw_lines(d, wrap(d, dilemma["question"], fq, W - 160), fq, 72, y) + 60
    for tag, opt in (("A", dilemma["option_a"]), ("B", dilemma["option_b"])):
        lines = wrap(d, f"{tag} : {opt}", fo, W - 240)
        h = len(lines) * (62 + 14) + 60
        d.rounded_rectangle([70, y, W - 70, y + h], radius=24, outline="white", width=5, fill=(0, 0, 0, 200))
        draw_lines(d, lines, fo, 62, y + 30)
        y += h + 50
    draw_lines(d, wrap(d, FOOTER, ff, W - 160), ff, 54, y + 30)
    img.save(path)


# --------------------------------------------------------------------------
# 4. Montage
# --------------------------------------------------------------------------
def build_clip(imgs, audio, overlays, total, out, idx, mood="calm"):
    """imgs : 1 ou 2 images. Avec 2 images, fondu entre elles au milieu de la scène.
    Effet « motion comic » : zoom alterné, travelling, tremblement selon l'ambiance, grain,
    vignettage, fondu d'entrée (flash blanc pour l'action)."""
    n = len(imgs)
    amp = {"calm": 0, "tense": 6, "action": 14}.get(mood, 0)
    rate = {"calm": 0.0007, "tense": 0.0009, "action": 0.0012}.get(mood, 0.0007)
    base = 1.12  # marge de cadrage pour pouvoir déplacer la caméra
    xf = 0.5

    def motion(k, length, label):
        frames = int(length * FPS) + 1
        j = idx + k
        z = f"min({base}+{rate}*on,1.4)" if j % 2 == 0 else f"max(1.4-{rate}*on,{base})"
        drift = 0.5 if j % 3 == 0 else -0.5  # travelling latéral lent
        sx = f"+{amp}*sin(on*1.9)" if amp else f"+{drift}*(on-{frames // 2})"
        sy = f"+{amp}*cos(on*2.3)" if amp else ""
        return (
            f"[{k}:v]scale=1620:2880,zoompan=z='{z}':x='iw/2-(iw/zoom/2){sx}':y='ih/2-(ih/zoom/2){sy}'"
            f":d={frames}:s={W}x{H}:fps={FPS},noise=alls=12:allf=t,vignette=PI/5[{label}]"
        )

    if n == 1:
        parts = [motion(0, total, "v0")]
    else:
        half = total / 2 + xf / 2
        trans = {"calm": "fade", "tense": "dissolve", "action": "wipeleft"}.get(mood, "fade")
        parts = [
            motion(0, half, "m0"),
            motion(1, half, "m1"),
            f"[m0][m1]xfade=transition={trans}:duration={xf}:offset={half - xf:.2f}[v0]",
        ]
    for k, (_, a, b, y) in enumerate(overlays):
        parts.append(f"[v{k}][{n + k}:v]overlay=x=0:y={y}:enable='between(t,{a:.2f},{b:.2f})'[v{k + 1}]")
    color, dur_in = ("white", 0.12) if mood == "action" else ("black", 0.25)
    parts.append(
        f"[v{len(overlays)}]fade=t=in:st=0:d={dur_in}:color={color},"
        f"fade=t=out:st={max(total - 0.25, 0):.2f}:d=0.25,format=yuv420p[vout]"
    )

    cmd = ["ffmpeg", "-y", "-loglevel", "error"]
    for im in imgs:
        cmd += ["-i", str(im)]
    for png, *_ in overlays:
        cmd += ["-i", str(png)]
    cmd += ["-i", str(audio)]
    cmd += [
        "-filter_complex", ";".join(parts),
        "-map", "[vout]", "-map", f"{n + len(overlays)}:a",
        "-af", "apad", "-t", f"{total:.2f}",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-pix_fmt", "yuv420p", "-r", str(FPS),
        "-c:a", "aac", "-b:a", "160k", "-ar", "44100", "-ac", "2",
        str(out),
    ]
    subprocess.run(cmd, check=True)


def gen_image(prompt, seed, work, name, seen):
    """Génère une image, refuse un doublon exact, la prépare pour la vidéo."""
    raw, img = work / f"raw_{name}.jpg", work / f"img_{name}.png"
    for tries in range(3):
        make_image(prompt, seed + tries * 1000, raw)
        digest = hashlib.md5(raw.read_bytes()).hexdigest()
        if digest not in seen:
            break
        print("  image identique à une précédente, nouvel essai", file=sys.stderr)
    else:
        raise RuntimeError(
            "Le service d'images renvoie toujours la même image (image d'erreur ou de limite ?). "
            "Regarde le fichier output/work_*/raw_0_0.jpg dans l'artifact."
        )
    seen.add(digest)
    prepare_image(raw, img)
    return img


def render(story, work, final, seed):
    work.mkdir(parents=True, exist_ok=True)
    voices = assign_voices(story)
    chars = {c["name"]: c for c in story["characters"]}
    scenes = story["scenes"]
    clips = []
    seen_images = set()
    for i, sc in enumerate(scenes):
        last = i == len(scenes) - 1
        print(f"  scène {i + 1}/{len(scenes)} ({sc['mood']}, plan {sc['shot']})")
        present = sc["present"] or sorted({ln["speaker"] for ln in sc["lines"] if ln["speaker"] in chars})
        looks = " and ".join(chars[n]["look"] for n in present if n in chars)
        imgs = []
        for n in range(IMAGES_PER_SCENE):
            shot = sc["shot"] if n == 0 else SHOT_NEXT[sc["shot"]]
            text = sc["image_prompt"] if n == 0 else sc["image_prompt_2"]
            # La scène passe en premier : si le service coupe un prompt trop long, c'est le style qui saute.
            chars_part = f" Characters: {looks}." if looks else ""
            prompt = f"{SHOTS[shot]}. {text}.{chars_part} {STYLE}"
            imgs.append(gen_image(prompt, seed + i + n * 50, work, f"{i}_{n}", seen_images))

        audio, timings, dur = build_scene_audio(sc["lines"], voices, work, i)
        total = dur + (5.0 if last else 0.2)

        overlays = []
        for j, (ln, (t0, t1)) in enumerate(zip(sc["lines"], timings)):
            chunks = chunk_text(ln["text"])
            weights = [len(c) for c in chunks]
            t = t0
            for k, c in enumerate(chunks):
                start = t
                t += (t1 - t0) * weights[k] / sum(weights)
                end = t if k < len(chunks) - 1 else t1 + 0.25
                png = work / f"sub_{i}_{j}_{k}.png"
                subtitle_png(c, png, None if ln["speaker"] == NARRATOR else ln["speaker"])
                overlays.append((png, start, end, SUB_Y))
        if last:
            png = work / "endcard.png"
            endcard_png(story["dilemma"], png)
            overlays.append((png, dur + 0.3, total, 0))

        clip = work / f"clip_{i}.mp4"
        build_clip(imgs, audio, overlays, total, clip, i, sc["mood"])
        clips.append(clip)

    lst = work / "list.txt"
    lst.write_text("".join(f"file '{c.name}'\n" for c in clips))
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", str(final)],
        check=True,
    )


# --------------------------------------------------------------------------
# 5. Envoi et historique
# --------------------------------------------------------------------------
def send_telegram(video, caption):
    if not (TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID):
        print("  Telegram non configuré : vidéo disponible dans les artifacts GitHub.")
        return
    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendVideo"
    with open(video, "rb") as f:
        r = requests.post(
            url,
            data={"chat_id": TELEGRAM_CHAT_ID, "caption": caption[:1000], "supports_streaming": "true"},
            files={"video": f},
            timeout=300,
        )
    r.raise_for_status()


def load_history():
    try:
        return json.loads(HISTORY.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []


def save_history(history):
    HISTORY.write_text(json.dumps(history[-60:], ensure_ascii=False, indent=1), encoding="utf-8")


def main():
    OUT.mkdir(exist_ok=True)
    history = load_history()
    n = VIDEOS_PER_RUN
    settings = random.sample(SETTINGS, min(n, len(SETTINGS)))
    structures = random.sample(STRUCTURES, min(n, len(STRUCTURES)))
    morals = random.sample(MORALS, min(n, len(MORALS)))

    made = 0
    for i in range(n):
        print(f"Short {i + 1}/{n}")
        try:
            story = generate_story(
                history, settings[i % len(settings)], structures[i % len(structures)], morals[i % len(morals)]
            )
            print(f"  « {story['title']} »")
            final = OUT / f"short_{i + 1}.mp4"
            render(story, OUT / f"work_{i + 1}", final, random.randint(1, 1_000_000))
            tags = " ".join(story.get("hashtags", []))
            send_telegram(final, f"{story['title']}\n\n{story.get('description', '')}\n\n{tags}")
            history.append(story["title"])
            save_history(history)
            made += 1
        except Exception as e:  # noqa: BLE001
            print(f"[!] Short {i + 1} échoué : {e}", file=sys.stderr)
    print(f"{made}/{n} shorts générés.")
    if made == 0:
        sys.exit(1)


if __name__ == "__main__":
    main()
