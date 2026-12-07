import re

from django.utils.translation import gettext, gettext_lazy as _

from apps.accounts.models import User


GREETING = re.compile(
    r"(?:good morning|good afternoon|good evening|bonjour|bonsoir|salut|hello|hi|hey)(?: |$)"
)
CAPABILITY_QUESTION = re.compile(
    r"what can you (?:do(?: for me)?|help (?:me )?with)"
    r"|what (?:can i ask(?: you)?|are your capabilities|is your role)"
    r"|what do you do|what can this assistant do"
    r"|how can you help(?: me)?"
    r"|(?:qu est ce que (?:vous pouvez|tu peux)|que (?:pouvez vous|peux tu)) faire(?: pour moi)?"
    r"|(?:comment|en quoi) (?:pouvez vous|peux tu) m aider"
    r"|quelles sont vos capacites|quel est votre role|quelles questions puis je poser"
    r"|que fait cet assistant|a quoi (?:servez vous|sers tu)"
)

OPENING_HOURS = _("Quels sont les horaires d'ouverture du cabinet ?")
CONTACT = _("Comment contacter la secrétaire ?")
EXAMPLES = {
    User.Role.ADMIN: (OPENING_HOURS, _("Quelles sont les règles de confidentialité ?")),
    User.Role.DOCTOR: (OPENING_HOURS, _("Où consulter les comptes rendus médicaux ?"), CONTACT),
    User.Role.SECRETARY: (
        OPENING_HOURS, _("Comment confirmer une demande de rendez-vous ?"), CONTACT,
    ),
    User.Role.PATIENT: (
        OPENING_HOURS,
        _("Comment demander un rendez-vous ?"),
        _("Comment retrouver mes ordonnances ?"),
        CONTACT,
    ),
}

CAPABILITIES = {
    User.Role.ADMIN: _(
        "I can explain opening hours, the practice's privacy rules, and what each "
        "MedConnect role can access."
    ),
    User.Role.DOCTOR: _(
        "I can explain opening hours, how to use the cabinet schedule, where to find "
        "consultation reports and demonstration prescriptions, and how to contact the secretary."
    ),
    User.Role.SECRETARY: _(
        "I can explain opening hours, how to use the cabinet schedule, how to process "
        "appointment requests, and how to use internal messaging."
    ),
    User.Role.PATIENT: _(
        "I can explain opening hours, how to request and track appointments, where to "
        "find your reports and prescriptions, and how to contact the secretary."
    ),
}


def strip_greeting(clauses):
    for index, clause in enumerate(clauses):
        greeting = GREETING.match(clause)
        if not greeting:
            return index > 0, clauses[index:]
        if remainder := clause[greeting.end():]:
            return True, [remainder, *clauses[index + 1:]]
    return bool(clauses), []


def reply(clauses, *, greeted, role):
    if greeted and not clauses:
        return gettext("Hello! Ask me how MedConnect works or try an example question.")
    if len(clauses) != 1 or not CAPABILITY_QUESTION.fullmatch(clauses[0]):
        return None

    description = CAPABILITIES.get(role)
    if description is None:
        return None
    examples = "\n".join(f"• {example}" for example in EXAMPLES[role])
    introduction = f'{gettext("Hello!")} {description}' if greeted else str(description)
    return f'{introduction}\n\n{gettext("Example questions")}\n{examples}'
