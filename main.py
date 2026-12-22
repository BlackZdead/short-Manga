"""Shorts "histoire + choix moral" en manga noir et blanc.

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
TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "")
VIDEOS_PER_RUN = int(os.environ.get("VIDEOS_PER_RUN", "3"))
VOICE = os.environ.get("TTS_VOICE", "fr-FR-HenriNeural")
LANGUAGE = os.environ.get("LANGUAGE", "français")
FOOTER = os.environ.get("FOOTER_TEXT", "A ou B ? Dis-le en commentaire")

W, H = 1080, 1920
FPS = 30
SUB_H = 420
SUB_Y = 1300
OUT = Path("output")
HISTORY = Path("history.json")

STYLE = (
    "black and white manga panel, dark fantasy seinen style, heavy ink hatching, "
    "high contrast, dramatic shadows, detailed linework, gritty atmosphere, "
    "monochrome, no color, no text, no speech bubbles, vertical composition"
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
avec un dilemme moral à la fin.
Langue : __LANG__.
Univers imposé : __SETTING__
Forme du récit imposée : __STRUCTURE__
Nature du dilemme final : __MORAL__
Histoires déjà faites (ne pas répéter, ni les thèmes ni les titres) : __HISTORY__

Règles :
- Personnages, lieux et objets 100 % originaux. Ne cite aucune œuvre, marque ou personnage existant.
- Exactement 6 scènes. Narration de 20 à 30 mots par scène, phrases courtes, ton sombre et immersif.
- Première phrase = accroche forte. La noirceur vient des choix et des conséquences, pas de gore gratuit.
- La dernière scène pose le dilemme moral à voix haute, sans bonne réponse évidente.
- Pas de contenu sexuel.

Réponds uniquement avec ce JSON :
{
  "title": "titre court et intrigant",
  "character_sheet": "description visuelle EN ANGLAIS des personnages principaux (âge, visage, cheveux, vêtements, signe distinctif), réutilisée à l'identique pour garder le même look",
  "scenes": [
    {"narration": "texte lu à voix haute", "image_prompt": "description visuelle EN ANGLAIS de la case (cadrage, action, décor)"}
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
def ask_llm(prompt):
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
                    time.sleep(20 * (attempt + 1))
                    continue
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


def story_is_valid(s):
    try:
        return (
            len(s["scenes"]) >= 4
            and all(sc["narration"] and sc["image_prompt"] for sc in s["scenes"])
            and s["character_sheet"]
            and s["title"]
            and s["dilemma"]["question"]
            and s["dilemma"]["option_a"]
            and s["dilemma"]["option_b"]
        )
    except (KeyError, TypeError):
        return False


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
            return story
    raise RuntimeError("Le LLM n'a pas renvoyé un scénario valide.")


# --------------------------------------------------------------------------
# 2. Images (noir et blanc forcé)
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


def to_manga_bw(src, dst):
    img = Image.open(src).convert("L")
    img = ImageOps.autocontrast(img, cutoff=2)
    img = ImageOps.fit(img, (W, H), Image.LANCZOS)
    img.convert("RGB").save(dst)


# --------------------------------------------------------------------------
# 3. Voix et sous-titres
# --------------------------------------------------------------------------
async def tts(text, path):
    await edge_tts.Communicate(text, VOICE, rate="-5%").save(str(path))


def audio_duration(path):
    out = subprocess.check_output(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", str(path)]
    )
    return float(out)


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
        chunks.append(" ".join(cur))
    return chunks


def subtitle_png(text, path):
    size = 66
    font = load_font(size)
    img = Image.new("RGBA", (W, SUB_H), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    lines = wrap(d, text, font, W - 140)
    block = len(lines) * (size + 14)
    draw_lines(d, lines, font, size, max(0, (SUB_H - block) // 2))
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
def build_clip(img, audio, overlays, total, out, idx):
    """overlays : liste de (png, début, fin, y). Zoom lent alterné entrant / sortant."""
    frames = int(total * FPS) + 1
    z = "min(1+0.0007*on,1.3)" if idx % 2 == 0 else "max(1.3-0.0007*on,1)"
    parts = [
        f"[0:v]scale=1620:2880,zoompan=z='{z}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'"
        f":d={frames}:s={W}x{H}:fps={FPS}[v0]"
    ]
    for k, (_, a, b, y) in enumerate(overlays):
        parts.append(f"[v{k}][{k + 1}:v]overlay=x=0:y={y}:enable='between(t,{a:.2f},{b:.2f})'[v{k + 1}]")
    parts.append(f"[v{len(overlays)}]format=yuv420p[vout]")

    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-i", str(img)]
    for png, *_ in overlays:
        cmd += ["-i", str(png)]
    cmd += ["-i", str(audio)]
    cmd += [
        "-filter_complex", ";".join(parts),
        "-map", "[vout]", "-map", f"{len(overlays) + 1}:a",
        "-af", "apad", "-t", f"{total:.2f}",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-pix_fmt", "yuv420p", "-r", str(FPS),
        "-c:a", "aac", "-b:a", "160k", "-ar", "44100", "-ac", "2",
        str(out),
    ]
    subprocess.run(cmd, check=True)


def render(story, work, final, seed):
    work.mkdir(parents=True, exist_ok=True)
    sheet = story["character_sheet"]
    scenes = story["scenes"]
    clips = []
    seen_images = set()
    for i, sc in enumerate(scenes):
        last = i == len(scenes) - 1
        print(f"  scène {i + 1}/{len(scenes)}")
        raw, img = work / f"raw_{i}.jpg", work / f"img_{i}.png"
        # La scène passe en premier : si le service coupe un prompt trop long, c'est le style qui saute.
        prompt = f"{sc['image_prompt']}. Characters: {sheet}. {STYLE}"
        for tries in range(3):
            make_image(prompt, seed + i + tries * 1000, raw)
            digest = hashlib.md5(raw.read_bytes()).hexdigest()
            if digest not in seen_images:
                break
            print("  image identique à une précédente, nouvel essai", file=sys.stderr)
        else:
            raise RuntimeError(
                "Le service d'images renvoie toujours la même image (image d'erreur ou de limite ?). "
                "Regarde le fichier output/work_*/raw_0.jpg dans l'artifact."
            )
        seen_images.add(digest)
        to_manga_bw(raw, img)

        audio = work / f"voice_{i}.mp3"
        asyncio.run(tts(sc["narration"], audio))
        dur = audio_duration(audio)
        total = dur + (5.0 if last else 0.5)

        overlays = []
        chunks = chunk_text(sc["narration"])
        weights = [len(c) for c in chunks]
        t = 0.0
        for j, c in enumerate(chunks):
            start = t
            t += dur * weights[j] / sum(weights)
            end = t if j < len(chunks) - 1 else dur + 0.4
            png = work / f"sub_{i}_{j}.png"
            subtitle_png(c, png)
            overlays.append((png, start, end, SUB_Y))
        if last:
            png = work / "endcard.png"
            endcard_png(story["dilemma"], png)
            overlays.append((png, dur + 0.5, total, 0))

        clip = work / f"clip_{i}.mp4"
        build_clip(img, audio, overlays, total, clip, i)
        clips.append(clip)
        time.sleep(2)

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
