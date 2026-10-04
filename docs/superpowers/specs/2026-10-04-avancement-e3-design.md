# E3 — Avancement lisible et e-mails par lot — design

Date : 2026-10-04. Suite d'E1/E2 (`2026-10-04-detection-moments-design.md` §8). Validé en conversation avec
l'utilisateur (choix C : étapes et temps estimé d'abord, vrai pourcentage ensuite).

## 1. But

Pendant l'attente, l'utilisateur sait où en est son lot et combien de temps il reste ; il est prévenu **une fois**
quand ses moments sont prêts à choisir, et **une fois** quand tout son lot de clips est rendu.

Hors périmètre : notifications navigateur, e-mail par clip, estimation du temps d'attente de la file globale (autres
comptes).

## 2. Constat (code au 2026-10-04, prod cd887c3)

- Depuis E2, chaque moment coché est une vidéo enfant (`passage=True`, `parent_id`). `clips_ready` part à la fin de
  **chaque** vidéo (`graph.update_video_state`) : un lot de 10 passages envoie 10 e-mails. **Bug à corriger.**
- La page de choix affiche un simple message d'attente pendant `PREANALYZING` (rafraîchie toutes les 10 s) ; « Mes
  clips » montre un badge « en cours » par clip (`ActivityWatcher` : `/me/activity` toutes les 20 s).
- Pas d'e-mail « moments prêts ».
- Les machines RunPod n'ont pas accès à la base ; le répartiteur (`gpu_dispatch`) interroge `/status` de chaque tâche
  en vol toutes les 5 s.

## 3. E-mails (phase 1)

### 3.1 « Clips prêts » par lot
- **Lot** = les vidéos enfants d'une même vidéo parente. Une vidéo sans parent (source courte) est son propre lot.
- Quand une vidéo enfant atteint un état final (`DONE`, `FAILED`, `NO_CLIPS`, doublon…), on verrouille la parente
  (`FOR UPDATE`) ; si **tous** ses enfants sont dans un état final et que `parent.notified_at` est vide : on pose
  `parent.notified_at` et on envoie **un** e-mail avec le nombre total de clips non rejetés du lot et le titre de la
  parente. Les enfants sont marqués `notified_at` sans e-mail.
- Lot à 0 clip (tout en échec) : aucun e-mail (comme aujourd'hui). Source courte : comportement actuel inchangé.
- Le verrou de la parente sérialise deux enfants qui finissent en même temps : un seul e-mail.
- Le point d'appel couvre aussi les échecs définitifs (`on_final_failure` → état final d'un enfant).

### 3.2 « Tes moments sont prêts » (nouveau modèle `moments_ready`, FR/EN)
- Envoyé quand la pré-analyse fait passer la vidéo en `CHOOSING` (`preanalyze.apply_result`), avec le titre, le
  nombre de moments proposés et un lien direct vers `/app/videos/<id>/moments`.
- Même réglage que « clips prêts » (`notify_clips_ready`), lien de désabonnement dans le pied (liste `UNSUBSCRIBE`).
- Aucune proposition (→ `NO_CLIPS`, recherche remboursée) : pas d'e-mail.
- Aperçu ajouté à `clip mail preview`.

## 4. Avancement — phase 1 (sans changement côté workers)

### 4.1 Étapes affichées d'un clip
Déduites des tâches en base (aucune donnée nouvelle) :

| Étape affichée | Tâches |
|---|---|
| En file d'attente | première tâche ouverte encore `pending` et jamais commencée |
| Téléchargement | `ingest`, `ingest_remote` |
| Transcription | `transcribe` |
| Choix du moment | `select`, `metadata`, `refine` |
| Recadrage | `analyze` |
| Rendu | `render` |
| Vérification | `qa` |
| Prêt | clip `ready`/`approved` (ou équivalent final non rejeté) |
| Écarté | clip rejeté / passage en échec |

Un passage dont le clip n'existe pas encore (avant `select`) est affiché par sa vidéo enfant (« Clip n »).

### 4.2 Temps restant estimé
- **Durées de référence** : moyenne des `duration_ms` de `usage_cost` des 50 dernières tâches réussies de chaque type
  (valeurs par défaut codées si l'historique est vide : ingest 80 s, transcribe 11 s, select 7 s, metadata 10 s,
  analyze 47 s, render 58 s, qa 15 s), recalculées au plus toutes les 10 min (cache en mémoire du processus api).
- **Lot** : somme, sur les clips non finis, de la durée restante de l'étape en cours (référence − temps écoulé, au
  moins 10 % de la référence) et des étapes suivantes, divisée par le parallélisme (`runpod_max_inflight`, 3) ;
  arrondi à la minute supérieure, affiché « ≈ n min » (« moins d'une minute » sous 60 s).
- **Pré-analyse** : `durée analysée × rythme`, rythme = moyenne des `duration_ms / preanalysis_s` des 20 dernières
  pré-analyses (défaut 0,13 s par seconde de vidéo), moins le temps écoulé ; barre de progression = écoulé / estimé,
  plafonnée à 95 % tant que la tâche n'est pas finie.

### 4.3 API `GET /me/progress`
Compte connecté ; ne renvoie que l'activité en cours (lots ou pré-analyses non finis) :
```json
{"lots": [{"video_id": 6, "title": "…", "ready": 3, "total": 10, "eta_s": 240,
           "clips": [{"video_id": 9, "clip_id": 12, "n": 3, "step": "render", "started_at": "…"}]}],
 "searches": [{"video_id": 17, "title": "…", "elapsed_s": 80, "eta_s": 130, "pct": 38}]}
```
Requêtes groupées (pas de requête par clip) ; tranche de limitation existante des routes `/me`.

### 4.4 Affichage
- **Mes clips** : une carte par lot en cours (titre, « 3 clips prêts sur 10 · ≈ 4 min restantes », barre globale,
  une ligne par clip avec son étape) au-dessus de la liste ; les clips prêts restent visibles un par un comme
  aujourd'hui.
- **Page de choix** pendant `PREANALYZING` : « Recherche des moments… ≈ 3 min restantes » et barre.
- Composant client `ProgressWatcher` qui remplace l'interrogation de `/me/activity` sur ces pages : `/me/progress`
  toutes les 10 s, 30 s après 10 min, arrêt après 1 h, onglet visible seulement ; `router.refresh()` quand un clip
  devient prêt ou qu'un lot / une recherche se termine. Monté seulement s'il y a une activité en cours.
- Textes FR/EN (next-intl).

## 5. Avancement — phase 2 (vrai pourcentage)

- **Base** : `task.progress` (JSONB, nul) `{"step": str, "pct": int 0–100, "at": iso}` ; remis à nul au début
  (`claim`) et à la fin (`complete`/`fail`) d'une tâche. Migration Alembic.
- **Étapes** : `clipfactory/progress.py` : `report(step, pct)` (contexte du processus, sans effet si aucun
  destinataire), au plus un envoi toutes les 5 s (sauf 100 %). Appels : rendu (images produites / total), recadrage
  (images suivies / total), transcription Whisper (fin du segment / durée), pré-analyse (`viewer_clips`, `chat`,
  `audio` x %, `transcript` x %, `brain`).
- **Destinataires** :
  - RunPod : `runpod.serverless.progress_update(job, {...})` dans `runpod_handler` ; le répartiteur lit `output`
    des tâches `IN_PROGRESS` dans `poll()` et l'écrit dans `task.progress` (si la tâche appartient toujours à cette
    tentative).
  - PC (worker distant) : le dernier avancement part avec le signal de vie (`/workers/heartbeat`, champ facultatif).
  - Worker local : écriture directe en base (session courte).
- **Affichage** : `/me/progress` ajoute `pct` et le libellé de sous-étape quand `progress.at` a moins de 60 s ; sinon
  l'estimation de la phase 1. Pré-analyse : la sous-étape remplace « Recherche des moments… ».
- Un avancement perdu ou en erreur n'interrompt jamais la tâche (erreurs ignorées, journalisées en debug).

## 6. Erreurs et cas limites
- Passage relancé à la main après la notification du lot : pas de second e-mail (`parent.notified_at` posé).
- Parente supprimée ou compte supprimé : pas d'e-mail (`owner_id` nul).
- Clips refaits (rerender) : n'apparaissent pas comme lot en cours (seules les tâches de la chaîne initiale comptent ;
  un rendu à la demande garde son badge actuel).
- Estimation impossible (aucune référence) : valeurs par défaut ; jamais de temps négatif.

## 7. Tests (peu, ciblés)
- Lot de 3 passages dont 2 finissent dans des transactions concurrentes → un seul e-mail, bon nombre de clips.
- Lot tout en échec → aucun e-mail ; source courte → un e-mail comme avant.
- Pré-analyse → `moments_ready` avec le lien ; réglage désactivé → rien ; aucune proposition → rien.
- `/me/progress` : étapes, `ready/total`, `eta_s` sur des tâches fabriquées ; autre compte → invisible.
- Phase 2 : le répartiteur recopie `output` d'une tâche `IN_PROGRESS` ; `report` limite les envois à un toutes les
  5 s ; heartbeat avec avancement.
- Web (vitest) : carte de lot (barre, lignes, temps restant) et attente de la page de choix.
- Essai réel en prod par l'utilisateur.

## 8. Livraison
Un plan, deux phases livrables séparément : **phase 1** (§3, §4) en prod d'abord, puis **phase 2** (§5), qui
demande une nouvelle image RunPod (« New Release »).
