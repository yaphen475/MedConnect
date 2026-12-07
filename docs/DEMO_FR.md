# Guide de soutenance MedConnect

## Avant la présentation

Suivez le [guide de préparation hors ligne](OFFLINE_DEMO.md) sur le PC de la soutenance. Ouvrez quatre fenêtres indépendantes, passez l’interface en français et préparez un créneau libre pour un jour ouvré à venir. Utilisez uniquement des données fictives. Lancez Ollama à l’avance si vous présentez la sélection locale des extraits.

## Introduction à dire

> MedConnect est un prototype pour un cabinet médical. Il réunit la prise de rendez-vous, les dossiers des patients et la messagerie. Nous allons suivre un rendez-vous depuis la demande du patient jusqu’aux documents de démonstration. Chaque personne se connecte avec son propre rôle et voit les informations qui lui sont destinées.

Présentez brièvement l’architecture. Django affiche les pages en français et en anglais, SQLite conserve les données sur le poste, et le serveur contrôle les accès. Les mises à jour de la messagerie et de l’agenda arrivent dans le navigateur grâce aux événements SSE. L’assistant peut utiliser un modèle Ollama installé sur le même poste. [Architecture](MODULES.md)

## Parcours à montrer

| Étape | Action | Résultat attendu |
|---|---|---|
| 1. Patient | Connectez `patient_demo`, ouvrez **Demander un rendez-vous**, choisissez un créneau et ajoutez éventuellement « Visite fictive » dans la note privée. Gardez **Mes rendez-vous** à l’écran. | Le créneau est proposé automatiquement. La demande apparaît avec le statut **En attente**. |
| 2. Secrétaire | Laissez **Demandes de rendez-vous** ouvert dans la fenêtre `secretary_demo` pendant l’envoi. Quand la demande s’affiche, cliquez sur **Confirmer**. | La demande apparaît dans la file sans la note privée. La page du patient affiche ensuite **Confirmé**. Le créneau devient indisponible lors du prochain chargement de la page des créneaux. |
| 3. Médecin | Ouvrez **Planning du cabinet** avec `doctor_demo`, sélectionnez la date et retrouvez le rendez-vous. Créez un compte rendu « Consultation de démonstration » puis une ordonnance « Ordonnance de démonstration » avec une ligne « Produit fictif », sans dosage. | Le rendez-vous figure au planning. Les deux documents sont associés à la fiche du patient. |
| 4. Patient | Ouvrez **Mes comptes rendus médicaux**, puis **Mes ordonnances**. | Le patient retrouve les deux documents créés pour sa fiche. |
| 5. Messagerie | Envoyez un message fictif depuis le compte médecin, ouvrez le fil côté patient et répondez en gardant les deux fenêtres visibles. Pour montrer la reprise, masquez un onglet, envoyez un autre message et revenez au fil. | La réponse apparaît sans recharger la page. Le message manqué s’affiche une seule fois après le retour à l’onglet. |
| 6. Administrateur | Avec `admin_demo`, ouvrez **Utilisateurs**, créez un compte fictif distinct, désactivez-le, puis ouvrez directement `/dossiers/`. | Le compte apparaît comme **Inactif**. L’accès aux comptes rendus est refusé. |
| 7. Assistant | Demandez « À quelle heure ouvrez-vous ? » et montrez la source **Horaires du cabinet**. Passez en anglais et demandez `When does the practice open?`. Revenez en français et demandez « Quelle dose dois-je prendre ? ». | Avec Ollama actif, les deux réponses d’horaires portent la mention de génération locale et citent leur document. La demande de dosage est refusée. Si Ollama est arrêté, une question prise en charge affiche la réponse documentaire de secours. |

## Conclusion à dire

> La secrétaire peut traiter les rendez-vous, le médecin peut rédiger les documents et le patient retrouve les siens. Les contrôles du serveur protègent aussi les accès par URL directe. Pour l’assistant, le modèle choisit des phrases dans les documents retrouvés et Django affiche les extraits vérifiés avec leur source. Il peut s’abstenir quand les documents ne suffisent pas. Cette version est destinée à la démonstration sur un poste, avec des données fictives et des ordonnances sans valeur médicale.

Si Ollama tarde au démarrage, présentez la réponse documentaire et son étiquette. Après la soutenance, déconnectez les quatre comptes et suivez la [procédure d’arrêt](OFFLINE_DEMO.md#stop-the-demo).
