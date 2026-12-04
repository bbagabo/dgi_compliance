# DGI Compliance HL v1.2.0 - Annulation manuelle de la normalisation et relance sur l'autre canal

4 décembre 2026. Application, passerelle et poste navigateur passent à 1.2.0 (`web-1.2.0`). La passerelle et le
poste MCF ne changent pas de comportement : ils savent déjà annuler une facture ouverte sur le MCF.

## Ce qui change

Les deux protocoles de la DGI prévoient l'annulation d'une normalisation en cours : l'e-MCF par la demande
`PUT /api/invoice/{uid}/CANCEL` (API e-MCF v1.3, section 1.3), le MCF par la commande 38h avec la donnée « C »
(protocole SFE-MCF v1.0, réponse « E:ANNULEE »). Le SFE les lançait seul, sur incident. Un utilisateur peut
maintenant les lancer à la main, puis relancer la facture sur l'autre canal.

| Où | Action | Qui |
|---|---|---|
| Facture en brouillon, menu **DGI** | **Annuler la normalisation en cours** (motif obligatoire) | Utilisateur qui peut modifier la facture, DGI Fiscal Manager |
| Opération fiscale (*DGI Fiscal Operation*) | **Annuler la normalisation** | Idem |
| Facture, opération annulée, ou événement `ANNULATION_NORMALISATION` du journal | **Relancer sur MCF** ou **Relancer sur e-MCF** | DGI Fiscal Manager, System Manager |

Une facture normalisée ne s'annule jamais : elle se corrige par une facture d'avoir (FA ou EA, nature RAN).

## Comportement par canal

| Canal et état de la tentative | Effet de l'annulation | Relance sur l'autre canal |
|---|---|---|
| e-MCF, demande créée, jamais confirmée | Le SFE envoie CANCEL. Si l'e-MCF refuse (demande expirée), l'annulation vaut quand même : sans confirmation, la demande expire seule après 2 minutes | Oui |
| e-MCF, demande de moins de 2 minutes | Refus : la normalisation est peut-être encore en cours | - |
| e-MCF, confirmation envoyée sans réponse | CANCEL envoyé. Accepté : la facture n'est pas enregistrée, l'annulation vaut. Refusé : rien ne change, vérifier le portail DGI, puis *Libérer la confirmation incertaine* | Oui si CANCEL accepté |
| MCF, en file (jamais prise par le poste) | Retirée aussitôt, sous verrou | Oui |
| MCF, prise par le poste, en rapprochement ou incertaine | Annulation **demandée** : le poste lit l'état du MCF (C1h) et annule la facture restée ouverte (38h C). Non normalisée : annulée, sans nouvelle tentative automatique. Normalisée avant : elle le reste, le journal note « annulation trop tard » | Oui si annulée |

## Ce qui est enregistré

- **Opération fiscale** : statut *Cancelled*, code `ANNULATION_MANUELLE`, section *Annulation manuelle* (demandée par,
  le, motif, preuve de non-normalisation, opération de relance). La nouvelle tentative pointe vers l'opération
  annulée (*Opération précédente*), et l'opération annulée vers la nouvelle (*Relancée par l'opération*).
- **Journal des événements** (*DGI Gateway Event*) : `ANNULATION_NORMALISATION`, `ANNULATION_DEMANDEE`,
  `ANNULATION_REFUSEE`, `ANNULATION_IMPOSSIBLE`, `RENVOI_MANUEL`. Chaque événement porte désormais la facture et
  l'opération (deux nouveaux champs), avec les boutons *Ouvrir l'opération*, *Ouvrir la facture* et, sur
  `ANNULATION_NORMALISATION`, *Relancer sur l'autre canal*.
- **Journal des échanges** (*DGI Exchange Log*) : direction `cancel-manual` pour la demande CANCEL et la réponse de
  l'e-MCF. Jamais purgé.

La relance impose le canal (règle `RENVOI_MANUEL`) : l'autre canal doit être équipé pour le point de vente. Une
tentative ne se relance qu'une fois. Le bouton *Renvoyer sur l'autre canal* d'une opération refusée suit les
mêmes règles.

## Déploiement

Déployer, puis mettre à jour le site : nouveaux champs sur *DGI Fiscal Operation* et *DGI Gateway Event*, sans
patch de données. Aucun réglage à changer. Pas de mise à jour à faire sur les passerelles ni sur les postes MCF.

## Tests

Bench ERPNext v16, site de test HL v1.1.0 mis à jour vers HL v1.2.0.

| Suite | Résultat |
|---|---|
| `test_hl_120` (nouvelle : C01 à C10) | 10/10 |
| `test_hl_110` | 16/16 |
| 16 autres suites d'intégration et unitaires | 237/238 ; le cas restant (T25, impression PDF) demande Chromium, non téléchargeable sur ce bench, comme en HL v1.1.0 |
| Passerelle `dgi_gateway` | 75/75 |

## Fichiers

Nouveaux : `fiscal/cancellation.py`, `public/js/dgi_cancellation.js`, `tests/test_hl_120.py`. Modifiés :
`fiscal/operations.py` (résultat du poste MCF pour une annulation demandée), `fiscal/registry.py` (renvoi d'une
opération refusée), `gateway/events.py`, DocTypes *DGI Fiscal Operation* et *DGI Gateway Event*,
`public/js/sales_invoice.js`, script de *DGI Fiscal Operation*, `hooks.py`, versions.
