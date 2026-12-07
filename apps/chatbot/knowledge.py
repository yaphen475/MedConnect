from django.utils.translation import gettext_lazy as _

from apps.accounts.models import User


Role = User.Role
APPOINTMENTS = (
    "appointment appointments rdv visit visits consultation consultations slot slots "
    "creneau creneaux"
)
LOOKUP = (
    "where ou find retrouver trouver retrouve see voir consulter consulte view check "
    "verifier access acces acceder retrieve lire read display afficher download telecharger "
    "open ouvrir ouvrez"
)
REQUESTS = "request requests demande demandes"
CONTACT_SECRETARY = _(
    "Dans « Messagerie », choisissez « Nouveau message », sélectionnez "
    "une secrétaire parmi les destinataires proposés et envoyez votre "
    "message. Seuls les participants peuvent lire la conversation."
)


def _document(document_id, title, *, signals, terms, content):
    signals = tuple(
        tuple(frozenset(group.split()) for group in rule) for rule in signals
    )
    return {
        "id": document_id,
        "title": title,
        "signals": signals,
        "terms": frozenset(terms.split()).union(
            *(group for rule in signals for group in rule)
        ),
        "content": content,
    }


DOCS = (
    _document(
        "horaires",
        _("Horaires du cabinet"),
        signals=(
            ("hours horaires ouverture fermeture",),
            (
                "open opens opening close closes closing ouvert ouverte ouverts "
                "ouvertes ouvre ouvrent ouvrez ferme fermee fermes ferment fermez",
                "cabinet practice clinic office when quand time heure heures today "
                "weekend weekends samedi dimanche saturday saturdays sunday sundays",
            ),
            ("time heure heures", "start begin finish commence commencez terminez"),
        ),
        terms=(
            "cabinet practice clinic office business hours horaires weekdays week "
            "weekends weekend working work lundi mardi mercredi jeudi vendredi "
            "monday tuesday wednesday thursday friday matin morning evening soir "
            "jour jours days regular seeing patients accueillez accueille accueil "
            "fermetures closed until tard late early tot partir jusqu"
        ),
        content={
            None: _(
                "Le cabinet est ouvert du lundi au vendredi, de 9 h à 17 h "
                "(heure de Paris). Les créneaux durent 30 minutes. Le cabinet "
                "est fermé le samedi et le dimanche."
            ),
        },
    ),
    _document(
        "demande-rdv",
        _("Demander un rendez-vous"),
        signals=(
            (
                "book booking reserve reserver schedule arrange make prendre "
                "demander demande request fixer planifier avoir",
                APPOINTMENTS,
            ),
            ("available availability disponibilite disponibilites disponible disponibles", APPOINTMENTS),
            ("free libre libres", "slot slots creneau creneaux"),
        ),
        terms=(
            f"{REQUESTS} account compte sign login connecter connexion patient "
            "espace workspace new nouveau nouvelle online ligne doctor medecin "
            "cabinet practice clinic submit envoyer need besoin get obtenir"
        ),
        content={
            Role.PATIENT: _(
                "Connectez-vous avec votre compte patient, ouvrez « Demander un "
                "rendez-vous », choisissez un créneau libre et envoyez votre demande. "
                "Elle reste en attente jusqu’à la décision de la secrétaire."
            ),
            Role.SECRETARY: _(
                "Les patients envoient leurs demandes depuis leur espace patient. "
                "Ouvrez « Demandes de rendez-vous » pour les traiter. Vous pouvez "
                "aussi ajouter directement un rendez-vous confirmé depuis "
                "« Planning du cabinet »."
            ),
            Role.DOCTOR: _(
                "Les patients demandent un rendez-vous depuis leur espace patient. "
                "La secrétaire traite les demandes. Consultez « Planning du cabinet » "
                "pour voir les rendez-vous."
            ),
        },
    ),
    _document(
        "suivi-rdv",
        _("Suivre mes demandes et rendez-vous"),
        signals=(
            (
                f"{LOOKUP} track follow suivre suivi status statut etat approved "
                "pending waiting confirmed confirme refused refuse cancelled annule "
                "attente acceptee accepte",
                f"{APPOINTMENTS} {REQUESTS}",
            ),
        ),
        terms=(
            "approval confirmation decision cabinet practice doctor medecin patient "
            "resultat result rejected denied date upcoming prochain prochains "
            "past passe historique history liste list still encore been know savoir"
        ),
        content={
            Role.PATIENT: _(
                "Ouvrez « Mes rendez-vous » pour consulter vos rendez-vous et "
                "l’état de vos demandes. Les statuts sont « En attente », "
                "« Confirmé », « Refusé » et « Annulé »."
            ),
            Role.SECRETARY: _(
                "Ouvrez « Demandes de rendez-vous » pour voir les demandes en attente "
                "et les décisions récentes. Les rendez-vous d’une journée sont "
                "visibles dans « Planning du cabinet »."
            ),
            Role.DOCTOR: _(
                "Ouvrez « Planning du cabinet » et choisissez une date pour consulter "
                "les rendez-vous et leurs statuts. La secrétaire traite les demandes."
            ),
        },
    ),
    _document(
        "ordonnances",
        _("Retrouver mes ordonnances"),
        signals=(
            (f"{LOOKUP} copy copie copies", "prescription prescriptions ordonnance ordonnances"),
        ),
        terms=(
            "existing ancienne anciennes old previous issued document documents "
            "demo demonstration patient patients workspace espace get obtenir provide "
            "doctor medecin signed signee signees treatment traitement online ligne "
            "history historique file dossier"
        ),
        content={
            Role.PATIENT: _(
                "Ouvrez « Mes ordonnances » dans votre espace patient. Seules vos "
                "propres ordonnances y sont affichées. Ces documents de démonstration "
                "n’ont pas de valeur médicale."
            ),
            Role.DOCTOR: _(
                "Ouvrez « Ordonnances » pour consulter les ordonnances de "
                "démonstration enregistrées pour les patients du cabinet."
            ),
        },
    ),
    _document(
        "comptes-rendus",
        _("Comptes rendus de consultation"),
        signals=(
            (
                f"{LOOKUP} history historique",
                "report reports rapport rapports records dossier dossiers",
            ),
        ),
        terms=(
            "medical medicaux medicales consultation consultations "
            "patient patients previous precedent precedente last dernier derniere "
            "own personnel personal diagnosis diagnostic workspace espace "
            "record records visit account available disponibles"
        ),
        content={
            Role.PATIENT: _(
                "Ouvrez « Mes comptes rendus médicaux ». Vous pouvez y consulter "
                "vos propres comptes rendus de consultation disponibles."
            ),
            Role.DOCTOR: _(
                "Ouvrez « Dossiers médicaux » pour consulter les comptes rendus. "
                "L’historique d’une fiche patient présente ses comptes rendus "
                "par date de consultation."
            ),
        },
    ),
    _document(
        "contacter-secretaire",
        _("Contacter la secrétaire"),
        signals=(
            (
                "contact contacter reach joindre message messages write ecrire send "
                "envoyer talk parler speak communicate communiquer",
                "secretary secretaire secretariat reception receptionist accueil",
            ),
            ("messagerie messaging",),
        ),
        terms=(
            f"{APPOINTMENTS} {REQUESTS} internal interne cabinet practice clinic "
            "app application medconnect utiliser via new nouveau conversation "
            "conversations compose prendre"
        ),
        content={
            Role.PATIENT: CONTACT_SECRETARY,
            Role.DOCTOR: CONTACT_SECRETARY,
            Role.SECRETARY: _(
                "Dans « Messagerie », choisissez « Nouveau message ». Pour joindre "
                "une autre secrétaire, sélectionnez-la si elle figure parmi les "
                "destinataires proposés."
            ),
        },
    ),
    _document(
        "confidentialite",
        _("Confidentialité et rôles"),
        signals=(
            ("privacy confidentiality confidentialite rgpd gdpr roles",),
            (
                "access acces acceder accede see voir can who qui permissions droits",
                "data donnees role roles administrator administrateur admin",
            ),
        ),
        terms=(
            "patient patients medical medicales personnelles personal private privees "
            "technical technique confidentiality roles allowed autorise autorisee "
            "droits permissions app application medconnect role rules regle regles"
        ),
        content={
            None: _(
                "Le médecin a accès aux données médicales utiles à son travail. "
                "La secrétaire consulte les données administratives nécessaires à "
                "l’accueil. Le patient accède à ses propres informations. "
                "L’administrateur technique gère les comptes et leurs rôles sans "
                "accéder aux dossiers médicaux ni à la messagerie interne."
            ),
        },
    ),
    _document(
        "confirmation",
        _("Confirmation et annulation"),
        signals=(
            (
                "confirm confirms confirmer confirmation cancel cancels "
                "annuler annulation refuser reject rejeter approuver approve "
                "accepter valider",
                f"{APPOINTMENTS} {REQUESTS}",
            ),
            ("confirme", "qui secretaire", f"{APPOINTMENTS} {REQUESTS}"),
        ),
        terms=(
            "who qui wants want possible directly directement cabinet practice "
            "secretary secretaire doctor medecin patient confirmed confirme "
            "cancellation pending attente bouton button"
        ),
        content={
            Role.PATIENT: _(
                "La secrétaire confirme ou refuse les demandes de rendez-vous. "
                "Pour demander une annulation, contactez la secrétaire dans "
                "« Messagerie »."
            ),
            Role.SECRETARY: _(
                "Confirmez ou refusez une demande dans « Demandes de rendez-vous ». "
                "Pour annuler un rendez-vous confirmé, utilisez « Planning du "
                "cabinet ». Un créneau à venir redevient alors disponible."
            ),
            Role.DOCTOR: _(
                "La secrétaire confirme ou refuse les demandes et peut annuler "
                "les rendez-vous confirmés. Consultez « Planning du cabinet » "
                "pour voir le statut des rendez-vous."
            ),
        },
    ),
)

REFUSAL = _(
    "Je ne peux pas répondre à cette question : l'assistant ne fournit "
    "jamais de diagnostic, de conseil médical ni de prescription. "
    "Pour un avis médical, contactez votre médecin ou la "
    "secrétaire du cabinet."
)

FALLBACK = _(
    "Je n'ai pas trouvé assez d'informations dans les documents du cabinet "
    "pour répondre à votre question. Essayez de poser une question précise "
    "sur le fonctionnement du cabinet."
)

INTRO = _(
    "D'après la base documentaire du cabinet, voici l'information utile :"
)
