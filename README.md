# dgi_compliance — HL v1.2.0

## Numérotation des versions (HL)

Le SFE suit une numérotation propre depuis le dossier d'homologation : **HL v1.0.0 = ancienne 5.5.2**.
Un seul numéro vaut pour tout le SFE homologué : application (`dgi_compliance`), passerelle (`dgi_gateway`)
et poste navigateur (`web-1.2.0`).

| Version | Contenu | Décision |
|---|---|---|
| HL v1.0.**x** | Corrections sans changement de fonctionnalité (anomalies, conformité, documents) | Proposée, validée par le responsable du produit |
| HL v1.**x**.0 | Changement important de fonctionnalité | Proposée, validée par le responsable du produit |
| HL v**2**.0.0 | Changement majeur | Décidée par le responsable du produit seul |

Étiquettes Git : `HLv1.0.0`, `HLv1.1.0`, `HLv1.2.0`… Notes de version : `WHATS_NEW_HL<version>.md`. Les notes de
l'ancienne numérotation (`WHATS_NEW_1.4.md` à `WHATS_NEW_5.5.2.md`) et les guides de la v5.0.5 sont rangés dans
`docs/historique/`.

Application Frappe indépendante qui met ERPNext v16 en conformité avec la **facture normalisée**
de la DGI (RDC), selon les **spécifications techniques v2** (octobre 2026). Elle normalise les factures de vente
par l'**e-MCF** (API e-MCF 2.0) et par le **MCF physique** (protocole MCF-SFE v2).
Elle est **upgrade-safe** : aucun fichier de Frappe ou d'ERPNext n'est modifié (hooks, champs
personnalisés en fixtures, DocTypes et formats d'impression propres, patches propres).

Fonctions principales :
- normalisation e-MCF à la soumission (verrou sans exception), reprise sans doublon, contrôle des
  montants avant confirmation, journal électronique ;
- groupes de taxation A–Z (FACNO v2.0), taxe spécifique, avoirs FA/EA (COR, RAN, RAM, RRR),
  export, acompte, devises (USD) au taux de change saisi sur la facture ;
- format **DGI Facture Normalisee** (toutes les mentions obligatoires, point de vente, équivalent
  CDF et montant en lettres en francs congolais) ;
- rapports **X, Z et A** (DocType *DGI Rapport Fiscal*) ;
- mode MCF physique (USB) hérité de la v4 — hors périmètre de l'homologation HL1.

Historique : MCF physique par poste navigateur ou passerelle et routage e-MCF / MCF avec secours (5.1 à 5.3) ;
deux utilisateurs et référence séquentielle par point de vente (5.4) ; spécifications techniques v2 de la DGI,
groupes A à S, T à Z réservés, hors champ en groupe S (5.5) ; 5.5.2 = **HL v1.0.0**.

**HL v1.1.0** (`WHATS_NEW_HL1.1.0.md`) :
- matrice H *type de facture × groupe de taxation* (installée inactive) et matrice D préremplie avec le tableau
  DGI « Types d'article » ;
- facture à l'exportation : les lignes de biens et services prennent le modèle de taxe du groupe E ;
- colonne **Groupe DGI** sur chaque ligne de facture ; modèle de taxe d'article visible dans la grille ;
- refus d'une ligne dont ERPNext a écarté le modèle de taxe (catégorie de taxe, bornes de prix) et d'une facture
  sans aucune taxe ; avertissements groupe D hors client AO et groupe N sans groupe M ;
- outils **DGI › Nettoyer les catégories de taxe** (et champs des premières versions) et
  **DGI › Créer les modèles par groupe** ;
- données client figées à la normalisation ; contrôle du droit de lecture sur le contexte d'impression ;
  avertissement si le Seller NIF diffère du NIF de la société.

**HL v1.2.0** (`WHATS_NEW_HL1.2.0.md`) : annulation manuelle d'une normalisation en cours, sur l'e-MCF (CANCEL) comme
sur le MCF (38h C, par le poste), enregistrée sur l'opération, au journal des événements et au journal des échanges ;
relance de la facture sur l'autre canal à partir de cet enregistrement (DGI Fiscal Manager).

Documents : `WHATS_NEW_HL1.2.0.md`, `WHATS_NEW_HL1.1.0.md`, `WHATS_NEW_HL1.0.0.md` ; déploiement : `INSTALL_FRAPPE_CLOUD.md`,
`GUIDE_DEPLOIEMENT_GIT_FRAPPE.md` ; historique : `docs/historique/`.
