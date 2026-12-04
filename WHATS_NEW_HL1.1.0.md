# DGI Compliance HL v1.1.0 - Catégories de taxe, matrice H, contrôles des modèles de taxe

4 décembre 2026. Version qui sera présentée à l'homologation. Elle reprend les propositions validées dans
« Analyse intégrale de DGI Compliance HL v1.0.0 » (décisions du 4 décembre 2026). Application, passerelle et
poste navigateur passent à 1.1.0 (`web-1.1.0`).

## Ce qui change pour l'utilisateur

| Réf. | Changement | Où |
|---|---|---|
| A1 | **DGI › Nettoyer les catégories de taxe** : aperçu, puis vidage des catégories sur les clients, fournisseurs, adresses, modèles de taxes, onglets Taxe des articles et groupes d'articles, profils PDV et brouillons. Les catégories sont désactivées, pas supprimées. Les règles de taxe sont listées, jamais modifiées. Réservé au System Manager, journalisé (`CATEGORIES_TAXE`). | DGI Compliance Settings |
| A2 | Refus d'une ligne dont l'article a un modèle de taxe qu'ERPNext n'a pas appliqué (catégorie de taxe, bornes de prix net, date de validité, modèle désactivé). Le message nomme l'article et la raison. | Facture de vente |
| A3 | Le même outil retire les champs personnalisés des premières versions (repérés par leur nom : DGI, e-MCF). Leurs données sont reprises dans le champ actuel quand il est vide ; les colonnes restent en base pour l'audit. | DGI Compliance Settings |
| B1 | **Matrice H** *type de facture × groupe de taxation* dans DGI Validation Matrix, même moteur que D, E et F. Grille par défaut installée **inactive** : FV, FT, FA refusent E ; EV, ET, EA acceptent E, avertissent pour H, I, J, L, S et refusent les autres groupes. Activation : DGI › Matrice H, cocher *Is Active* sur les lignes. | DGI Validation Matrix |
| B2 | Facture à l'exportation cochée : chaque ligne BIE ou SER prend le modèle de taxe d'article relié au groupe E, et le SFE l'annonce. Les lignes TAX (L, N), hors champ (S) et déjà en E, H, I, J ne changent pas. Sans modèle relié à E, la facture est refusée avec la marche à suivre. | Facture de vente |
| B3 | Groupe D pour un client autre que AO : avertissement ; refus si *Groupe D pour un client autre que AO* = Bloquer. | Facture, réglages |
| B5 | Ligne en groupe N sans ligne en groupe M : avertissement. | Facture de vente |
| B6 | Matrice D préremplie avec le tableau DGI « Types d'article » (BIE et SER hors L et N ; TAX en L et N seulement). Le refus a lieu dès l'enregistrement, plus seulement à la normalisation. | DGI Validation Matrix |
| C1 | Facture sans aucune taxe (ni modèle sur les lignes, ni modèle de taxes, ni ligne de taxe) : refusée, avec la liste des lignes. Réglage *Facture sans aucune taxe* = Groupe par defaut pour l'envoyer dans le Default Tax Group. | Facture, réglages |
| C3 | Type de client DGI, n° d'enregistrement, ville et pays figés sur la facture à la normalisation : un duplicata imprime ce que l'original a imprimé. | Impression |
| C4 | `dgi_invoice_context` appelé par l'API : droit de lecture sur la facture exigé. | Sécurité |
| C7 | Libellés et descriptions sans mentions internes (v3.5, v5.x, HL2…) ; code mort retiré du contrôle export. | Formulaires |
| D1 | **DGI › Créer les modèles par groupe** : les 19 modèles de taxe d'article (« TVA 16 % (B) »…), les modèles de taxes de vente « TVA 16 % HT » et « TVA 16 % TTC » et leurs lignes du Tax Group Mapping. Rien d'existant n'est remplacé. Journalisé (`MODELES_PAR_GROUPE`). | DGI Compliance Settings |
| D2 | Colonne **Groupe DGI** sur chaque ligne de facture (lecture seule, calculée à l'enregistrement) ; colonne *Modèle de taxe d'article* affichée dans la grille. | Facture de vente |
| D3 | Avertissement quand le Seller NIF des réglages diffère du NIF de la société. L'impression affiche le NIF transmis à la DGI (celui de la requête une fois normalisée). | Réglages, impression |
| E2 | Dépôt rangé : notes de l'ancienne numérotation et guides v5.0.5 dans `docs/historique/`, README à jour. | Dépôt |

Non inclus, en attente de décision : B4, C2, C6, C8, C9, E1. Refusé : C5.

## Changements de comportement à connaître

- Une facture sans aucune taxe est refusée par défaut (C1). Chez une société non assujettie, régler
  *Facture sans aucune taxe* sur *Groupe par defaut*.
- Un article BIE ou SER en groupe L ou N, ou TAX hors L et N, est refusé dès l'enregistrement (B6).
- Facture à l'exportation : à chaque enregistrement, ERPNext remet le modèle propre à l'article et affiche
  « Item Tax template updated », puis le SFE repose le modèle du groupe E et recalcule les totaux et l'échéancier.
  Le résultat final est celui du groupe E.
- Les catégories de taxe restent actives tant que l'outil A1 n'a pas été lancé : la mise à jour ne les touche pas.

## Déploiement

1. Déployer la branche, puis mettre à jour le site (`bench migrate`). Le patch
   `dgi_compliance.patches.hl1_1.mise_a_niveau` : crée les champs *Groupe DGI* et *Données client figées*,
   remplace la règle permissive de la matrice D si elle est la seule et intacte, installe la matrice H inactive,
   renseigne les deux nouveaux réglages, affiche la colonne du modèle de taxe, fige les données client des factures
   déjà normalisées (valeurs actuelles des fiches). Idempotent ; résultat au journal (`MISE_A_NIVEAU_HL_1_1_0`).
2. Sur le site : **DGI › Nettoyer les catégories de taxe** (lire l'aperçu, en particulier « À revoir » et les règles
   de taxe), puis **DGI › Créer les modèles par groupe**, puis **DGI › Verifier le mapping taxes**.
3. Si la grille H convient : activer ses lignes (DGI › Matrice H).

Retour arrière : redéployer HL v1.0.0. Les champs ajoutés restent sans effet ; les catégories vidées par l'outil
ne reviennent pas (le journal `CATEGORIES_TAXE` liste chaque fiche modifiée).

## Tests

Bench ERPNext v16 (Frappe 16.63, ERPNext 16.62), site de test mis à jour de HL v1.0.0 vers HL v1.1.0.

| Suite | Résultat |
|---|---|
| `test_hl_110` (nouvelle : H01 à H16) | 16/16 |
| 16 autres suites d'intégration et unitaires | 237/238 ; le cas restant (T25, impression PDF) demande Chromium, non téléchargeable sur ce bench, comme en HL v1.0.0 |
| `test_groupe_n_552` W03 | Adapté : le refus BIE en groupe L a lieu à l'enregistrement (matrice D) |
| Passerelle `dgi_gateway` | 75/75 |
| Poste navigateur | 18/19, comme en HL v1.0.0 (le cas restant demande Frappe) |

## Fichiers

Nouveaux : `edef/tax_lines.py` (B2, D2, A2, C1), `edef/tax_setup.py` (A1, A3, D1),
`patches/hl1_1/mise_a_niveau.py`, `tests/test_hl_110.py`. Modifiés : `edef/matrix.py`, `edef/seed.py`,
`edef/invoice_print.py`, `edef/tasks.py`, `fiscal/operations.py`, `mcf/jobs.py`, `hooks.py`, fixtures,
DGI Validation Matrix, DGI Compliance Settings (champs, script, contrôle du NIF), libellés de six DocTypes.
