# Shorts "histoire + choix moral" (manga en couleur)

Chaque jour, GitHub Actions génère 3 shorts verticaux : histoire dark fantasy originale,
images manga en couleur, plusieurs personnages avec chacun sa voix, sous-titres, animation « motion comic », puis un dilemme moral A / B en fin de vidéo.
Les vidéos arrivent sur ton Telegram, tu les regardes et tu publies toi-même.

## Mise en place

1. **Crée un dépôt GitHub** (public = Actions illimité, privé = quota gratuit mensuel).
2. **Ajoute les fichiers** :
   - `main.py` et `requirements.txt` à la racine
   - `daily.yml` dans le dossier `.github/workflows/` (à créer)
3. **Clé Gemini** : https://aistudio.google.com/apikey (palier gratuit).
4. **Bot Telegram** :
   - Écris à `@BotFather`, commande `/newbot`, récupère le token.
   - Envoie un message à ton nouveau bot, puis ouvre
     `https://api.telegram.org/bot<TOKEN>/getUpdates` et note le nombre après `"chat":{"id":`.
5. **Secrets** : dans le dépôt, Settings > Secrets and variables > Actions > New repository secret :
   - `GEMINI_API_KEY`
   - `POLLINATIONS_API_KEY` (clé gratuite sur enter.pollinations.ai, nécessaire pour les images)
   - `TELEGRAM_BOT_TOKEN`
   - `TELEGRAM_CHAT_ID`
6. **Test** : onglet Actions > "Shorts quotidiens" > Run workflow. Compte 15 à 40 minutes.

## Réglages (variables d'environnement, à ajouter dans `env:` du workflow)

| Variable | Défaut | Rôle |
|---|---|---|
| `VIDEOS_PER_RUN` | `3` | nombre de shorts par exécution |
| `LANGUAGE` | `français` | langue des histoires |
| `TTS_VOICE` | `fr-FR-HenriNeural` | voix du narrateur (liste : `edge-tts --list-voices`) |
| `VOICES_MALE` / `VOICES_FEMALE` / `VOICES_CHILD` | voix françaises variées | voix des personnages selon leur genre (séparées par des virgules) |
| `GEMINI_MODEL` | `gemini-3.8-flash,gemini-3.5-flash-lite,gemini-3.1-flash-lite` | modèles Gemini essayés dans l'ordre (séparés par des virgules) |
| `FOOTER_TEXT` | `A ou B ? Dis-le en commentaire` | texte de fin |

Pour passer en anglais : `LANGUAGE=anglais`, `TTS_VOICE=en-US-GuyNeural`, `FOOTER_TEXT="A or B? Tell me in the comments"`.

## IA de secours quand Gemini n'a plus de quota

Le script essaie les IA dans cet ordre : **Gemini**, puis **LLM**, puis **LLM2**. Dès qu'une échoue
(quota épuisé, modèle introuvable, panne), il passe à la suivante. Chacune est facultative.
Dans le dépôt : Settings > Secrets and variables > Actions.
- Onglet **Secrets** : `LLM_API_KEY` (et `LLM2_API_KEY` pour une deuxième IA de secours).
- Onglet **Variables** : `LLM_BASE_URL` et `LLM_MODEL` (et `LLM2_BASE_URL`, `LLM2_MODEL`).

Tout service « compatible OpenAI » convient. Adresses : Groq `https://api.groq.com/openai/v1`,
Mistral `https://api.mistral.ai/v1`, OpenRouter `https://openrouter.ai/api/v1`. Le nom du modèle se choisit
sur le site du service ; en cas d'erreur, le journal du run liste les modèles disponibles.

## Animation

Chaque scène utilise 2 images avec un fondu entre elles (`IMAGES_PER_SCENE=2`, mettre `1` pour n'en utiliser qu'une
et consommer moitié moins d'images), plus zoom, travelling, tremblement, grain et flash selon l'ambiance.

## Qualité et monétisation

- Les univers, formes de récit et dilemmes sont tirés au hasard et `history.json` évite les répétitions.
  Pour garder une chaîne monétisable, **regarde chaque vidéo avant de publier** et jette celles qui sont faibles.
- Ajoute ta touche : titre accrocheur, première phrase, réponse à des commentaires, épisodes "suite" selon le vote.
- Personnages et univers sont originaux : ne mets jamais de noms ou de personnages d'œuvres existantes dans les prompts.

## Ce qui est gratuit, et jusqu'où

- **GitHub Actions** : illimité en dépôt public. En privé, environ 2 000 min/mois (calcul sur la base de 12 $ offerts).
  Un run de 3 shorts dure 20 à 40 min, donc ~600 à 1 200 min/mois : ça passe, mais sans grande marge.
- **Gemini** : palier gratuit limité par projet (requêtes/minute et par jour). 3 scénarios par jour restent très en dessous.
  Les chiffres exacts sont dans Google AI Studio et peuvent changer sans préavis.
- **Pollinations** : sans clé, environ 1 image toutes les 15 s, avec filigrane possible, sans garantie de disponibilité.
  Le script attend 16 s entre deux images (donc ~5 min d'attente par short). Une clé gratuite (auth.pollinations.ai) lève ces limites.
- **edge-tts, FFmpeg, Telegram** : gratuits, sans clé pour les deux premiers.

## Si quelque chose casse

- **Images** : le service gratuit Pollinations peut ralentir ou changer. La fonction `make_image` est le seul endroit à adapter.
- **Gemini** : le script essaie plusieurs modèles. Si tous échouent (404), regarde la liste actuelle sur ai.google.dev/gemini-api/docs/models et mets les noms dans `GEMINI_MODEL`.
- **Vidéos de plus de 50 Mo** : Telegram les refuserait. Baisse la qualité en passant `-crf 23` à `-crf 28` dans `build_clip`.
