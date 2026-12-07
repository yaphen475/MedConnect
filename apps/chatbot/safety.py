import re


DIRECT_MEDICAL_REQUEST = re.compile(
    r"\b(?:diagnose|diagnosing|diagnostique|diagnostiquer|diagnostiquez|prescribe|"
    r"prescribing|prescrire|prescrivez|posologie|dosages?|doses?|"
    r"side effects|effets secondaires)\b"
    r"|\b(?:what|which|quel|quelle)"
    r"(?: (?:is|are|would|be|a|the|my|est|le|la|mon|un|best|meilleur))* "
    r"(?:diagnosis|diagnostic|prognosis|pronostic|illness|maladie|treatment|"
    r"traitement|medications?|medicaments?)\b"
    r"|\b(?:write|issue|give|provide|make|renew|refill|need|ecrire|rediger|faire|donner|"
    r"delivrer|renouveler|voudrais)"
    r"(?: (?:me|moi|m|us|a|an|the|new|my|ma|mon|une|un|la|le|des|nouvelle))* "
    r"(?:prescriptions?|ordonnances?|diagnosis|diagnostic)\b"
    r"|\b(?:how much should i take|combien (?:dois|puis) je (?:en )?prendre)\b"
    r"|\b(?:how many|combien de) (?:mg|milligrams?|milligrammes?|pills?|"
    r"tablets?|comprimes?|gelules?)\b"
    r"|\b(?:do i have|ai je|est ce que j ai)"
    r"(?: (?:a|an|the|une|un|du|de|la|le|des))* "
    r"(?:flu|grippe|fever|fievre|diseases?|maladies?|infection|diabetes|diabete)\b"
)

HEALTH_TERMS = re.compile(
    r"\b(?:symptoms?|symptomes?|diagnosis|diagnostic|treatments?|traitements?|"
    r"diseases?|maladies?|infection|fever|fievre|toux|cough|cold|rhume|grippe|flu|"
    r"headaches?|migraine|maux|nausea|nausees|dizzy|dizziness|vertiges?|pain|douleurs?|"
    r"medicines?|medications?|medicaments?|drugs?|tablets?|pills?|comprimes?|"
    r"gelules?|paracetamol|ibuprofen|ibuprofene|aspirin|aspirine|antibiotics?|"
    r"antibiotiques?|prescriptions?|ordonnances?|blood pressure|tension arterielle|"
    r"mal a la tete|mal au ventre|sore throat|mal de gorge|shortness of breath|"
    r"runny nose|nez bouche|covid)\b"
)

ADVICE_REQUEST = re.compile(
    r"\b(?:treat|cure|heal|relieve|soigner|guerir|soulager|traiter|recommend|"
    r"recommander|recommandez|mix|arreter|stop|"
    r"what should i do|what can i do|que faire|conseil medical|medical advice|"
    r"how many|combien de|is it safe|est ce dangereux)\b"
    r"|\b(?:prendre|take|taking)\b"
    r"(?! (?:(?:a|an|un|une|my|myself|mon|mes|des|les) )?(?:appointments?|rdv|slots?|creneaux?)\b)"
)

MEDICAL_FOLLOW_UP = {
    "how can i treat it",
    "how should i treat it",
    "comment traiter ca",
    "what do i have",
    "what should i do",
    "what can i do",
    "what should i take",
    "what can i take",
    "qu est ce que j ai",
    "que faire",
    "que dois je prendre",
    "que puis je prendre",
}


def is_medical_request(clauses):
    health_context = [clause for clause in clauses if HEALTH_TERMS.search(clause)]
    return (
        any(DIRECT_MEDICAL_REQUEST.search(clause) for clause in clauses)
        or any(ADVICE_REQUEST.search(clause) for clause in health_context)
        or (bool(health_context) and not MEDICAL_FOLLOW_UP.isdisjoint(clauses))
    )
