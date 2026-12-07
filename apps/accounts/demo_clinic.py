from datetime import date
from typing import NamedTuple


class PatientDetails(NamedTuple):
    first_name: str
    last_name: str
    birth_date: date
    address: str
    administrative_notes: str


PATIENTS = (
    PatientDetails("Emma", "Laurent", date(1991, 4, 17), "18 rue des Ormes-Clairs, 44000 Nantes", "Prefers appointment reminders by email and morning appointments when available."),
    PatientDetails("Hugo", "Martin", date(1984, 11, 6), "7 allée de la Treille Haute, 44200 Nantes", "Contact after 17:00 on working days. Brings his own notes to appointments."),
    PatientDetails("Claire", "Bernard", date(1968, 2, 24), "26 passage des Érables-d'Argent, 44300 Nantes", "Prefers to book follow-up appointments before leaving the practice."),
    PatientDetails("Lucas", "Moreau", date(1996, 8, 9), "5 rue du Jardin-d'Ardoise, 44100 Nantes", "Works shifts. Confirm the appointment time by email after a schedule change."),
    PatientDetails("Sophie", "Lefèvre", date(1979, 6, 13), "32 rue des Frênes-du-Ruisseau, 44400 Rezé", "Usually available on Tuesday and Thursday afternoons."),
    PatientDetails("Nicolas", "Petit", date(1972, 10, 4), "9 allée des Balcons-de-Loire, 44340 Bouguenais", "Uses email for documents and telephone for appointment changes."),
    PatientDetails("Camille", "Roux", date(1999, 1, 30), "44 rue de la Verrière-Basse, 44000 Nantes", "Prefers online booking. Confirm new appointments in writing."),
    PatientDetails("Élodie", "Girard", date(1986, 3, 21), "11 impasse des Aulnes-Bleus, 44800 Saint-Herblain", "Prefers the first appointment of the afternoon."),
    PatientDetails("Marc", "Fournier", date(1963, 12, 12), "3 passage des Saules-du-Moulin, 44100 Nantes", "Bring forward appointments only after speaking with the patient."),
    PatientDetails("Inès", "Lemaire", date(1994, 9, 18), "22 rue du Clos-des-Mésanges, 44200 Nantes", "Alternates between morning and afternoon availability each week."),
    PatientDetails("Julien", "Mercier", date(1980, 7, 27), "15 allée de la Roseraie-Haute, 44400 Rezé", "Prefers to collect printed documents at reception."),
    PatientDetails("Nora", "Duval", date(1977, 5, 2), "8 rue du Campanile-Vert, 44300 Nantes", "Use email for routine administrative messages."),
    PatientDetails("Thomas", "Garnier", date(1989, 8, 19), "29 passage des Tilleuls-de-Craie, 44000 Nantes", "Usually available on Wednesday mornings."),
    PatientDetails("Sarah", "Fontaine", date(1992, 2, 15), "16 impasse du Pré-des-Roses, 44800 Saint-Herblain", "Prefers an appointment near the end of the working day."),
    PatientDetails("Antoine", "Robin", date(1982, 6, 3), "38 rue du Coteau-d'Ardoise, 44100 Nantes", "Confirm the preferred contact method when a document is requested."),
    PatientDetails("Mélanie", "Simon", date(1995, 11, 22), "6 allée du Petit-Cèdre, 44200 Nantes", "Prefers appointments on Monday or Wednesday."),
    PatientDetails("David", "Leroux", date(1961, 4, 29), "51 rue du Verger-des-Hirondelles, 44340 Bouguenais", "Allow time for a telephone confirmation if an appointment is moved."),
    PatientDetails("Léa", "Benoît", date(2000, 5, 28), "12 passage des Peupliers-Clairs, 44000 Nantes", "Prefers online copies of visit documents."),
    PatientDetails("Paul", "Richard", date(1957, 12, 1), "24 allée du Lavoir-des-Aulnes, 44400 Rezé", "Usually books early appointments and asks for a written confirmation."),
    PatientDetails("Chloé", "Bertrand", date(1998, 3, 2), "4 rue du Passage-des-Ormes, 44300 Nantes", "Send schedule changes to the email address on file."),
    PatientDetails("Éric", "Nguyen", date(1975, 9, 10), "73 rue des Coteaux-de-Loire, 44100 Nantes", "Can attend on weekdays outside the lunch break."),
    PatientDetails("Anaïs", "Clément", date(1988, 10, 8), "20 passage du Clos-des-Frênes, 44800 Saint-Herblain", "Confirms appointments through the patient portal."),
    PatientDetails("Louis", "Henry", date(2002, 7, 11), "10 allée du Parc-des-Merles, 44200 Nantes", "Prefers a short email reminder before an appointment."),
    PatientDetails("Aline", "Perrin", date(1970, 1, 5), "31 impasse des Vignes-Claires, 44400 Rezé", "Usually available after 14:00 on weekdays."),
)


class Consultation(NamedTuple):
    reason: str
    title: str
    narrative: str
    item: str | None = None


CONSULTATIONS = (
    Consultation("Seasonal allergy review", "Seasonal rhinitis review", "Emma reported sneezing and nasal congestion after time outdoors, without wheeze. Nasal mucosa appeared mildly irritated. The visit focused on symptom tracking, with a follow-up to review how symptoms vary with exposure.", "Sterile saline nasal spray"),
    Consultation("Persistent headache", "Recurrent headache assessment", "Hugo described intermittent headaches after long periods at a screen. His symptom notes did not identify a consistent trigger. Neurological examination was unremarkable. The symptom diary will be reviewed at the next visit.", "Headache diary"),
    Consultation("Blood pressure review", "Home blood pressure review", "Claire brought readings taken at different times of day. A repeat clinic measurement was lower after rest. The readings were reviewed together, and a follow-up was arranged to compare a more consistent set of measurements.", "Upper-arm blood pressure monitor"),
    Consultation("Right wrist pain after a fall", "Right wrist follow-up", "Lucas reported improving wrist motion and discomfort when carrying a bag. Grip was symmetric, with mild residual tenderness. He will return for a review of function before resuming repetitive lifting at work.", "Removable right wrist support"),
    Consultation("Dry, irritated hands", "Hand dermatitis review", "Sophie described dry patches that worsen after frequent hand washing. Examination showed superficial fissures without spreading redness. She reported better comfort with her usual emollient. The next visit will assess skin healing and work exposures.", "Fragrance-free emollient"),
    Consultation("Left knee stiffness", "Left knee mobility assessment", "Nicolas reported stiffness after sitting and discomfort on stairs. No acute swelling was seen, and knee flexion was mildly limited. A later review will compare walking tolerance and stair use.", "Elastic left knee support"),
    Consultation("Irritated eyes after screen work", "Dry eye symptoms", "Camille reported gritty eyes in the late afternoon without a change in vision. Symptoms were more pronounced on longer screen days, and she reported relief from her usual lubricating drops. The follow-up will review symptom frequency.", "Preservative-free lubricating eye drops"),
    Consultation("Recovery after stomach upset", "Gastrointestinal follow-up", "Élodie reported improvement in appetite and fluid intake after a brief episode of vomiting. She was comfortable at review and reported no ongoing vomiting. The practice will review recovery if symptoms recur.", "Oral rehydration salts"),
    Consultation("Lower back stiffness", "Mechanical back discomfort review", "Marc described stiffness after driving that eased after walking. Lower limb strength was symmetric. The planned review will focus on how long he can sit comfortably and whether work activities remain limited.", "Reusable heat pack"),
    Consultation("Itchy forearm patch", "Localized skin irritation review", "Inès noted a small itchy area after changing laundry products. The rash was localized and the surrounding skin was intact. She reported less dryness with the moisturising cream discussed at her previous visit. The patch was documented for comparison at follow-up.", "Fragrance-free moisturising cream"),
    Consultation("Ankle discomfort on stairs", "Ankle mobility review", "Julien reported decreasing soreness after an ankle twist, with no difficulty on level ground. Mild lateral tenderness remained. The review will compare stability on steps and overall walking comfort.", "Elastic ankle support"),
    Consultation("Sleep pattern review", "Sleep and daytime fatigue", "Nora described waking at different times on workdays and weekends. The history did not suggest a single recent change. A recorded sleep schedule will be used to guide the next discussion.", "Sleep diary"),
    Consultation("Small abrasion review", "Superficial skin wound review", "Thomas returned to have a shin abrasion reviewed. The area was clean and dry at the visit, with no surrounding redness. The wound measurements were recorded for the next check.", "Non-adherent sterile dressings"),
    Consultation("Forearm discomfort at work", "Work-related forearm discomfort", "Sarah described discomfort after prolonged keyboard use. Wrist movement was preserved and there were no reported sensory changes. The next visit will compare symptoms on workdays and rest days.", "Padded wrist rest"),
    Consultation("Recurring mouth dryness", "Oral dryness review", "Antoine described dryness mainly during long meetings. Oral mucosa was intact at the visit. The timing of symptoms and fluid intake were discussed, and the record will be reviewed if symptoms persist.", "Saliva substitute gel"),
    Consultation("Annual health check", "Annual preventive review", "Mélanie reviewed the preventive care record and brought an updated contact list. The record was reconciled with her previous visit. A routine review can be arranged through reception."),
    Consultation("Intermittent fatigue", "Fatigue assessment", "David described lower energy toward the end of the working week. The timeline was reviewed alongside sleep and work patterns. The next visit will reassess whether the symptoms are becoming more frequent."),
    Consultation("Shoulder movement review", "Shoulder recovery review", "Léa reported greater comfort with everyday reaching but stiffness on waking. Shoulder range of motion improved compared with the last note. The scheduled review will reassess overhead movement."),
    Consultation("Review of recent results", "Review of investigation results", "Paul attended to discuss the results recorded after his last visit. The results and their dates were reviewed alongside his current concerns. A follow-up will compare any new symptoms with the existing record."),
    Consultation("Intermittent left heel discomfort", "Heel discomfort assessment", "Chloé reported heel discomfort during the first few steps in the morning. The visit focused on how symptoms change during the day."),
    Consultation("Annual health check", "Routine health review", "Éric reviewed his medical history and preferences for follow-up contact at the annual visit."),
    Consultation("Neck stiffness after travel", "Neck stiffness review", "Anaïs discussed stiffness after a long journey and described improving comfort during daily activities."),
    Consultation("Follow-up after a cold", "Respiratory symptom follow-up", "Louis described improvement after a recent cold. The visit reviewed the timing of the remaining symptoms."),
    Consultation("Review of hand discomfort", "Hand discomfort review", "Aline described intermittent discomfort during housework. The visit reviewed activities associated with the symptoms."),
)


DOCTOR_THREADS = (
    (
        "Thank you for seeing me about the congestion. Is the visit summary available?",
        "Yes, the seasonal rhinitis review is in your medical reports.",
        "I found it. Is the saline spray listed separately?",
        "It is listed under prescriptions for the same consultation date.",
        "Both documents are visible. I will note which days the symptoms are worse.",
        "Please bring those notes to the follow-up so we can compare the pattern.",
        "I will keep the notes together and bring them to the appointment.",
    ),
    (
        "I found the headache report. Should I bring the diary we discussed to the review?",
        "Yes, the diary will help us compare the timing of your headaches.",
        "The report now matches the timeline we went over at the visit.",
        "I kept the corrected report in your file. That is the version available in your account.",
        "I have added entries for the days I spent longer at a screen.",
        "We can review those entries together at the follow-up.",
        "Thank you. I will bring the diary with me.",
    ),
    (
        "I can see the blood pressure report in my account. Should I bring the paper log too?",
        "Please bring the log so we can compare it with the notes from the visit.",
        "I have marked which entries were taken at home.",
        "That will make the comparison easier at the review.",
        "I also found the monitor listed in my prescriptions.",
        "Yes, it is attached to the same consultation date.",
        "Thank you. I will bring the log to the next appointment.",
    ),
    (
        "The wrist report is visible. Where can I find the document for the wrist support?",
        "The support is listed under prescriptions for your last consultation.",
        "I found it now. The report also shows the side we discussed.",
        "Yes, the review and the support both refer to the right wrist.",
        "I have made a note of the work tasks that still bother it.",
        "We can review those tasks at the next appointment.",
        "I will bring the list. Thank you.",
    ),
)

RECEPTION_THREADS = (
    (
        "Hello, could you confirm that my follow-up is booked?",
        "Yes, your follow-up is confirmed. The date and time are under My appointments.",
        "I can see the booking on my account now.",
        "We have your preference for email reminders on file.",
        "That is still the best way to reach me. Thank you.",
        "You can use this conversation if you need to change the booking.",
        "I will keep the current appointment.",
    ),
    (
        "Could you check whether my follow-up is still in the diary?",
        "Your follow-up is confirmed and the time is shown under My appointments.",
        "I see it. I may need to rearrange work for that day.",
        "Please let us know if the time stops working for you so we can check availability.",
        "I have arranged cover and can keep the appointment.",
        "Thank you for letting us know. The booking stays as shown in your account.",
        "That works for me. Thank you.",
    ),
    (
        "I arranged a review at my last visit. Is it showing as confirmed?",
        "Yes, the booking is confirmed. You can check the time in My appointments.",
        "I have checked the time and added it to my calendar.",
        "Let reception know if you would like a printed appointment confirmation.",
        "The online confirmation is enough, thank you.",
        "All right. You can still send us a message if the booking needs to change.",
        "That is clear. Thank you for checking.",
    ),
    (
        "I wanted to check that the next review is still booked around my work shifts.",
        "The booking is confirmed. The current time is available in My appointments.",
        "I checked the time and can make it after arranging cover.",
        "Thank you. We will keep the booking as shown in the diary.",
        "Could you keep email as the contact method for any schedule changes?",
        "Yes, your preference for email confirmations is on file.",
        "Thanks. I will check my email if anything changes.",
    ),
)

STAFF_THREAD = (
    "Could you review the pending requests before the next surgery session?",
    "I'll check the queue and make sure each request still matches an open slot.",
    "Please leave a few later appointments open for new requests.",
    "There is still space in the diary. I'll check with patients before moving any confirmed bookings.",
    "Thank you. Please flag any changes that affect the practice schedule.",
    "I'll update the diary when a patient agrees to a different time.",
    "That works. I'll check the agenda before the next session.",
)
