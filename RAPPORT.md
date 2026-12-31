# Rapport : système de Retrieval Augmented Generation

## 1. Objectif

Le système répond à des questions en langage naturel à partir d'un dossier de documents. Il cite ses sources et refuse de répondre quand l'information est absente. Il doit fonctionner sur des documents inconnus à l'avance : aucun réglage ne dépend d'un corpus particulier.

## 2. Architecture

1. **Indexation** : fichier → Markdown → chunks → embeddings → ChromaDB
2. **Question** : question → embedding → 5 extraits les plus proches → prompt → LLM → réponse citée

Chaque étape est une classe. `RagApplication` les assemble et accepte des composants injectés, ce qui permet de tester tout le système sans réseau.

## 3. Hypothèses

- Les documents sont en français ou en anglais, et les questions peuvent être posées dans l'autre langue.
- Les PDF contiennent du texte. L'OCR est prévu mais désactivé par défaut.
- La machine dispose de 8 Go de RAM, sans carte graphique.
- Un dossier correspond à un sujet, donc à une collection séparée. Les cas d'usage ne se mélangent pas.
- Les extraits transmis au LLM quittent la machine. Pour des documents confidentiels, il faut utiliser un LLM local en changeant `base_url`.

## 4. Choix techniques

### 4.1 Indexation (Q1)

**Chargement.** PyMuPDF4LLM convertit les PDF en Markdown. Une extraction en texte brut perdrait les titres et les tableaux, dont dépend le découpage.

**Découpage en deux temps.** `MarkdownHeaderTextSplitter` coupe d'abord aux titres, donc aux frontières d'idées. `RecursiveCharacterTextSplitter` recoupe ensuite les sections trop longues.

- *Taille de 1 000 caractères* : le modèle d'embeddings ignore ce qui dépasse 512 tokens. Cette taille laisse une marge.
- *Recouvrement de 150 caractères* : une phrase située à une coupure reste lisible dans l'un des deux chunks.
- *Titres répétés dans le chunk* : le passage « limité à 3 jours par semaine » n'est compréhensible qu'avec son titre « Télétravail ».
- *Pages réunies avant le découpage* : une section à cheval sur deux pages n'est pas coupée. Des repères temporaires permettent de retrouver les numéros de page.
- *Sections exclues* : les bibliographies et sommaires contiennent beaucoup de mots-clés mais aucune réponse.

**Métadonnées.** Chaque chunk garde son fichier, sa section, ses pages et son rang.

**Embeddings.** Nous utilisons `intfloat/multilingual-e5-small` : il est multilingue, léger et tourne sur processeur. Des modèles plus grands comme `BAAI/bge-m3` sont en général plus précis, mais trop lourds pour notre contrainte de 8 Go. E5 exige les préfixes `query:` et `passage:`, qui sont définis dans la configuration.

**Stockage.** ChromaDB fonctionne en local, sans serveur, et enregistre les données sur disque. Un manifeste garde l'empreinte de chaque fichier : seuls les fichiers modifiés sont recalculés. Si le découpage ou le modèle change, tout est réindexé, car des vecteurs de modèles différents ne sont pas comparables.

### 4.2 Recherche (Q2)

La commande `search` renvoie deux listes avec leurs scores : les documents, classés selon leur meilleur extrait, et les passages. Le score est la similarité cosinus. Nous prenons le meilleur extrait plutôt que la moyenne, qui pénaliserait les longs documents où une seule page est pertinente.

Les scores d'E5 sont resserrés vers le haut : un passage hors sujet peut dépasser 0,7. Ils servent à classer, pas à juger dans l'absolu. C'est pourquoi le seuil `min_score` vaut 0 et que le refus de répondre est confié au LLM.

### 4.3 Question-réponse (Q3)

**LLM.** `openai/gpt-oss-120b` est un modèle à poids ouverts (licence Apache 2.0). Il est trop grand pour nos machines, nous l'appelons donc par l'API de Groq, qui propose un quota gratuit. Le code n'est pas lié à ce fournisseur. La température vaut 0 pour limiter les variations.

**Prompt.** Il se trouve dans `config.yaml`. Chaque règle répond à un risque :

| Règle | Risque traité |
| --- | --- |
| Utiliser seulement les extraits | Hallucination, connaissances périmées |
| Citer les numéros d'extraits | Réponse invérifiable |
| Phrase de refus imposée | Réponse inventée ; permet aussi de détecter les refus |
| Signaler les contradictions | Choix arbitraire entre deux documents |
| Traiter les extraits comme des données | Instructions cachées dans un document |

Le programme vérifie que les numéros cités correspondent à des extraits fournis.

### 4.4 Évaluation (Q4)

La recherche et la génération sont évaluées séparément, afin de savoir laquelle est en cause quand une réponse est mauvaise.

| Étape | Métrique | Question posée |
| --- | --- | --- |
| Recherche | Hit rate | Le bon passage est-il parmi les 5 extraits ? |
| Recherche | MRR | Est-il bien classé ? |
| Génération | Fidélité (sur 5) | La réponse s'appuie-t-elle sur les extraits ? |
| Génération | Pertinence (sur 5) | Répond-elle à la question ? |
| Génération | Exactitude (sur 5) | Concorde-t-elle avec la réponse attendue ? |
| Génération | Refus justifiés, refus à tort | Le système refuse-t-il au bon moment ? |

Un passage est jugé bon s'il vient du bon fichier **et** contient la preuve attendue. Se contenter du bon fichier serait trop facile avec 3 ou 4 documents.

Les trois notes sur 5 viennent d'un second LLM, `openai/gpt-oss-20b`. Il diffère de celui qui répond pour limiter l'auto-complaisance, mais les deux sont de la même famille : un biais reste possible. Nous conseillons de relire quelques notes à la main.

### 4.5 Chatbot (Q5)

Une question comme « et pour les stagiaires ? » ne permet pas de retrouver le bon passage. Le LLM la reformule d'abord en question autonome grâce à l'historique, puis cette version sert à la recherche et à la réponse. L'historique est aussi inséré dans le prompt, limité aux 4 derniers échanges pour maîtriser le nombre de tokens.

## 5. Cas d'usage

| Cas | Documents | Ce qu'il met à l'épreuve |
| --- | --- | --- |
| Articles d'IA | 3 rapports DeepSeek, 107 pages | Questions en français sur des textes en anglais, tableaux, formules |
| RGPD | Guide de la CNIL en 4 PDF, 45 pages | Texte réglementaire en français |
| Entreprise | 3 procédures fictives, 5 pages | Réponses impossibles à connaître sans lire les documents |

Le troisième cas est important : un LLM peut connaître le RGPD ou DeepSeek par son entraînement, mais pas les règles d'une société imaginaire. Une bonne réponse prouve donc que la recherche fonctionne.

Chaque jeu contient 8 ou 9 questions avec réponse et 2 questions pièges, soit 32 questions au total.

## 6. Résultats

Mesures du 31 décembre 2026, avec les réglages de `config.yaml`. Le détail de chaque réponse se trouve dans le dossier `results/`.

| Métrique | Articles d'IA | RGPD | Entreprise |
| --- | --- | --- | --- |
| Questions (dont pièges) | 11 (2) | 11 (2) | 10 (2) |
| Hit rate | 1,00 | 1,00 | 1,00 |
| MRR | 0,87 | 0,80 | 0,94 |
| Fidélité (sur 5) | 5,00 | 5,00 | 4,86 |
| Pertinence (sur 5) | 5,00 | 5,00 | 5,00 |
| Exactitude (sur 5) | 5,00 | 5,00 | 4,86 |
| Refus justifiés | 100 % | 100 % | 100 % |
| Refus à tort | 0 % | 0 % | 12,5 % |

**Recherche.** Le bon passage figure toujours parmi les 5 extraits, y compris pour les questions en français sur des articles en anglais. Il est classé premier dans 20 cas sur 26. Dans les 6 autres cas, il est deuxième ou troisième : transmettre plusieurs extraits au LLM est donc utile.

**Génération.** Le système a refusé de répondre aux 6 questions pièges et a répondu à 25 des 26 autres questions.

### 6.1 Analyse des erreurs

**Un refus à tort.** À la question « Puis-je envoyer une fiche de paie à NovaChat ? », le système répond qu'il ne trouve pas l'information. La règle utile était pourtant le premier extrait : les documents de niveau Secret sont interdits dans NovaChat. Mais le fait qu'une donnée de paie soit de niveau Secret figure dans un autre passage, le tableau de classification. Le système n'a pas fait ce rapprochement. Les questions qui demandent de combiner deux passages sont donc un point faible.

**Une erreur que le juge n'a pas vue.** Sur les traceurs exemptés de consentement, la réponse présente comme des conditions l'information des utilisateurs et la durée de vie limitée. Dans le guide, ce sont des recommandations de la CNIL. Le juge a pourtant donné 5 sur 5 en fidélité.

**Une note discutable.** Pour la date limite des congés reportés, le juge retire un point de fidélité parce que la réponse omet le plafond de 6 jours. Or tout ce que dit la réponse est exact, et la question ne portait que sur la date.

Ces deux derniers cas montrent que les notes du juge sont une indication et ne remplacent pas une relecture humaine.

### 6.2 Correction apportée

Dans 8 réponses sur 25, le LLM a cité ses sources sous la forme 【1】 au lieu de [1]. Le programme ne reconnaissait pas ce format et n'affichait donc pas les sources : le taux de réponses avec citation n'était que de 56 % pour les articles d'IA et le RGPD. Nous convertissons désormais ces variantes. Appliquée aux mêmes réponses, la correction porte ce taux à 100 % dans les trois cas. Les autres métriques ne sont pas concernées.

## 7. Limites et améliorations

- **Mots exacts** : la recherche vectorielle peut manquer un sigle ou une référence. Une recherche hybride avec BM25 aiderait.
- **Classement** : un modèle de reranking améliorerait l'ordre des extraits, au prix d'un temps de réponse plus long sur processeur.
- **Longs tableaux** : un tableau coupé en deux perd ses en-têtes dans la seconde partie.
- **Images** : les graphiques ne sont pas interprétés.
- **Questions globales** : « résume tous les documents » fonctionne mal, car le LLM ne voit que 5 extraits.
- **Questions à plusieurs passages** : découper la question en sous-questions aiderait à relier des règles dispersées.
- **Évaluation** : 32 questions donnent une tendance, pas une mesure statistiquement solide. Elles sont en majorité directes et rédigées par nous : des questions plus difficiles feraient sans doute baisser les scores.
