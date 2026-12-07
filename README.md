# Y-TRANSIT
## Référentiel fonctionnel, commercial et technique
### Spécifications générales de la plateforme de gestion et de régulation d'un réseau de livraison

**Version :** 1.0  
**Statut :** Référentiel de conception  
**Périmètre :** Gestion des demandes de livraison, réseau de coursiers, groupes territoriaux, distribution des offres, packages commerciaux, quotas, compensations, régulation, supervision et API d'intégration.

---

# 1. Présentation générale

## 1.1. Définition du projet

Y-Transit est une plateforme indépendante de gestion, d'organisation et de régulation d'un réseau décentralisé de coursiers.

Elle permet à des applications, plateformes commerciales, entreprises et autres systèmes partenaires de soumettre des demandes de livraison à un réseau de coursiers organisé territorialement.

Y-Transit prend en charge l'ensemble du processus opérationnel :

- Réception et validation des demandes de livraison.
- Détermination du territoire concerné.
- Identification des groupes et coursiers éligibles.
- Sélection du coursier auquel proposer une livraison.
- Gestion des acceptations, refus et expirations.
- Suivi de l'exécution.
- Gestion des packages et des quotas individuels.
- Calcul des compensations.
- Régulation de la densité territoriale.
- Gestion des recommandations et recrutements.
- Gestion des performances et de la conformité.
- Supervision des groupes et de leurs responsables.
- Exposition d'une API permettant aux applications partenaires d'intégrer les services de livraison.

Y-Transit ne doit pas être considéré comme un simple annuaire de livreurs ou un système de mise en relation.

Il constitue un moteur de régulation capable de gérer les capacités d'un réseau logistique, d'adapter son organisation à la demande et de contrôler la distribution des opportunités commerciales.

## 1.2. Objectifs fondamentaux

La plateforme poursuit les objectifs suivants :

1. Garantir une organisation territoriale cohérente du réseau.
2. Distribuer les demandes de manière équitable et contrôlée.
3. Éviter la concentration injustifiée des opportunités entre quelques coursiers.
4. Adapter le nombre de coursiers à la demande réelle.
5. Permettre aux coursiers de choisir un package adapté à leur activité.
6. Garantir une comptabilisation transparente des offres distribuées.
7. Compenser, dans les limites contractuelles, les volumes non distribués en raison d'une insuffisance réelle de demande.
8. Ne pas pénaliser les coursiers qui déclarent volontairement leur indisponibilité.
9. Préserver la qualité et la fiabilité des livraisons.
10. Assurer la traçabilité de toutes les décisions importantes.
11. Permettre à plusieurs applications externes d'utiliser le réseau sans accéder directement à sa logique interne.
12. Maintenir l'autonomie fonctionnelle, commerciale et opérationnelle de Y-Transit.

## 1.3. Principes directeurs

Toute implémentation doit respecter les principes suivants :

- La demande réelle est le principal moteur de dimensionnement du réseau.
- La commune constitue l'unité géographique fondamentale.
- Un groupe peut couvrir une partie d'une commune ou plusieurs secteurs opérationnels selon les règles territoriales définies.
- Une offre de livraison est proposée à un seul coursier à la fois.
- Un coursier ne peut pas recevoir plusieurs offres simultanément.
- Le package détermine le volume d'opportunités auquel le coursier peut prétendre, mais ne garantit ni un revenu ni un nombre de livraisons acceptées.
- Les packages supérieurs ne confèrent pas une priorité absolue.
- La qualité de service conditionne les possibilités d'évolution commerciale.
- Les décisions de régulation doivent être explicables et auditables.
- Les règles commerciales ne doivent jamais compromettre la fiabilité opérationnelle.

---

# 2. Architecture fonctionnelle générale

Y-Transit doit être organisé autour de domaines fonctionnels distincts.

## 2.1. Gestion des applications partenaires

Ce domaine gère les systèmes externes qui utilisent les services de livraison.

Fonctions :

- Enregistrement des applications partenaires.
- Authentification des applications.
- Attribution des identifiants et secrets d'accès.
- Gestion des autorisations.
- Création des demandes de livraison.
- Consultation des livraisons.
- Consultation des profils des coursiers affectés.
- Consultation des états d'avancement.
- Gestion des annulations.
- Notification des changements de statut.
- Historisation des échanges.

Chaque application doit être isolée logiquement des autres.

Une application ne peut consulter que les demandes qu'elle a créées ou celles auxquelles elle possède explicitement un droit d'accès.

## 2.2. Gestion des demandes de livraison

Ce domaine constitue le point d'entrée des opérations.

Il est responsable de :

- La réception des demandes.
- La validation des informations.
- La normalisation des adresses.
- La détermination des territoires.
- L'identification du type de livraison.
- L'estimation du trajet.
- L'estimation de la durée.
- La détermination des contraintes opérationnelles.
- La transmission au moteur de distribution.

Une demande validée devient une opération de livraison à traiter.

## 2.3. Gestion territoriale

Ce domaine organise le réseau à partir des territoires administratifs et opérationnels.

Il gère :

- Les régions.
- Les départements.
- Les communes.
- Les secteurs internes aux communes.
- Les zones de couverture des groupes.
- Les relations entre territoires.
- Les capacités territoriales.
- Les densités autorisées.
- Les évolutions de capacité.

## 2.4. Gestion des groupes

Ce domaine gère les unités organisationnelles du réseau.

Il prend en charge :

- La création des groupes.
- L'affectation des coursiers.
- La désignation du responsable.
- La gestion des capacités.
- La gestion des performances.
- La surveillance des packages.
- La répartition des demandes.
- La gestion des difficultés opérationnelles.

## 2.5. Gestion des coursiers

Ce domaine centralise les informations individuelles.

Il gère :

- Les profils.
- Les informations d'identification.
- Les moyens de transport.
- Les territoires couverts.
- L'appartenance aux groupes.
- Les disponibilités.
- Les packages.
- Les quotas.
- Les performances.
- Les sanctions.
- Les recommandations.
- Les historiques d'activité.

## 2.6. Moteur de distribution

Il constitue le cœur opérationnel de Y-Transit.

Il décide :

- Quel groupe peut prendre en charge une demande.
- Quel coursier est éligible.
- À quel coursier envoyer une offre.
- Quand relancer la distribution.
- Quand déclarer une offre expirée.
- Quand changer de groupe.
- Quand suspendre temporairement la distribution.
- Quand déclencher une escalade opérationnelle.

## 2.7. Moteur commercial

Il gère :

- Les packages.
- Les souscriptions.
- Les quotas mensuels.
- Les offres consommées.
- Les droits à compensation.
- Les crédits prépayés Direct Offers.
- Les renouvellements.
- Les changements de package.
- Les règles de facturation.

## 2.8. Moteur de régulation

Il coordonne les décisions structurelles du réseau.

Il doit notamment déterminer :

- Si une commune dispose d'une capacité suffisante.
- Si un groupe doit être renforcé.
- Si un coursier peut accéder à un package supérieur.
- Si une recommandation de recrutement est nécessaire.
- Si la densité doit être augmentée.
- Si un nouveau package doit être activé.
- Si les règles commerciales sont respectées.
- Si la qualité du réseau reste acceptable.

---

# 3. Organisation géographique

## 3.1. Hiérarchie territoriale

La structure géographique doit suivre une hiérarchie administrative :

1. Région.
2. Département.
3. Commune.
4. Secteur opérationnel.

La commune est l'unité fondamentale de gestion du réseau.

Les groupes sont rattachés à une commune et peuvent couvrir un ou plusieurs secteurs opérationnels de celle-ci.

## 3.2. Commune

Une commune constitue une unité de régulation territoriale.

Elle possède notamment :

- Un identifiant unique.
- Un nom.
- Un département.
- Une région.
- Une superficie.
- Une population estimée.
- Une géométrie géographique.
- Des secteurs opérationnels.
- Une demande historique.
- Une demande prévisionnelle.
- Un nombre de coursiers actifs.
- Un nombre de groupes.
- Une capacité théorique.
- Une capacité opérationnelle.
- Un indice de saturation.

La population et la superficie sont des indicateurs utiles, mais ne doivent pas déterminer seules le nombre de coursiers autorisés.

La décision doit également tenir compte :

- Du volume réel de demandes.
- De la fréquence des commandes.
- De l'activité commerciale.
- De la dispersion géographique.
- Des distances entre les points de collecte et de livraison.
- Des temps de déplacement.
- Des difficultés d'accès.
- Des périodes de forte activité.
- De la disponibilité réelle des coursiers.

## 3.3. Secteurs opérationnels

Une commune peut être subdivisée en secteurs.

Exemples :

- Centre commercial.
- Quartiers résidentiels.
- Zone périphérique.
- Zone industrielle.
- Zone à accès difficile.
- Zone à forte activité de livraison.

Cette subdivision permet d'éviter qu'une commune soit considérée comme un territoire homogène alors que les conditions de livraison peuvent être très différentes.

Un groupe peut couvrir un secteur spécifique ou plusieurs secteurs.

Plusieurs groupes peuvent également couvrir une même commune lorsque la demande le justifie.

## 3.4. Groupes territoriaux

Un groupe constitue une unité opérationnelle composée de plusieurs coursiers.

Il possède :

- Un identifiant.
- Une commune de rattachement.
- Un ou plusieurs secteurs couverts.
- Un responsable.
- Une liste de membres.
- Une capacité opérationnelle.
- Une capacité commerciale.
- Un historique de distribution.
- Des indicateurs de performance.
- Un état opérationnel.

Un groupe ne constitue pas nécessairement une entité géographique exclusive.

Le système peut autoriser plusieurs groupes sur une même zone si la demande, la capacité et la régulation le justifient.

## 3.5. Dimensionnement des groupes

Le dimensionnement doit être dynamique.

Le système ne doit pas utiliser une règle fixe du type :

« Un coursier pour X habitants ».

Il doit plutôt estimer la capacité nécessaire à partir du volume de demandes.

Exemple illustratif :

- Demande prévisionnelle : 600 offres par mois.
- Capacité moyenne estimée : 50 offres par coursier et par mois.
- Besoin théorique : 12 coursiers.

Cette estimation doit ensuite être corrigée selon :

- Les disponibilités.
- Les durées de livraison.
- Les périodes d'inactivité.
- Les capacités des véhicules.
- Les distances.
- Les contraintes territoriales.
- Les performances historiques.
- La distribution réelle des demandes.

Le résultat constitue une estimation de capacité et non une règle absolue de recrutement.

## 3.6. Augmentation de densité

Lorsque la densité autorisée d'une commune est atteinte, le système doit d'abord examiner les possibilités d'optimisation du réseau existant.

Ordre de traitement :

1. Vérifier la capacité disponible des groupes.
2. Vérifier les quotas individuels.
3. Examiner les possibilités d'upgrade.
4. Vérifier si les coursiers existants peuvent absorber la demande supplémentaire.
5. Si tous les coursiers pertinents ont atteint le package maximal et que la demande reste supérieure à la capacité, examiner une augmentation de densité.
6. Si nécessaire, activer les mécanismes commerciaux complémentaires et le recrutement.

L'augmentation de densité proposée est de **5 % par étape**.

Cette augmentation doit être appliquée à la capacité de référence définie pour la commune, avec une règle d'arrondi explicite et une nouvelle évaluation après chaque étape.

Le système doit enregistrer :

- La capacité précédente.
- La nouvelle capacité.
- Le pourcentage appliqué.
- Le motif de l'augmentation.
- Les données de demande utilisées.
- La date de décision.
- L'autorité ou le mécanisme ayant validé la décision.

L'augmentation de densité ne doit pas devenir automatique sur la seule base d'une demande ponctuelle.

Elle doit être justifiée par une tendance ou une saturation suffisamment établie.

---

# 4. Gestion des coursiers

## 4.1. Profil du coursier

Chaque coursier possède un profil unique.

Informations principales :

- Identifiant.
- Nom et informations personnelles nécessaires.
- Coordonnées de contact.
- Statut de vérification.
- Moyen de transport.
- Documents requis.
- Commune de rattachement.
- Secteurs couverts.
- Groupe d'appartenance.
- Date d'intégration.
- Responsable de référence.
- Package actuel.
- État de disponibilité.
- Indicateurs de performance.
- Historique des livraisons.
- Historique des sanctions.
- Historique des souscriptions.

Les informations sensibles doivent être protégées et accessibles uniquement aux rôles autorisés.

## 4.2. États opérationnels

Le système doit distinguer clairement les états suivants :

| État | Signification |
|---|---|
| AVAILABLE | Disponible pour recevoir une offre |
| OFFER_PENDING | Une offre lui a été présentée et attend une réponse |
| ON_DELIVERY | Une livraison est en cours |
| UNAVAILABLE | Indisponibilité déclarée volontairement |
| QUOTA_EXHAUSTED | Quota d'offres utilisable épuisé |
| SUSPENDED | Suspension administrative ou disciplinaire |
| INACTIVE | Compte non opérationnel |

Les états doivent être contrôlés par le système.

Un coursier ne peut pas modifier arbitrairement un état qui dépend d'une opération en cours.

## 4.3. Indisponibilité volontaire

Le coursier peut déclarer son indisponibilité lorsqu'il ne souhaite pas recevoir de nouvelles offres.

Dans cet état :

- Aucune nouvelle offre ne doit lui être envoyée.
- Aucun quota ne doit être consommé.
- Il ne doit pas être considéré comme disponible dans les calculs de sélection.
- La période d'indisponibilité doit être historisée.
- Le système doit calculer les opportunités théoriques qu'il aurait pu recevoir pendant cette période.

L'indisponibilité volontaire ne doit pas être confondue avec une suspension disciplinaire.

Elle ne constitue pas une faute.

## 4.4. Disponibilité après livraison

Un coursier ayant accepté une livraison ne doit pas recevoir une nouvelle offre pendant l'exécution de celle-ci.

Le moteur doit prendre en compte :

- La durée prévisionnelle.
- La durée réelle.
- La confirmation de livraison.
- Les éventuels retards.
- La disponibilité déclarée après l'opération.

La fin effective de la livraison constitue un événement majeur de réévaluation de disponibilité.

Le système doit également éviter qu'un coursier soit sollicité alors qu'il est encore engagé dans une autre opération.

---

# 5. Organisation des groupes et responsables

## 5.1. Création d'un groupe

Un groupe est créé lorsqu'une organisation territoriale devient nécessaire.

Sa création doit dépendre :

- De la demande locale.
- De la capacité existante.
- De la densité autorisée.
- De la disponibilité de coursiers.
- Des secteurs à couvrir.
- Des besoins de supervision.

Un groupe ne doit pas être créé uniquement pour augmenter artificiellement le nombre de membres.

## 5.2. Désignation du responsable

Le responsable du groupe est le premier coursier dont la recommandation a effectivement conduit à la création du groupe.

Cette règle permet de reconnaître l'origine de la constitution du réseau local.

Le responsable est un interlocuteur opérationnel.

## 5.3. Responsabilités du responsable

Il doit notamment :

- Être le premier contact en cas de difficulté opérationnelle.
- Aider à comprendre les problèmes signalés.
- Faciliter la communication entre les membres.
- Signaler les problèmes de fonctionnement.
- Contribuer à la résolution des incidents.
- Orienter les nouveaux membres dans leur intégration.
- Signaler les difficultés territoriales.

## 5.4. Limites du responsable

Le responsable ne dispose pas :

- D'un droit de priorité sur les offres.
- D'un droit de modification des quotas des autres membres.
- D'un droit de sélection arbitraire des bénéficiaires.
- D'un pouvoir de modification de la distribution.
- D'un droit d'accès aux informations privées sans autorisation.

Le moteur de distribution reste seul responsable de l'attribution des offres.

## 5.5. Participation du responsable à la distribution

Une possibilité opérationnelle consiste à permettre au responsable de recevoir une offre lorsqu'une tentative précédente a échoué, à condition qu'il soit lui-même éligible.

Il doit alors respecter exactement les mêmes règles que les autres coursiers :

- Disponibilité.
- Compatibilité géographique.
- Capacité opérationnelle.
- Quota restant.
- Package applicable.
- Absence d'offre simultanée.
- Respect des règles de distribution.

L'acceptation d'une offre par le responsable consomme son propre quota ou crédit applicable.

Cette possibilité ne doit jamais devenir une priorité permanente.

---

# 6. Packages commerciaux

## 6.1. Principe général

Le système commercial repose sur des packages donnant accès à un volume mensuel d'opportunités de livraison.

Un package représente un droit à recevoir des propositions de livraison.

Il ne garantit pas :

- L'acceptation des offres.
- Le nombre de livraisons réellement effectuées.
- Un revenu minimal.
- Une répartition géographique uniforme.
- Une distribution quotidienne régulière.

Les offres sont distribuées en fonction de la demande et des contraintes opérationnelles.

## 6.2. Grille tarifaire officielle

La grille de référence est la suivante :

| Package | Prix mensuel | Volume contractuel | Compensation maximale |
|---|---:|---:|---:|
| Classic | 0 FCFA | 25 offres | 0 |
| Package 5 000 | 5 000 FCFA | 60 offres | 5 |
| Package 7 000 | 7 000 FCFA | 90 offres | 10 |
| Package 10 000 | 10 000 FCFA | 120 offres | 15 |
| Package 15 000 | 15 000 FCFA | 150 offres | 20 |
| Package 20 000 | 20 000 FCFA | 200 offres | 25 |

Le package Classic est gratuit.

Les packages payants vont de 5 000 à 20 000 FCFA.

Les valeurs de cette grille doivent être stockées dans une configuration commerciale versionnée.

Le système ne doit pas disperser ces montants et quotas sous forme de constantes dans plusieurs modules.

## 6.3. Package Classic

Le package Classic permet au coursier de recevoir jusqu'à 25 offres pendant son cycle mensuel.

Caractéristiques :

- Prix : gratuit.
- Quota : 25 offres.
- Compensation : aucune.
- Consommation : chaque offre effectivement présentée consomme une unité.
- Épuisement : aucune nouvelle offre lorsque le quota est entièrement consommé.
- Renouvellement : au début du prochain cycle applicable.

Lorsque les 25 offres sont consommées, le coursier doit attendre le renouvellement de son quota ou souscrire un package supérieur s'il remplit les conditions d'éligibilité.

Le package Classic ne génère aucun droit à compensation.

## 6.4. Packages payants

Les packages payants permettent de recevoir un volume supérieur d'opportunités.

Chaque package possède :

- Un prix.
- Un quota mensuel.
- Une compensation maximale.
- Une période de validité.
- Une date de début.
- Une date de fin.
- Un statut de souscription.
- Un historique de consommation.

Le système doit distinguer les droits contractuels du nombre réel d'offres distribuées.

## 6.5. Consommation d'une offre

Une offre est considérée comme consommée lorsqu'elle a effectivement été présentée au coursier.

La consommation intervient indépendamment de la réponse.

Ainsi :

- Offre acceptée : une unité consommée.
- Offre refusée : une unité consommée.
- Offre expirée sans réponse : une unité consommée si sa présentation effective est confirmée.
- Offre annulée avant présentation : aucune unité consommée.
- Offre jamais envoyée au coursier : aucune unité consommée.

Une tentative technique d'envoi qui n'a pas été présentée au coursier ne doit pas être facturée comme une opportunité.

La plateforme doit conserver une preuve de présentation.

## 6.6. Quotas individuels

Le quota est individuel.

Un groupe peut posséder une capacité globale calculée à partir des quotas et disponibilités de ses membres, mais il ne peut pas transférer librement le quota d'un coursier à un autre.

Le moteur doit donc gérer deux niveaux :

**Niveau individuel :**
- Quota contractuel.
- Offres consommées.
- Offres restantes.
- Compensation disponible.
- Crédits Direct Offers.
- Disponibilité.

**Niveau groupe :**
- Capacité cumulée.
- Disponibilité cumulée.
- Demande reçue.
- Offres distribuées.
- Charge opérationnelle.
- Capacité résiduelle.

---

# 7. Gestion des compensations

## 7.1. Définition

La compensation est un mécanisme commercial destiné à traiter les situations dans lesquelles un coursier payant n'a pas reçu l'intégralité de son volume contractuel en raison d'une insuffisance réelle de demande.

Elle ne constitue pas une récompense de performance.

Elle ne doit pas être utilisée pour compenser une indisponibilité volontaire ou une sanction.

## 7.2. Plafonds de compensation

Les plafonds sont définis dans la grille tarifaire :

| Package | Compensation maximale |
|---|---:|
| Classic | 0 |
| 5 000 FCFA | 5 offres |
| 7 000 FCFA | 10 offres |
| 10 000 FCFA | 15 offres |
| 15 000 FCFA | 20 offres |
| 20 000 FCFA | 25 offres |

Ces valeurs constituent les limites contractuelles de compensation associées à chaque package.

Elles ne sont pas automatiquement ajoutées au quota mensuel.

## 7.3. Origine d'un déficit

À la fin d'un cycle, le système doit distinguer plusieurs situations.

### Cas A : quota entièrement distribué

Le coursier a reçu toutes les offres prévues.

Aucune compensation n'est due.

### Cas B : demande insuffisante

Le coursier était disponible et éligible, mais le volume de demandes compatible avec sa zone et sa capacité ne permettait pas de lui présenter toutes les offres prévues.

Un déficit compensable peut être constitué, dans la limite du plafond du package.

### Cas C : indisponibilité volontaire

Le coursier a volontairement déclaré son indisponibilité.

Les offres qu'il aurait raisonnablement pu recevoir pendant cette période doivent être prises en compte dans le calcul de ses opportunités théoriques.

Il ne peut pas obtenir une compensation au titre d'opportunités qu'il a volontairement rendues impossibles.

### Cas D : suspension

Une suspension administrative ou disciplinaire ne doit pas être assimilée à une insuffisance de demande.

Les conséquences commerciales doivent dépendre des conditions contractuelles et du motif de suspension.

### Cas E : inéligibilité opérationnelle

Si le coursier ne pouvait pas recevoir une offre en raison de son propre état opérationnel, d'une incompatibilité géographique ou d'une contrainte de sécurité, cette opportunité ne doit pas être considérée automatiquement comme un déficit imputable à la plateforme.

## 7.4. Calcul du déficit compensable

Le système doit distinguer :

- Le quota contractuel.
- Les offres effectivement présentées.
- Les opportunités théoriques manquées pendant une indisponibilité volontaire.
- Les opportunités non distribuées en raison d'une insuffisance de demande.

Notations :

- `Q` : quota contractuel.
- `A` : offres effectivement présentées.
- `I` : opportunités théoriques raisonnablement attribuables au coursier pendant ses périodes d'indisponibilité volontaire.
- `Cmax` : plafond de compensation du package.

Formule conceptuelle :

`Déficit compensable = max(0, Q - A - I)`

Compensation potentielle :

`Compensation = min(Cmax, Déficit compensable)`

Cette formule est un modèle de référence. Le moteur doit calculer `I` à partir d'une simulation contrefactuelle de la distribution.

Il ne faut pas utiliser simplement le nombre total de demandes reçues pendant l'indisponibilité.

## 7.5. Simulation contrefactuelle

Pour calculer les opportunités théoriques manquées, le système doit simuler ce qui se serait produit si le coursier avait été disponible.

La simulation doit prendre en compte :

- Les demandes réellement reçues pendant la période.
- Leur compatibilité géographique.
- Les groupes éligibles.
- Les autres coursiers disponibles.
- Les quotas individuels.
- Les offres déjà en attente.
- Les livraisons en cours.
- Les durées prévisionnelles.
- Les règles de distribution.
- Les priorités opérationnelles.
- Les contraintes de capacité.

Le système doit éviter le double comptage.

Une demande unique ne peut pas être considérée comme une opportunité théorique pour plusieurs coursiers si les règles de distribution ne leur auraient pas permis de la recevoir.

La simulation doit être reproductible et historisée.

## 7.6. Distribution progressive des compensations

Les compensations doivent être distribuées progressivement.

La règle de distribution est un bloc de 5 offres.

Exemple :

Un coursier possède 15 offres de compensation potentielles.

Le système peut lui attribuer :

- Un premier bloc de 5.
- Un deuxième bloc de 5.
- Un troisième bloc de 5.

Chaque bloc doit être distribué lorsque la demande le permet.

La compensation ne doit pas être distribuée en une seule fois si cela risque de déséquilibrer le réseau.

Le moteur doit vérifier :

- La demande disponible.
- La capacité du groupe.
- Les quotas des autres coursiers.
- La disponibilité du bénéficiaire.
- L'équité globale.
- Les règles territoriales.

La distribution d'un bloc ne doit pas empêcher les autres coursiers d'obtenir leurs opportunités contractuelles normales.

## 7.7. Conservation des compensations

Les droits à compensation doivent être conservés dans un registre distinct.

Leur durée de validité et les éventuelles règles de report doivent être définies dans les conditions commerciales.

En attendant une règle contractuelle définitive, l'implémentation doit permettre de configurer :

- La durée de conservation.
- Le plafond de report.
- Les conditions d'expiration.
- Les règles de priorité entre plusieurs compensations.
- Le traitement d'un changement de package.

Le système ne doit jamais supprimer silencieusement un droit à compensation.

Toute expiration doit être enregistrée et justifiée.

---

# 8. Règle commerciale de souscription : ratio 1 pour 3

## 8.1. Principe

Y-Transit applique un objectif commercial de souscription selon lequel **sur chaque tranche de trois coursiers actifs, au moins un doit contracter un package payant**.

Cette règle contribue à l'équilibre économique du réseau.

Elle doit être appliquée en fonction :

- De la demande réelle.
- De la capacité territoriale.
- Des besoins opérationnels.
- Des possibilités de distribution.
- Des critères de performance.
- Des conditions de régulation.

Elle ne doit pas être appliquée mécaniquement sans tenir compte de la situation du territoire.

## 8.2. Calcul du ratio

Pour un groupe de `N` coursiers actifs, le nombre minimal théorique de souscripteurs payants est :

`Souscripteurs payants minimum = plafond(N / 3)`

Exemples :

| Coursiers actifs | Souscripteurs payants visés |
|---:|---:|
| 1 à 3 | 1 |
| 4 à 6 | 2 |
| 7 à 9 | 3 |
| 10 à 12 | 4 |
| 13 à 15 | 5 |

Le ratio doit être surveillé au niveau des groupes et de la commune.

La règle de calcul doit être configurable afin de tenir compte des groupes nouvellement constitués, des groupes incomplets et des contraintes de demande.

## 8.3. Application commerciale

Le système doit identifier les groupes qui ne respectent pas le ratio.

Il peut alors :

- Proposer un package aux coursiers éligibles.
- Identifier les coursiers susceptibles de supporter un volume supérieur.
- Déterminer si la demande justifie de nouvelles souscriptions.
- Adapter les recrutements.
- Éviter la constitution de groupes économiquement déséquilibrés.

Le ratio ne doit pas conduire à imposer un package payant à un coursier qui ne dispose pas de perspectives raisonnables d'utilisation.

## 8.4. Période d'intégration

Un nouveau coursier peut commencer avec le package Classic.

Le système peut observer son activité avant de lui proposer un package payant.

Cette période doit permettre d'évaluer :

- Sa disponibilité.
- Sa fiabilité.
- Son respect des règles.
- Sa capacité à effectuer les livraisons.
- La demande de son territoire.
- Son aptitude à recevoir davantage d'offres.

Les conditions et la durée de cette période doivent être configurables.

---

# 9. Mécanisme d'upgrade

## 9.1. Principe

Un coursier ne peut pas automatiquement passer à un package supérieur simplement parce qu'il souhaite payer davantage.

L'upgrade doit être déclenché par un besoin réel du réseau.

La demande doit justifier l'augmentation de capacité commerciale.

## 9.2. Conditions d'éligibilité

Le système doit examiner notamment :

- Le respect des délais.
- Le taux de livraison réussie.
- Le respect des CGU.
- L'absence de litiges graves non résolus.
- La qualité des interactions avec les clients.
- La régularité.
- La disponibilité.
- Le taux d'acceptation.
- La capacité à gérer un volume supplémentaire.

Les coursiers les plus conformes et les plus fiables doivent être privilégiés pour l'accès aux packages supérieurs.

## 9.3. Déclenchement

Le moteur de régulation peut proposer un upgrade lorsque :

1. La demande augmente.
2. Le réseau existant commence à atteindre sa capacité.
3. Des coursiers disposent encore d'une capacité commerciale et opérationnelle supplémentaire.
4. Ces coursiers satisfont aux critères de conformité.
5. L'augmentation du package permet de mieux absorber la demande.

## 9.4. Autorisation

L'upgrade doit être considéré comme une autorisation commerciale.

Le système doit distinguer :

- Coursier non éligible.
- Coursier éligible.
- Upgrade proposé.
- Upgrade accepté.
- Upgrade activé.
- Upgrade refusé.
- Upgrade suspendu.

L'autorisation d'upgrade ne garantit pas un volume de demandes.

Elle donne accès à un package supérieur dans les limites de la régulation.

## 9.5. Protection de l'équité

Le système doit empêcher qu'un coursier ayant un package supérieur monopolise les offres.

Le moteur doit continuer à considérer :

- Les quotas des autres membres.
- Les capacités des groupes.
- Les performances.
- Les disponibilités.
- Les contraintes géographiques.
- Les besoins de répartition.

---

# 10. Recommandation et recrutement de nouveaux coursiers

## 10.1. Principe

Le recrutement est un mécanisme d'augmentation de capacité.

Il doit être déclenché par la demande et non uniquement par la volonté individuelle de recruter.

Le système doit d'abord examiner les possibilités d'optimisation des ressources existantes.

## 10.2. Priorité aux recommandations

Lorsque le réseau nécessite de nouveaux coursiers, le système peut solliciter les membres existants pour recommander de nouvelles personnes.

Les invitations doivent privilégier les coursiers qui possèdent :

- Un bon historique de livraison.
- Une bonne conformité aux CGU.
- Une bonne fiabilité.
- Peu ou pas de litiges.
- Une participation régulière.
- Une bonne connaissance du territoire.

## 10.3. Recrutement exceptionnel

En cas de besoin urgent, le système peut élargir les critères d'invitation.

Cependant, les candidats doivent au minimum respecter les conditions de sécurité, de vérification et de conformité applicables.

Un coursier ayant des sanctions graves actives ou des litiges sérieux non résolus ne doit pas bénéficier automatiquement d'un droit de recommandation.

## 10.4. Validation des recommandations

Une recommandation ne signifie pas une admission automatique.

Le système doit vérifier :

- L'identité du candidat.
- Les informations requises.
- Les documents.
- La zone de couverture.
- La capacité disponible.
- Les besoins territoriaux.
- Les conditions d'intégration.

## 10.5. Relation entre recommandation et upgrade

Le moteur doit arbitrer entre deux moyens d'augmenter la capacité :

**Option A : augmentation des packages existants**

À privilégier lorsque les coursiers déjà présents peuvent absorber la demande supplémentaire.

**Option B : recrutement**

À privilégier lorsque les capacités existantes ne suffisent plus, même après les possibilités raisonnables d'upgrade.

La décision doit être justifiée par les données de capacité et de demande.

---

# 11. Produit Direct Offers

## 11.1. Définition

Direct Offers est un produit commercial prépayé permettant à un coursier d'acquérir un volume supplémentaire d'opportunités de livraison sans expiration mensuelle.

Il constitue un mécanisme distinct des packages mensuels.

Le produit répond notamment à une situation dans laquelle :

- La commune atteint sa densité autorisée.
- Les coursiers éligibles ont atteint le package mensuel maximal.
- La demande continue d'augmenter.
- Le réseau nécessite une capacité commerciale supplémentaire.

## 11.2. Principe de fonctionnement

Le coursier achète un volume d'opportunités.

Ces crédits restent disponibles jusqu'à leur consommation complète, sans limite de durée prédéfinie.

Chaque offre effectivement présentée consomme un crédit Direct Offers.

Une offre refusée ou expirée après présentation consomme également un crédit.

Une offre annulée avant présentation ne consomme aucun crédit.

## 11.3. Séparation des comptes

Les crédits Direct Offers doivent être enregistrés dans un registre indépendant.

Ils ne doivent pas être mélangés avec :

- Le quota mensuel.
- Les compensations.
- Les quotas gratuits.
- Les droits contractuels d'un package.

Le système doit conserver :

- Le volume acheté.
- Le prix payé.
- La date d'achat.
- Le volume consommé.
- Le volume restant.
- L'historique des offres.
- Les remboursements éventuels.
- Les corrections administratives.

## 11.4. Absence d'expiration

Les crédits Direct Offers n'ont pas de date limite d'utilisation.

Ils restent disponibles jusqu'à leur consommation complète ou jusqu'à un traitement exceptionnel prévu contractuellement.

Le système ne doit pas les supprimer au renouvellement d'un package mensuel.

## 11.5. Absence de priorité absolue

L'achat de Direct Offers ne doit pas permettre de contourner les règles de distribution.

Le coursier reste soumis :

- À la disponibilité.
- À la compatibilité géographique.
- Aux contraintes de livraison.
- Aux limites de charge.
- Aux règles d'équité.
- À la régulation territoriale.
- Aux exigences de conformité.

Direct Offers augmente le volume commercial mobilisable, mais ne garantit ni priorité absolue ni distribution immédiate.

## 11.6. Paramétrage

Le prix, le volume acheté, les éventuelles catégories de crédits et les modalités de remboursement doivent être configurables.

Aucun tarif ou volume supplémentaire ne doit être considéré comme validé tant qu'il n'a pas été défini dans la grille commerciale officielle.

---

# 12. Moteur de distribution des offres

## 12.1. Principe fondamental

Chaque demande doit être proposée à un seul coursier à la fois.

Le système ne doit pas envoyer simultanément la même offre à tous les membres d'un groupe.

Cette règle permet :

- D'éviter les conflits d'acceptation.
- De maîtriser la consommation des quotas.
- De préserver l'équité.
- De limiter les acceptations concurrentes.
- De contrôler précisément l'historique.

## 12.2. Étapes de distribution

Le processus standard est le suivant :

1. Réception de la demande.
2. Validation des informations.
3. Détermination du territoire.
4. Identification des groupes compatibles.
5. Vérification de la capacité des groupes.
6. Identification des coursiers éligibles.
7. Classement selon les critères de distribution.
8. Sélection d'un coursier.
9. Création d'une offre individuelle.
10. Présentation de l'offre.
11. Attente de la réponse.
12. Acceptation, refus ou expiration.
13. Mise à jour des quotas.
14. Nouvelle tentative si nécessaire.
15. Affectation définitive après acceptation.

## 12.3. Critères d'éligibilité

Un coursier doit satisfaire simultanément aux conditions applicables :

- Compte actif.
- Absence de suspension.
- Disponibilité.
- Compatibilité géographique.
- Compatibilité avec le type de livraison.
- Absence d'offre en attente.
- Absence de livraison incompatible en cours.
- Quota disponible ou crédit applicable.
- Respect des règles opérationnelles.
- Capacité à effectuer la livraison.

## 12.4. Classement des candidats

Après filtrage, le système peut classer les coursiers selon plusieurs critères.

Exemples :

- Distance au point de collecte.
- Temps de déplacement estimé.
- Compatibilité avec la destination.
- Disponibilité.
- Charge opérationnelle.
- Historique de fiabilité.
- Répartition des opportunités.
- Capacité restante.
- Historique de distribution récente.

Le classement ne doit pas se réduire au package.

Le package détermine la capacité contractuelle ; il ne doit pas constituer à lui seul le critère de sélection.

## 12.5. Une seule offre en attente

Un coursier ne peut recevoir qu'une seule offre en attente à la fois.

Tant que cette offre n'a pas été résolue, il ne peut pas recevoir une autre offre.

Le moteur doit utiliser une protection transactionnelle pour éviter deux envois simultanés à la suite de traitements concurrents.

## 12.6. Délai de réponse

Chaque offre doit avoir une durée de validité configurable.

Si le coursier ne répond pas dans le délai :

- L'offre passe à l'état expiré.
- Le quota applicable est consommé si la présentation a été confirmée.
- Le coursier redevient éligible selon son état opérationnel.
- La demande est transmise au prochain candidat.

La durée de réponse doit être définie selon le contexte opérationnel.

## 12.7. Refus

Lorsqu'un coursier refuse une offre :

- Le refus est enregistré.
- Le quota applicable est consommé.
- La demande reste ouverte.
- Le moteur sélectionne un autre coursier.
- Le coursier peut recevoir une nouvelle offre ultérieurement s'il reste éligible.

## 12.8. Expiration

Une expiration doit être distinguée d'un refus volontaire.

Elle peut résulter :

- D'une absence de réponse.
- D'une défaillance de communication.
- D'une expiration technique.
- D'une invalidation de l'offre par le système.

La cause exacte doit être historisée.

## 12.9. Acceptation

Lorsqu'un coursier accepte une offre :

- La demande lui est affectée.
- L'offre est verrouillée.
- Les autres tentatives sont interdites.
- Le statut du coursier passe à ON_DELIVERY.
- Le suivi opérationnel commence.
- Le système conserve la référence de l'offre acceptée.

## 12.10. Échec de distribution

Si aucun coursier n'est éligible :

- La demande passe dans une file d'attente.
- Le motif d'absence de candidat est enregistré.
- Le système peut réévaluer périodiquement la situation.
- Une escalade peut être déclenchée.
- Une autre zone ou un autre groupe peut être examiné si les règles territoriales le permettent.

Une demande ne doit pas être déclarée impossible uniquement parce que le premier groupe est saturé.

---

# 13. Gestion des livraisons

## 13.1. Types de livraison

Y-Transit doit distinguer trois niveaux principaux :

### Livraison intradépartementale

La livraison s'effectue à l'intérieur d'un même département.

### Livraison interdépartementale

La livraison relie deux départements distincts.

### Livraison régionale

La livraison relève d'un périmètre régional défini par la configuration territoriale.

La définition exacte du périmètre régional doit être centralisée dans le référentiel géographique.

## 13.2. Livraisons à plusieurs étapes

Les livraisons longues peuvent nécessiter plusieurs relais.

Une livraison peut alors être décomposée en plusieurs segments.

Chaque segment possède :

- Un point de départ.
- Un point d'arrivée.
- Un coursier affecté.
- Un groupe responsable.
- Une durée estimée.
- Un état.
- Un historique.

Le transfert entre deux coursiers doit être explicitement confirmé.

Le colis ne doit jamais être considéré comme transféré uniquement parce qu'un premier coursier a déclaré avoir terminé son trajet.

## 13.3. États d'une livraison

États de référence :

- CREATED.
- VALIDATED.
- PENDING_DISPATCH.
- OFFERING.
- ASSIGNED.
- PICKUP_PENDING.
- PICKED_UP.
- IN_TRANSIT.
- RELAY_PENDING.
- RELAYED.
- DELIVERY_PENDING.
- DELIVERED.
- FAILED.
- CANCELLED.
- DISPUTED.

Les transitions doivent être contrôlées par le moteur.

Un acteur ne peut pas modifier librement l'état d'une livraison.

## 13.4. Historique

Chaque changement d'état doit enregistrer :

- L'identifiant de la livraison.
- L'ancien état.
- Le nouvel état.
- L'acteur.
- La date.
- Le motif.
- Les données complémentaires.
- La source de l'événement.

## 13.5. Durées et estimation

Le moteur doit estimer la durée d'une livraison en tenant compte :

- De la distance.
- Du moyen de transport.
- Du trafic lorsqu'une source fiable est disponible.
- Des conditions d'accès.
- Des temps d'attente.
- Des relais éventuels.
- Des contraintes locales.

Les estimations doivent être conservées pour comparaison avec les durées réelles.

---

# 14. Gestion des performances et de la conformité

## 14.1. Objectif

Le réseau doit être capable de distinguer les coursiers fiables des coursiers qui présentent des risques opérationnels.

Les performances doivent contribuer aux décisions d'upgrade, de recommandation, de maintien dans le réseau et de suspension.

## 14.2. Indicateurs

Indicateurs possibles :

- Taux de livraison réussie.
- Taux de livraison dans les délais.
- Taux d'annulation.
- Taux de refus.
- Taux d'offres expirées.
- Nombre de réclamations.
- Nombre de litiges.
- Nombre de sanctions.
- Régularité de disponibilité.
- Respect des procédures.
- Satisfaction client.

## 14.3. Indice de fiabilité

Le système peut produire un indice de fiabilité.

Cet indice doit être calculé à partir de données vérifiables.

Il ne doit pas reposer uniquement sur les évaluations subjectives.

Les indicateurs doivent être pondérés selon leur importance et leur pertinence.

Les événements graves doivent pouvoir entraîner des restrictions spécifiques indépendamment de la moyenne globale.

## 14.4. Votes et évaluations

Les clients peuvent évaluer les prestations.

Les évaluations doivent être associées à une livraison vérifiée.

Le système doit prévoir des mécanismes contre :

- Les évaluations frauduleuses.
- Les évaluations multiples artificielles.
- Les représailles.
- Les manipulations.
- Les commentaires abusifs.

## 14.5. Sanctions

Les sanctions doivent être graduées.

États possibles :

1. Avertissement.
2. Restriction temporaire.
3. Suspension des offres.
4. Suspension administrative.
5. Exclusion définitive.

Chaque sanction doit avoir :

- Un motif.
- Une date.
- Une durée éventuelle.
- Une autorité décisionnaire.
- Des éléments justificatifs.
- Un historique.
- Une possibilité de contestation selon les règles applicables.

---

# 15. Indice de santé des groupes

## 15.1. Objectif

Chaque groupe doit posséder un indicateur de santé opérationnelle.

Cet indicateur permet au moteur de régulation de détecter les déséquilibres.

## 15.2. Variables

L'indice peut prendre en compte :

- Demande reçue.
- Offres distribuées.
- Taux d'acceptation.
- Taux de livraison réussie.
- Respect des délais.
- Disponibilité réelle.
- Nombre de coursiers actifs.
- Capacité cumulée.
- Quotas restants.
- Litiges.
- Incidents.
- Ratio de souscripteurs payants.
- Saturation.

## 15.3. Interprétation

Le système peut identifier plusieurs situations :

- Groupe équilibré.
- Groupe sous-utilisé.
- Groupe sous-dimensionné.
- Groupe surchargé.
- Groupe présentant un risque qualité.
- Groupe commercialement déséquilibré.
- Groupe nécessitant une réorganisation.

## 15.4. Décisions possibles

Selon la situation, le moteur peut :

- Maintenir l'organisation actuelle.
- Proposer un upgrade.
- Recommander un recrutement.
- Réorganiser les secteurs.
- Réévaluer la densité.
- Suspendre temporairement certaines admissions.
- Déclencher une vérification administrative.

L'indice de santé ne doit pas déclencher automatiquement une sanction.

Il constitue un outil d'aide à la régulation.

---

# 16. Prévision de la demande

## 16.1. Objectif

Y-Transit doit progressivement développer une capacité de prévision.

Le système doit anticiper les périodes de forte activité afin d'éviter les saturations.

## 16.2. Données utilisées

- Historique des demandes.
- Répartition géographique.
- Jour de la semaine.
- Période du mois.
- Saisonnalité.
- Activité commerciale.
- Événements locaux connus.
- Historique des délais.
- Capacité des groupes.
- Disponibilité des coursiers.

## 16.3. Prévisions

Le système peut produire :

- Demande prévisionnelle par commune.
- Demande prévisionnelle par secteur.
- Capacité nécessaire.
- Capacité disponible.
- Risque de saturation.
- Besoin potentiel de recrutement.
- Besoin potentiel d'upgrade.
- Prévision de distribution des compensations.

## 16.4. Utilisation

Les prévisions doivent alimenter les décisions du moteur de régulation.

Elles ne doivent pas remplacer les données réelles.

Une prévision doit toujours être identifiée comme telle et accompagnée de son niveau de confiance.

---

# 17. API et intégration des applications partenaires

## 17.1. Principe

Y-Transit expose une API indépendante.

Les applications partenaires n'ont pas accès directement à la base de données interne.

Elles communiquent exclusivement par les interfaces autorisées.

## 17.2. Authentification

Chaque application partenaire doit posséder :

- Un identifiant.
- Un secret ou mécanisme d'authentification.
- Des permissions.
- Des limites d'utilisation.
- Un état d'activation.

Les secrets ne doivent jamais être stockés en clair.

Les échanges doivent être chiffrés.

## 17.3. Isolation

Une application ne peut pas consulter les données d'une autre application.

Chaque demande doit être associée à son application d'origine.

Toutes les opérations doivent vérifier le propriétaire de la ressource.

## 17.4. Endpoints fonctionnels

Les routes ci-dessous constituent une proposition de contrat REST. Les chemins exacts pourront être adaptés pendant l'implémentation.

### Applications

- `POST /api/v1/partners`
- `GET /api/v1/partners/me`
- `PATCH /api/v1/partners/me`
- `GET /api/v1/partners/me/permissions`

### Livraisons

- `POST /api/v1/deliveries`
- `GET /api/v1/deliveries/{delivery_id}`
- `GET /api/v1/deliveries`
- `POST /api/v1/deliveries/{delivery_id}/cancel`
- `GET /api/v1/deliveries/{delivery_id}/history`

### Coursiers

- `GET /api/v1/couriers/{courier_id}/public-profile`
- `GET /api/v1/deliveries/{delivery_id}/courier`

Les informations personnelles non nécessaires ne doivent pas être exposées.

### Suivi

- `GET /api/v1/deliveries/{delivery_id}/tracking`
- `GET /api/v1/deliveries/{delivery_id}/status`

### Webhooks

- `POST /api/v1/webhooks`
- `GET /api/v1/webhooks`
- `DELETE /api/v1/webhooks/{webhook_id}`

## 17.5. Création d'une demande

La création d'une demande doit contenir les informations nécessaires :

- Référence externe.
- Identifiant de l'application partenaire.
- Point de collecte.
- Point de livraison.
- Coordonnées géographiques si disponibles.
- Informations sur le colis.
- Contraintes particulières.
- Informations de contact nécessaires.
- Instructions de livraison.
- Type de livraison.
- Métadonnées autorisées.

Le système doit valider les données avant de déclencher la distribution.

## 17.6. Idempotence

La création d'une livraison doit supporter une clé d'idempotence.

Une application qui répète une requête à cause d'un problème réseau ne doit pas créer plusieurs livraisons identiques.

La clé doit être conservée pendant une période configurable.

## 17.7. Webhooks

Les applications peuvent recevoir des notifications lorsque :

- Une demande est validée.
- Une demande entre en distribution.
- Un coursier accepte.
- Un coursier est affecté.
- Une livraison est prise en charge.
- Une livraison change de statut.
- Une livraison est terminée.
- Une livraison échoue.
- Une livraison est annulée.
- Un incident nécessite une action.

Les webhooks doivent être signés et vérifiables.

Le système doit prévoir les nouvelles tentatives en cas d'échec de livraison du webhook.

## 17.8. Contrat de réponse

Les réponses API doivent être structurées de manière cohérente.

Chaque réponse doit contenir, selon le contexte :

- Un indicateur de succès.
- Un code de résultat.
- Les données.
- Un message explicatif.
- Un identifiant de requête.
- Les informations d'erreur éventuelles.

Les erreurs doivent être documentées et stables.

---

# 18. Architecture technique recommandée

## 18.1. Architecture générale

Y-Transit doit être conçu comme une application backend modulaire.

Une architecture modulaire monolithique constitue une bonne base initiale.

Elle permet de séparer clairement les domaines sans imposer immédiatement les coûts opérationnels d'une architecture distribuée en microservices.

Les domaines peuvent ensuite être extraits en services indépendants si la charge et les besoins l'exigent.

## 18.2. Couches

Architecture recommandée :

1. API Gateway.
2. Couche d'authentification et d'autorisation.
3. Couche applicative.
4. Domaines métier.
5. Moteur de régulation.
6. Moteur de distribution.
7. Moteur commercial.
8. Couche de persistance.
9. Système d'événements.
10. Système de notifications.
11. Supervision et observabilité.

## 18.3. Persistance

Une base relationnelle doit conserver les données transactionnelles.

PostgreSQL constitue une option adaptée.

Elle doit gérer notamment :

- Les comptes.
- Les applications.
- Les coursiers.
- Les groupes.
- Les territoires.
- Les packages.
- Les souscriptions.
- Les quotas.
- Les offres.
- Les livraisons.
- Les historiques.
- Les compensations.
- Les crédits Direct Offers.
- Les sanctions.
- Les événements.

Les données géographiques peuvent être gérées avec PostGIS.

## 18.4. Cache et files de tâches

Redis peut être utilisé pour :

- Les états temporaires.
- Les verrous distribués.
- Les files de tâches.
- Les sessions.
- Les compteurs non transactionnels.
- Les caches géographiques.
- Les notifications temporaires.

Le cache ne doit jamais être considéré comme la source de vérité des quotas ou des paiements.

## 18.5. Traitements asynchrones

Les opérations longues doivent être exécutées de manière asynchrone.

Exemples :

- Distribution d'offres.
- Envoi de notifications.
- Webhooks.
- Calcul des performances.
- Prévisions.
- Calcul des compensations.
- Simulation contrefactuelle.
- Agrégation des indicateurs.

Les traitements doivent être idempotents et résistants aux reprises.

## 18.6. Transactions

Les opérations suivantes nécessitent une protection transactionnelle :

- Consommation d'un quota.
- Création d'une offre.
- Affectation d'une livraison.
- Acceptation d'une offre.
- Achat de crédits.
- Débit d'un crédit Direct Offers.
- Création d'un droit à compensation.
- Activation d'un package.

Il faut empêcher les doubles consommations et les affectations concurrentes.

## 18.7. Architecture événementielle

Les événements métier peuvent inclure :

- `DeliveryCreated`
- `DeliveryValidated`
- `DeliveryDispatchStarted`
- `OfferCreated`
- `OfferPresented`
- `OfferAccepted`
- `OfferRejected`
- `OfferExpired`
- `CourierUnavailable`
- `CourierAvailable`
- `DeliveryAssigned`
- `DeliveryPickedUp`
- `DeliveryCompleted`
- `DeliveryCancelled`
- `PackagePurchased`
- `PackageActivated`
- `QuotaConsumed`
- `CompensationCalculated`
- `CompensationGranted`
- `DirectOffersPurchased`
- `DensityIncreased`
- `CourierRecommended`
- `CourierApproved`
- `CourierSuspended`

Les événements doivent posséder des identifiants uniques et des horodatages.

---

# 19. Modèle de données fonctionnel

Le schéma suivant constitue une base conceptuelle. Il ne représente pas encore un schéma SQL définitif.

## 19.1. Entités principales

### PartnerApplication

Représente une application externe.

Attributs :

- id
- name
- client_identifier
- credentials_reference
- permissions
- status
- created_at
- updated_at

### Region

Représente une région administrative.

Attributs :

- id
- name
- country_code

### Department

Représente un département.

Attributs :

- id
- region_id
- name

### Commune

Représente une commune.

Attributs :

- id
- department_id
- name
- population_estimate
- area
- geometry
- density_limit
- operational_capacity
- demand_index
- saturation_index

### OperationalSector

Représente un secteur interne à une commune.

Attributs :

- id
- commune_id
- name
- geometry
- accessibility_index
- activity_index

### Courier

Représente un coursier.

Attributs :

- id
- identity_data
- contact_data
- verification_status
- transport_type
- commune_id
- group_id
- operational_status
- performance_score
- trust_level
- created_at

### CourierGroup

Représente un groupe.

Attributs :

- id
- commune_id
- leader_courier_id
- name
- status
- operational_capacity
- commercial_capacity
- health_index
- created_at

### GroupSector

Associe un groupe à un ou plusieurs secteurs.

Attributs :

- group_id
- sector_id
- coverage_status

### CourierPackage

Représente la définition d'un package commercial.

Attributs :

- id
- name
- price
- monthly_quota
- compensation_cap
- validity_duration
- active
- version

### PackageSubscription

Représente la souscription d'un coursier.

Attributs :

- id
- courier_id
- package_id
- start_date
- end_date
- status
- payment_reference
- contract_version

### QuotaLedger

Registre des mouvements de quotas.

Attributs :

- id
- courier_id
- subscription_id
- movement_type
- quantity
- reference
- created_at

### CompensationLedger

Registre des droits à compensation.

Attributs :

- id
- courier_id
- subscription_id
- potential_amount
- granted_amount
- consumed_amount
- remaining_amount
- calculation_reference
- status

### DirectOffersAccount

Compte de crédits prépayés.

Attributs :

- id
- courier_id
- purchased_quantity
- consumed_quantity
- remaining_quantity
- total_amount
- status

### DirectOffersTransaction

Mouvement individuel de crédits.

Attributs :

- id
- account_id
- transaction_type
- quantity
- amount
- reference
- created_at

### Delivery

Représente une demande de livraison.

Attributs :

- id
- partner_application_id
- external_reference
- pickup_location
- delivery_location
- delivery_type
- status
- estimated_duration
- actual_duration
- created_at
- completed_at

### DeliverySegment

Représente un segment d'une livraison à plusieurs étapes.

Attributs :

- id
- delivery_id
- sequence
- pickup_location
- destination_location
- courier_id
- status
- estimated_duration
- actual_duration

### DeliveryOffer

Représente une offre présentée à un coursier.

Attributs :

- id
- delivery_id
- courier_id
- offer_status
- presented_at
- expires_at
- responded_at
- quota_source
- quota_consumed
- rejection_reason

### CourierAvailabilityHistory

Historique des disponibilités.

Attributs :

- id
- courier_id
- previous_status
- new_status
- start_at
- end_at
- reason

### CompensationSimulation

Enregistre une simulation contrefactuelle.

Attributs :

- id
- courier_id
- subscription_id
- period_start
- period_end
- actual_offers
- theoretical_missed_opportunities
- estimated_demand_shortfall
- calculated_compensation
- simulation_version
- created_at

### Recommendation

Représente une recommandation de recrutement.

Attributs :

- id
- recommending_courier_id
- candidate_reference
- commune_id
- status
- created_at

### CourierSanction

Représente une sanction.

Attributs :

- id
- courier_id
- sanction_type
- reason
- start_date
- end_date
- status
- authority_reference

### AuditEvent

Journalise les actions importantes.

Attributs :

- id
- actor_type
- actor_id
- action
- entity_type
- entity_id
- previous_state
- new_state
- reason
- timestamp
- correlation_id

---

# 20. Gestion financière et comptable

## 20.1. Séparation des registres

Le système doit distinguer les différents types de droits et de mouvements financiers.

Au minimum :

1. Souscriptions mensuelles.
2. Quotas contractuels.
3. Consommation des quotas.
4. Droits à compensation.
5. Consommation des compensations.
6. Achats Direct Offers.
7. Consommation des crédits Direct Offers.
8. Remboursements.
9. Ajustements administratifs.

## 20.2. Journalisation

Chaque mouvement doit posséder :

- Un identifiant.
- Une référence métier.
- Un acteur.
- Une date.
- Une quantité.
- Une origine.
- Un motif.
- Un état.

Les mouvements historiques ne doivent pas être supprimés ou modifiés silencieusement.

Les corrections doivent être effectuées par des opérations compensatoires.

## 20.3. Cohérence des quotas

Le système doit garantir qu'une offre ne consomme jamais simultanément deux sources de crédits.

Lorsqu'une offre est présentée, une source de consommation doit être identifiée :

- Quota mensuel.
- Compensation.
- Direct Offers.

L'ordre de consommation doit être déterminé par une règle commerciale explicite et versionnée.

En particulier, les compensations ne doivent pas être confondues avec le quota mensuel normal.

## 20.4. Paiements

Les paiements doivent être intégrés par l'intermédiaire d'un fournisseur de paiement compatible avec les marchés ciblés.

Le système doit gérer :

- Paiement initié.
- Paiement confirmé.
- Paiement échoué.
- Paiement annulé.
- Remboursement.
- Vérification du paiement.
- Réconciliation.

Une souscription ne doit être activée qu'après confirmation fiable du paiement lorsque le package est payant.

---

# 21. Sécurité et protection des données

## 21.1. Authentification

Les utilisateurs, coursiers, administrateurs et applications partenaires doivent disposer de mécanismes d'authentification adaptés à leur rôle.

## 21.2. Autorisation

Le système doit appliquer un contrôle d'accès fondé sur les rôles et les ressources.

Exemples de rôles :

- Administrateur global.
- Responsable opérationnel.
- Gestionnaire territorial.
- Responsable de groupe.
- Coursier.
- Application partenaire.
- Service automatisé.

## 21.3. Isolation des partenaires

Les applications partenaires ne doivent pas pouvoir :

- Consulter les données d'autres partenaires.
- Modifier les packages.
- Modifier les quotas.
- Affecter directement un coursier.
- Modifier les règles de régulation.
- Accéder aux données administratives internes.

## 21.4. Protection des données

Les données personnelles doivent être limitées à ce qui est nécessaire.

Les informations sensibles doivent être protégées par des contrôles d'accès.

Les secrets d'authentification doivent être chiffrés ou stockés dans un gestionnaire de secrets adapté.

## 21.5. Journal d'audit

Les opérations sensibles doivent être journalisées.

Exemples :

- Modification d'un package.
- Attribution d'une compensation.
- Modification d'un quota.
- Augmentation de densité.
- Suspension d'un coursier.
- Changement de responsable.
- Modification d'une règle de distribution.
- Ajustement financier.

---

# 22. Supervision et administration

## 22.1. Tableau de bord global

L'administration doit pouvoir consulter :

- Nombre de coursiers inscrits.
- Nombre de coursiers actifs.
- Nombre de groupes.
- Nombre de communes couvertes.
- Nombre de demandes.
- Nombre de livraisons en cours.
- Nombre de livraisons terminées.
- Nombre de demandes en attente.
- Nombre de coursiers indisponibles.
- Nombre de coursiers suspendus.
- Répartition des packages.
- Volumes de compensation.
- Volumes Direct Offers.
- Indicateurs de performance.

## 22.2. Tableau de bord territorial

Pour chaque commune :

- Nombre de groupes.
- Nombre de coursiers.
- Répartition par secteur.
- Demande historique.
- Demande actuelle.
- Capacité estimée.
- Capacité disponible.
- Indice de saturation.
- Ratio commercial.
- Besoin éventuel d'upgrade.
- Besoin éventuel de recrutement.

## 22.3. Tableau de bord des groupes

Pour chaque groupe :

- Membres.
- Responsable.
- Coursiers actifs.
- Coursiers indisponibles.
- Packages.
- Capacité cumulée.
- Offres reçues.
- Offres distribuées.
- Livraisons terminées.
- Litiges.
- Indice de santé.

## 22.4. Tableau de bord des coursiers

Pour chaque coursier :

- Package actuel.
- Quota contractuel.
- Offres consommées.
- Offres restantes.
- Compensation disponible.
- Direct Offers disponibles.
- État opérationnel.
- Performance.
- Historique.
- Éligibilité à l'upgrade.
- État de conformité.

## 22.5. Supervision des décisions

L'administration doit pouvoir consulter les raisons d'une décision automatique.

Exemples :

- Pourquoi un coursier a-t-il reçu une offre ?
- Pourquoi un autre a-t-il été écarté ?
- Pourquoi un groupe a-t-il été considéré comme saturé ?
- Pourquoi une compensation a-t-elle été accordée ?
- Pourquoi une compensation a-t-elle été refusée ?
- Pourquoi un upgrade a-t-il été autorisé ?
- Pourquoi une augmentation de densité a-t-elle été déclenchée ?

Une décision importante doit toujours être accompagnée d'un motif exploitable.

---

# 23. Notifications

Le système doit disposer d'un mécanisme centralisé de notification.

Canaux possibles :

- Notifications mobiles.
- SMS.
- Email.
- Notifications internes.
- Webhooks partenaires.

Événements notifiables :

- Nouvelle offre.
- Offre acceptée.
- Offre refusée.
- Offre expirée.
- Livraison affectée.
- Changement de statut.
- Livraison terminée.
- Incident.
- Modification de package.
- Confirmation de paiement.
- Quota bientôt épuisé.
- Quota épuisé.
- Compensation calculée.
- Compensation disponible.
- Proposition d'upgrade.
- Invitation à recommander un coursier.
- Suspension ou réintégration.

Les notifications ne doivent pas être considérées comme des preuves de transaction.

L'état réel doit rester enregistré dans la base de données.

---

# 24. Moteur de régulation central

## 24.1. Rôle

Le moteur de régulation est responsable de la cohérence générale du réseau.

Il doit coordonner les règles territoriales, opérationnelles, commerciales et qualitatives.

Il ne doit pas fonctionner comme un simple ensemble de conditions indépendantes.

Ses décisions doivent être cohérentes à l'échelle :

- Du coursier.
- Du groupe.
- De la commune.
- Du département.
- De la région.
- Du réseau global.

## 24.2. Cycle de régulation

Le cycle général est le suivant :

1. Collecter les données d'activité.
2. Évaluer la demande.
3. Évaluer la capacité réelle.
4. Détecter les déséquilibres.
5. Vérifier les contraintes territoriales.
6. Évaluer les packages.
7. Identifier les coursiers éligibles à un upgrade.
8. Évaluer les besoins de recrutement.
9. Vérifier le ratio commercial.
10. Évaluer les compensations.
11. Vérifier la densité.
12. Déterminer les actions possibles.
13. Prioriser les actions.
14. Enregistrer la décision.
15. Mesurer ses effets.

## 24.3. Ordre de priorité des mécanismes

Lorsque la demande dépasse la capacité actuelle, le moteur doit examiner les actions dans un ordre cohérent :

1. Optimisation de la distribution.
2. Réévaluation des disponibilités.
3. Mobilisation des capacités disponibles dans les groupes compatibles.
4. Proposition d'upgrade aux coursiers éligibles.
5. Réorganisation territoriale si nécessaire.
6. Activation des mécanismes Direct Offers lorsque les conditions commerciales sont réunies.
7. Augmentation de densité par étape de 5 % lorsque les conditions sont réunies.
8. Recommandation et recrutement de nouveaux coursiers.
9. Création ou réorganisation de groupes.

Cet ordre constitue une stratégie générale. Le moteur doit pouvoir traiter les contraintes de sécurité ou d'urgence en priorité lorsqu'elles l'exigent.

## 24.4. Décisions explicables

Toute décision de régulation doit posséder :

- Un identifiant.
- Un type.
- Un contexte.
- Les données utilisées.
- Les règles appliquées.
- Le résultat.
- Un motif.
- Un horodatage.
- Une version du moteur.

Le système doit permettre de reproduire une décision à partir des données et de la version de règles utilisées.

---

# 25. Gestion des erreurs et des incidents

Le système doit prévoir des mécanismes pour les situations suivantes :

- Perte de connexion avec un coursier.
- Échec d'envoi d'une notification.
- Réponse reçue après expiration.
- Acceptations concurrentes.
- Double soumission d'une demande.
- Double consommation de quota.
- Paiement confirmé tardivement.
- Livraison abandonnée.
- Coursier indisponible après acceptation.
- Adresse invalide.
- Demande incompatible avec le réseau.
- Absence de coursier éligible.
- Défaillance d'un service externe.

Chaque incident doit être enregistré.

Le système doit distinguer :

- Les erreurs métier.
- Les erreurs techniques.
- Les erreurs de communication.
- Les incidents opérationnels.
- Les incidents de sécurité.

Les mécanismes de reprise doivent éviter les doubles affectations et les doubles consommations.

---

# 26. Observabilité et indicateurs techniques

La plateforme doit fournir des indicateurs techniques permettant de surveiller sa stabilité.

Indicateurs :

- Disponibilité de l'API.
- Temps moyen de réponse.
- Temps de traitement des demandes.
- Temps de distribution.
- Taille des files d'attente.
- Nombre de tentatives.
- Taux d'erreur.
- Nombre de webhooks échoués.
- Retards de traitement.
- Temps de réponse des bases de données.
- Utilisation des ressources.
- État des tâches asynchrones.

Chaque requête importante doit pouvoir être suivie à travers un identifiant de corrélation.

Les journaux doivent permettre de reconstruire le parcours complet d'une demande de livraison.

---

# 27. Tests et validation

## 27.1. Tests unitaires

Chaque domaine doit posséder des tests unitaires.

Priorités :

- Calcul des quotas.
- Consommation des offres.
- Calcul des compensations.
- Calcul du ratio commercial.
- Éligibilité à l'upgrade.
- Éligibilité à la distribution.
- Gestion des disponibilités.
- Transitions des livraisons.
- Calcul de densité.

## 27.2. Tests d'intégration

Vérifier :

- Création d'une livraison par une application partenaire.
- Distribution d'une offre.
- Acceptation d'une offre.
- Refus d'une offre.
- Expiration.
- Consommation du quota.
- Renouvellement d'un package.
- Attribution d'une compensation.
- Achat Direct Offers.
- Affectation d'un coursier.
- Notification d'un changement de statut.

## 27.3. Tests de concurrence

Il faut particulièrement tester :

- Deux demandes simultanées.
- Deux tentatives d'affectation.
- Deux réponses simultanées.
- Deux traitements de consommation de quota.
- Deux achats concurrents.
- Deux mises à jour de disponibilité.
- Une acceptation reçue pendant une expiration.

Le système doit garantir l'unicité de l'affectation et de la consommation.

## 27.4. Tests de simulation commerciale

Scénarios obligatoires :

- Tous les coursiers utilisent Classic.
- Un groupe possède exactement un tiers de souscripteurs payants.
- Un groupe ne respecte pas le ratio commercial.
- La demande augmente progressivement.
- Tous les coursiers atteignent leur quota.
- Tous les coursiers atteignent le package maximal.
- Une commune atteint sa densité.
- Une augmentation de densité de 5 % est déclenchée.
- Des compensations restent en attente.
- Des compensations sont distribuées en blocs.
- Des crédits Direct Offers sont achetés et consommés.

## 27.5. Tests de simulation opérationnelle

Scénarios obligatoires :

- Un coursier refuse une offre.
- Un coursier ne répond pas.
- Un coursier est indisponible.
- Un coursier accepte une offre.
- Une livraison dépasse sa durée estimée.
- Une livraison se termine plus tôt.
- Un groupe devient temporairement saturé.
- Une demande nécessite un relais.
- Une commune ne possède aucun coursier disponible.

---

# 28. Règles de cohérence et invariants métier

Les invariants suivants doivent être garantis par l'architecture.

### Invariant 1 — Une offre, un destinataire

Une offre individuelle ne peut être adressée qu'à un seul coursier.

### Invariant 2 — Une seule offre en attente

Un coursier ne peut pas posséder plusieurs offres simultanément en attente.

### Invariant 3 — Une livraison, une affectation active

Une livraison ne peut avoir qu'une seule affectation active pour un même segment.

### Invariant 4 — Consommation vérifiable

Une offre ne consomme un quota que si sa présentation effective est confirmée.

### Invariant 5 — Pas de consommation en indisponibilité

Un coursier en état UNAVAILABLE ne reçoit pas d'offre et ne consomme pas de quota.

### Invariant 6 — Séparation des droits

Quota mensuel, compensation et Direct Offers doivent être gérés séparément.

### Invariant 7 — Pas de compensation Classic

Le package Classic ne crée aucun droit à compensation.

### Invariant 8 — Compensation plafonnée

La compensation ne peut pas dépasser le plafond du package applicable.

### Invariant 9 — Compensation justifiée

Une compensation doit provenir d'un déficit réel de demande, après prise en compte des opportunités théoriques manquées pendant les indisponibilités volontaires.

### Invariant 10 — Distribution progressive

Les compensations sont distribuées par blocs de 5 offres lorsque les conditions de demande et d'équité le permettent.

### Invariant 11 — Densité contrôlée

Toute augmentation de densité doit être justifiée, enregistrée et réévaluée.

### Invariant 12 — Upgrade contrôlé

Un coursier ne peut accéder à un package supérieur que si les conditions commerciales et qualitatives sont réunies.

### Invariant 13 — Recrutement justifié

Le recrutement doit répondre à un besoin de capacité identifié.

### Invariant 14 — Ratio commercial

Le système doit surveiller l'objectif d'un souscripteur payant pour trois coursiers actifs.

### Invariant 15 — Absence de priorité absolue

Un package supérieur ou un crédit Direct Offers ne permet pas de contourner les règles d'équité et d'éligibilité.

### Invariant 16 — Historique immuable

Les mouvements financiers, les consommations de quotas et les décisions de régulation doivent être auditables.

### Invariant 17 — Isolation des partenaires

Une application partenaire ne peut accéder qu'à ses propres ressources autorisées.

---

# 29. Paramètres configurables

Les valeurs commerciales et opérationnelles ne doivent pas être dispersées dans le code.

Elles doivent être centralisées dans des configurations versionnées.

Paramètres à prévoir :

| Paramètre | Valeur de référence |
|---|---|
| Quota Classic | 25 offres |
| Compensation Classic | 0 |
| Package 5 000 | 60 offres |
| Compensation 5 000 | 5 |
| Package 7 000 | 90 offres |
| Compensation 7 000 | 10 |
| Package 10 000 | 120 offres |
| Compensation 10 000 | 15 |
| Package 15 000 | 150 offres |
| Compensation 15 000 | 20 |
| Package 20 000 | 200 offres |
| Compensation 20 000 | 25 |
| Ratio commercial | 1 payant pour 3 actifs |
| Bloc de compensation | 5 offres |
| Augmentation de densité | 5 % par étape |
| Durée de réponse | Configurable |
| Durée de validité d'un quota | Cycle mensuel |
| Expiration Direct Offers | Aucune |
| Durée de conservation des compensations | À définir contractuellement |
| Durée de la période d'intégration | Configurable |
| Critères d'upgrade | Configurables |
| Critères de recrutement | Configurables |

Toute modification doit créer une nouvelle version de configuration.

Les souscriptions existantes doivent conserver la référence de la version commerciale applicable au moment de leur activation, sauf modification contractuelle explicitement prévue.

---

# 30. Organisation recommandée du code

Une organisation modulaire possible :

```text
y-transit/
│
├── README.md
├── pyproject.toml
├── .env.example
├── Dockerfile
├── docker-compose.yml
│
├── app/
│   ├── main.py
│   ├── config/
│   │   ├── settings.py
│   │   ├── commercial_rules.py
│   │   ├── operational_rules.py
│   │   └── geography.py
│   │
│   ├── api/
│   │   ├── v1/
│   │   │   ├── partners.py
│   │   │   ├── deliveries.py
│   │   │   ├── couriers.py
│   │   │   ├── tracking.py
│   │   │   └── webhooks.py
│   │
│   ├── domains/
│   │   ├── partners/
│   │   ├── geography/
│   │   ├── couriers/
│   │   ├── groups/
│   │   ├── deliveries/
│   │   ├── dispatch/
│   │   ├── packages/
│   │   ├── quotas/
│   │   ├── compensations/
│   │   ├── direct_offers/
│   │   ├── recommendations/
│   │   ├── regulation/
│   │   ├── performance/
│   │   ├── sanctions/
│   │   ├── notifications/
│   │   └── audit/
│   │
│   ├── infrastructure/
│   │   ├── database/
│   │   ├── cache/
│   │   ├── queues/
│   │   ├── payments/
│   │   ├── maps/
│   │   ├── messaging/
│   │   └── security/
│   │
│   ├── workers/
│   │   ├── dispatch_worker.py
│   │   ├── compensation_worker.py
│   │   ├── regulation_worker.py
│   │   ├── prediction_worker.py
│   │   └── notification_worker.py
│   │
│   └── shared/
│       ├── enums.py
│       ├── exceptions.py
│       ├── events.py
│       ├── schemas.py
│       └── utils.py
│
├── migrations/
├── tests/
│   ├── unit/
│   ├── integration/
│   ├── concurrency/
│   └── simulations/
│
├── scripts/
├── docs/
└── storage/
```

Cette organisation est indicative. Les domaines métier doivent rester indépendants des détails techniques de persistance, de notification et de paiement.

---

# 31. Phases de développement

## Phase 1 — Fondations

Objectif : établir les bases de la plateforme.

Développer :

- Authentification.
- Gestion des partenaires.
- Gestion des coursiers.
- Gestion des communes.
- Gestion des secteurs.
- Gestion des groupes.
- Base de données.
- Journalisation.
- API initiale.

Critère de validation : une application partenaire peut créer une demande et le système peut l'enregistrer correctement.

## Phase 2 — Distribution opérationnelle

Développer :

- Moteur de distribution.
- Gestion des disponibilités.
- Gestion des offres individuelles.
- Acceptation.
- Refus.
- Expiration.
- Affectation.
- Suivi des livraisons.
- Notifications.

Critère de validation : une demande peut être proposée séquentiellement à plusieurs coursiers jusqu'à acceptation ou épuisement des possibilités.

## Phase 3 — Packages et quotas

Développer :

- Grille commerciale.
- Souscriptions.
- Quotas mensuels.
- Consommation.
- Renouvellement.
- Historique des mouvements.
- Gestion des paiements.

Critère de validation : chaque offre présentée consomme exactement une unité de la source de quota applicable.

## Phase 4 — Compensations

Développer :

- Calcul du déficit.
- Historique d'indisponibilité.
- Simulation contrefactuelle.
- Plafonds.
- Registre de compensation.
- Distribution par blocs de 5.

Critère de validation : le système distingue correctement les déficits de demande et les opportunités manquées en raison d'une indisponibilité volontaire.

## Phase 5 — Régulation commerciale et territoriale

Développer :

- Ratio commercial 1 pour 3.
- Indice de santé des groupes.
- Éligibilité à l'upgrade.
- Recommandations.
- Dimensionnement territorial.
- Saturation.
- Augmentation de densité de 5 %.

Critère de validation : le système peut justifier les décisions d'upgrade, de recrutement et d'augmentation de capacité.

## Phase 6 — Direct Offers

Développer :

- Achat de crédits.
- Registre prépayé.
- Consommation.
- Conservation sans expiration.
- Réconciliation.
- Intégration au moteur de distribution.

Critère de validation : les crédits restent disponibles jusqu'à leur consommation complète et ne sont jamais confondus avec les quotas mensuels.

## Phase 7 — Prévision et optimisation

Développer :

- Analyse historique.
- Prévision de demande.
- Prévision de capacité.
- Détection de saturation.
- Optimisation de la répartition.
- Prévision des compensations.
- Recommandations de régulation.

Critère de validation : les prévisions peuvent améliorer les décisions sans remplacer les règles opérationnelles et commerciales.

---

# 32. Critères généraux d'acceptation du système

La plateforme peut être considérée comme fonctionnellement opérationnelle lorsque les conditions suivantes sont satisfaites :

1. Une application externe peut soumettre une demande.
2. La demande est validée et rattachée à un territoire.
3. Le moteur identifie les groupes et coursiers compatibles.
4. Une seule offre est envoyée à un coursier à la fois.
5. Un coursier ne reçoit jamais plusieurs offres simultanées.
6. Les refus et expirations sont correctement gérés.
7. Les quotas sont consommés de manière exacte.
8. Les périodes d'indisponibilité ne consomment aucun quota.
9. Les opportunités théoriques manquées sont calculées de manière traçable.
10. Les compensations respectent les plafonds commerciaux.
11. Les compensations sont distribuées progressivement par blocs de 5.
12. Le package Classic ne génère aucune compensation.
13. Les crédits Direct Offers sont indépendants des autres comptes.
14. Les crédits Direct Offers ne subissent aucune expiration mensuelle.
15. Le ratio commercial est surveillé.
16. Les upgrades sont soumis aux critères de demande et de conformité.
17. Les recommandations répondent à un besoin de capacité.
18. La densité territoriale peut évoluer par étapes de 5 %.
19. Les livraisons à plusieurs étapes sont gérées.
20. Les partenaires peuvent consulter les états autorisés.
21. Les données de chaque partenaire sont isolées.
22. Les décisions du moteur sont explicables.
23. Les opérations financières et commerciales sont auditables.
24. Les traitements concurrents ne créent pas de doubles affectations ou consommations.
25. Les incidents peuvent être suivis et résolus.

---

# 33. Décisions restant à paramétrer ou formaliser

Les principes généraux sont définis, mais les éléments suivants nécessitent encore des valeurs ou des contrats précis avant la mise en production.

## 33.1. Commercial

- Date exacte de renouvellement des packages.
- Traitement d'un changement de package en cours de cycle.
- Conditions de remboursement.
- Durée de conservation des compensations.
- Conditions de report des compensations.
- Ordre de consommation entre quota normal, compensation et Direct Offers.
- Tarification et volumes des achats Direct Offers.
- Conséquences d'une suspension sur une souscription active.

## 33.2. Opérationnel

- Durée de réponse aux offres.
- Politique de relance.
- Règles précises de disponibilité après livraison.
- Gestion des livraisons exceptionnellement longues.
- Conditions de transfert entre coursiers.
- Conditions d'annulation.
- Seuils de saturation des groupes.

## 33.3. Territorial

- Méthode de calcul de la capacité initiale d'une commune.
- Règle d'arrondi de l'augmentation de densité de 5 %.
- Critères de création d'un nouveau groupe.
- Définition des périmètres régionaux.
- Gestion des chevauchements entre groupes.

## 33.4. Qualité

- Pondération des indicateurs de performance.
- Seuils d'éligibilité aux upgrades.
- Seuils d'accès à la recommandation.
- Durée des sanctions.
- Procédure de contestation.
- Critères de réintégration.

Ces paramètres doivent être centralisés et modifiables sans réécrire le moteur métier.

---

# 34. Principes finaux de conception

Y-Transit doit rester un système cohérent dans lequel les décisions commerciales, territoriales et opérationnelles sont interdépendantes.

Le nombre de coursiers ne doit pas être déterminé uniquement par la population.

Les packages ne doivent pas être distribués indépendamment de la demande.

Les compensations ne doivent pas être accordées sans analyse du déficit réel.

Les indisponibilités volontaires ne doivent pas générer artificiellement des droits supplémentaires.

Les packages supérieurs ne doivent pas créer une priorité absolue.

Les crédits Direct Offers ne doivent pas contourner les limites opérationnelles.

Le recrutement ne doit pas être utilisé pour résoudre un problème qui pourrait être absorbé par une meilleure organisation des ressources existantes.

La densité ne doit pas augmenter sans justification.

Enfin, aucune décision importante ne doit rester inexplicable.

**Y-Transit doit fonctionner comme un système de régulation logistique dynamique, capable d'équilibrer simultanément la demande, la capacité territoriale, les intérêts commerciaux, la disponibilité des coursiers et la qualité du service rendu.**

Ce principe constitue la référence centrale pour toute évolution fonctionnelle ou technique de la plateforme.

# Annexe — Pile de données et préparation de la version 2

*Ajoutée le 2026-12-06. Décision du propriétaire. Règles communes : `readme_cons.md` §35.*

## Trois systèmes de données, propres à Y-Transit

La pile Docker de Y-Transit a **ses propres** instances. Aucune base n'est partagée avec un autre projet.

- **PostgreSQL** : la source de vérité, avec une base séparée pour la comptabilité. Toute écriture métier commence ici.
- **SeaweedFS**, bucket `ytransit-files` : tous les fichiers (pièces justificatives des coursiers (identité, permis, carte grise, photo), documents, preuves de livraison). Ce stockage est toujours actif (`YTR_STORAGE_BACKEND=s3` par défaut). Les fichiers sont servis par l'application après contrôle d'accès. Y-GPU les lit par un lien signé qui expire après 15 minutes (`/media/t`). À l'initialisation, les fichiers de l'ancien stockage local sont repris dans le bucket sans rien écraser.
- **ArangoDB**, base `ytransit` : les **relations entre entités**. C'est une projection de PostgreSQL, réconciliée par le worker toutes les `GRAPH_SYNC_SECONDS` (300 s par défaut) et reconstructible à tout moment. Une panne d'ArangoDB ne bloque aucune opération.

Identifiants dans `.env` (générés par `socle/integrate_datastack.py`, mode 600) : `YTR_SEAWEED_ACCESS_KEY`, `YTR_SEAWEED_SECRET_KEY`, `YTR_ARANGO_PASSWORD`. La configuration S3 de SeaweedFS (`seaweedfs-s3.local.json`) est générée et n'est pas versionnée. Les sauvegardes chiffrées comprennent PostgreSQL, le bucket et l'export JSONL du graphe.

## Graphe des relations (`services/graph.py`, graphe `ytransit`)

Le graphe ne contient aucune donnée personnelle : ni e-mail, ni téléphone, ni nom de personne, ni adresse, ni coordonnées, ni montant de paiement. Le test `tests/test_graph.py` le vérifie.

Sommets :

| Collection | Table source | Attributs copiés |
|---|---|---|
| `users` | `User` | state |
| `regions` | `Region` | name, country_code |
| `departments` | `Department` | name |
| `communes` | `Commune` | name, code |
| `sectors` | `Sector` | name, kind |
| `couriers` | `Courier` | number, verification_status, transport_type, status, trust_level |
| `groups` | `CourierGroup` | name, status |
| `partners` | `Partner` | name, status |
| `deliveries` | `Delivery` | number, status, delivery_type, created_at |
| `subscriptions` | `PackageSubscription` | package_code, status, period_start, period_end |

Arêtes :

| Relation | Sens | Source (clé → clé) |
|---|---|---|
| `in_region` | `departments` → `regions` | `Department` (id → region_id) |
| `in_department` | `communes` → `departments` | `Commune` (id → department_id) |
| `in_commune` | `sectors` → `communes` | `Sector` (id → commune_id) |
| `is_user` | `couriers` → `users` | `Courier` (id → user_id) |
| `based_in` | `couriers` → `communes` | `Courier` (id → commune_id) |
| `member_of` | `couriers` → `groups` | `Courier` (id → group_id) |
| `covers` | `couriers` → `sectors` | `CourierSector` (courier_id → sector_id) |
| `group_in` | `groups` → `communes` | `CourierGroup` (id → commune_id) |
| `group_covers` | `groups` → `sectors` | `GroupSector` (group_id → sector_id) |
| `requested_by` | `deliveries` → `partners` | `Delivery` (id → partner_id) |
| `picks_up_in` | `deliveries` → `communes` | `Delivery` (id → pickup_commune_id) |
| `drops_off_in` | `deliveries` → `communes` | `Delivery` (id → dropoff_commune_id) |
| `carried` | `couriers` → `deliveries` | `DeliverySegment` (courier_id → delivery_id) |
| `subscribed` | `couriers` → `subscriptions` | `PackageSubscription` (courier_id → id) |
| `rated` | `deliveries` → `couriers` | `Rating` (delivery_id → courier_id) |

Lecture des relations : `graph.neighbors("<collection>", "<id>", depth)`.

## Version 2 : architecture hexagonale

La version 2 réorganisera Y-Transit en ports et adaptateurs, selon la cible commune de `readme_cons.md` §35.4 :
- `domain/` : règles métier en Python pur ;
- `application/` : cas d'usage ;
- `ports/` : interfaces ;
- `adapters/` : PostgreSQL, SeaweedFS, ArangoDB, Y-GPU, paiements, e-mail, comptabilité, web.

Pour la migration :
- le module de stockage actuel devient l'adaptateur SeaweedFS du port `FileStore` ;
- `services/graph.py` devient la déclaration du graphe côté domaine et l'adaptateur ArangoDB du port `RelationGraph` ;
- les modules `services/*.py` se répartissent entre `domain/` et `application/` ;
- les tests actuels restent le filet de sécurité de la migration.

La pile de données ne change pas.
