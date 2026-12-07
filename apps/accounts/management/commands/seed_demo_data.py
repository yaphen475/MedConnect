import os
from datetime import datetime, time, timedelta
from unicodedata import normalize

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db.models import Q
from django.utils import timezone

from apps.accounts.demo_clinic import CONSULTATIONS, DOCTOR_THREADS, PATIENTS, RECEPTION_THREADS, STAFF_THREAD
from apps.accounts.management.commands.seed_demo_users import demo_accounts
from apps.accounts.models import User
from apps.accounts.services import serialized_account_write
from apps.agenda import services as agenda
from apps.agenda.models import Appointment
from apps.dossiers.models import MedicalReport, Prescription, PrescriptionItem
from apps.messaging.models import Conversation, Message
from apps.messaging.services import allowed_recipients
from apps.patients.models import Patient


PATIENT_LOGINS = ("patient_demo", "patient_avery_demo", "patient_morgan_demo", "patient_lucas_demo")
PRACTICE_NAMES = {
    "admin_demo": ("Mathilde", "Renaud"),
    "doctor_demo": ("Adrien", "Colin"),
    "secretary_demo": ("Lucie", "Masson"),
    **{login: (details.first_name, details.last_name) for login, details in zip(PATIENT_LOGINS, PATIENTS)},
}
FOLLOW_UPS = (
    "Seasonal allergy follow-up", "Headache diary review", "Follow-up blood pressure check",
    "Right wrist mobility review", "Hand dermatitis follow-up", "Left knee function review",
    "Dry eye follow-up", "Appetite and recovery review",
)
PENDING_REASONS = (
    "Ear discomfort", "New shoulder stiffness", "Review of sleep quality",
    "Recurring ankle discomfort", "Review of recent fatigue", "Neck stiffness after driving",
    "New patient health review", "Follow-up after a recent cold", "Discussion of preventive care",
)


def open_dates(reference, offsets):
    dates = (reference + timedelta(days=offset) for offset in offsets)
    return [day for day in dates if day.weekday() in agenda.OPEN_WEEKDAYS]


def practice_time(day, hour, minute=0):
    return timezone.make_aware(datetime.combine(day, time(hour, minute)))


class Command(BaseCommand):
    help = "Add fictional private-practice records in development"

    def handle(self, *args, **options):
        if not settings.DEBUG:
            raise CommandError("This command is only available when DEBUG=True.")
        password = os.environ.get("MEDCONNECT_DEMO_PASSWORD")
        if not password:
            raise CommandError("Set MEDCONNECT_DEMO_PASSWORD before running this command.")

        today = timezone.localdate()
        try:
            with serialized_account_write():
                users = self._accounts(password)
                patients = self._patients(users)
                visits = self._appointments(patients, users["secretary_demo"], today)
                self._documents(visits, users["doctor_demo"], today)
                self._messages(users, visits, today)
        except ValidationError as error:
            raise CommandError(error.messages[0]) from error

        self.stdout.write(self.style.SUCCESS("The fictional private-practice records are ready."))

    def _accounts(self, password):
        accounts = (*demo_accounts(User), *((name, User.Role.PATIENT) for name in PATIENT_LOGINS[1:]))
        users = {}
        for username, role in accounts:
            user = User.objects.filter(username__iexact=username).first()
            if user is None:
                first_name, last_name = PRACTICE_NAMES[username]
                user = User.objects.create_user(
                    username=username, password=password, role=role,
                    first_name=first_name, last_name=last_name,
                )
            elif (
                user.username != username or user.role != role or not user.is_active
                or user.is_staff or user.is_superuser
            ):
                raise CommandError(f"Existing account {username} does not match the demo role and access settings.")
            users[username] = user
        return users

    def _patients(self, users):
        patients = []
        for index, details in enumerate(PATIENTS):
            user = users[PATIENT_LOGINS[index]] if index < len(PATIENT_LOGINS) else None
            name = normalize("NFKD", f"{details.first_name}.{details.last_name}".lower())
            mailbox = name.encode("ascii", errors="ignore").decode("ascii")
            fields = {
                **details._asdict(),
                "email": f"{mailbox}@cabinet-ormes.example",
                "phone": f"02 61 91 {34 + index:02d} {10 + index:02d}",
            }
            if user is not None:
                patient, _ = Patient.objects.get_or_create(user=user, defaults=fields)
            else:
                patient = Patient.objects.filter(email__iexact=fields["email"]).first()
                if patient is None:
                    patient = Patient.objects.create(**fields)
                elif patient.user_id or (patient.first_name, patient.last_name) != (details.first_name, details.last_name):
                    raise CommandError(f"Fictional profile email is already in use for {details.first_name} {details.last_name}.")
            patients.append(patient)
        return patients

    def _appointments(self, patients, secretary, today):
        past = open_dates(today, range(-7, -91, -1))
        future = open_dates(today, range(1, 31))
        status = Appointment.Status
        visits = []
        for index, (patient, consultation) in enumerate(zip(patients, CONSULTATIONS, strict=True)):
            start = index * (len(past) - 1) // (len(patients) - 1)
            visits.append(self._appointment(
                patient, consultation.reason, status.CONFIRMED, past[start:] + past[:start],
                2 + index % 8, secretary, today,
            ))

        for index, reason in enumerate(("Review of back stiffness", "Follow-up of skin irritation", "Ankle mobility follow-up")):
            self._appointment(patients[8 + index], reason, status.CONFIRMED, [today, *future], 1 + index * 5, secretary, today)
        for index, reason in enumerate(FOLLOW_UPS):
            start = index * (len(future) - 1) // (len(FOLLOW_UPS) - 1)
            self._appointment(
                patients[index], reason, status.CONFIRMED, future[start:] + future[:start],
                3 + index % 8, secretary, today,
            )

        shared = None
        for index, reason in enumerate(PENDING_REASONS):
            appointment = self._appointment(
                patients[index % len(PATIENT_LOGINS)], reason, status.PENDING,
                future[index // 2:], 5 + index % 4, secretary, today,
                preferred=shared if index == 1 else None,
            )
            if index == 0:
                shared = (appointment.date, appointment.start_time)

        for index, reason in enumerate(("Ear pressure after travel", "Same-day back discomfort", "Review of ankle swelling", "Appointment for a recurring cough")):
            self._appointment(patients[index], reason, status.REFUSED, past[index:], 4 + index, secretary, today)
        for index, reason in enumerate(("Allergy symptom check-in", "Review of headache triggers", "Home readings discussion", "Return-to-work discussion")):
            self._appointment(patients[index], reason, status.CANCELLED, past[index + 4:], 8 + index, secretary, today)
        return visits

    def _appointment(self, patient, reason, status, days, slot_index, secretary, today, *, preferred=None):
        recorded = Appointment.objects.filter(patient=patient, motif=reason).first()
        if recorded is not None:
            return recorded
        day, start_time = self._bookable_slot(patient, status, days, slot_index, preferred)
        appointment = Appointment.objects.create(
            patient=patient, motif=reason, date=day, start_time=start_time, status=status,
            duration_minutes=agenda.SLOT_MINUTES, requested_by=patient.user,
            processed_by=None if status == Appointment.Status.PENDING else secretary,
        )
        prior = open_dates(min(day, today), range(-1, -14, -1))
        created = practice_time(prior[2], 10, 10)
        updated = created if status == Appointment.Status.PENDING else practice_time(prior[0], 11, 25)
        Appointment.objects.filter(pk=appointment.pk).update(created_at=created, updated_at=updated)
        return appointment

    def _bookable_slot(self, patient, status, days, slot_index, preferred):
        confirmed = Appointment.Status.CONFIRMED
        pending = Appointment.Status.PENDING
        blockers = Q(status=confirmed)
        if status == confirmed:
            blockers |= Q(status=pending)
        elif status == pending:
            blockers |= Q(status=pending, patient=patient)

        for day in days:
            slots = agenda.practice_slots(day)
            ordered_slots = slots[slot_index:] + slots[:slot_index]
            if preferred and preferred[0] == day and preferred[1] in slots:
                ordered_slots = [preferred[1], *ordered_slots]
            existing = []
            if status in (confirmed, pending):
                existing = list(Appointment.objects.filter(blockers, date=day).only("date", "start_time", "duration_minutes"))
            for start_time in ordered_slots:
                if not agenda._overlaps(existing, day, start_time, agenda.SLOT_MINUTES):
                    return day, start_time
        raise CommandError("No suitable practice slot was found without a scheduling conflict.")

    def _documents(self, visits, doctor, today):
        for index, (visit, consultation) in enumerate(zip(visits[:19], CONSULTATIONS[:19], strict=True)):
            if visit.status != Appointment.Status.CONFIRMED or visit.date >= today:
                continue
            entered = practice_time(visit.date, 17)
            report, created = MedicalReport.objects.get_or_create(
                patient=visit.patient, title=consultation.title,
                defaults={"author": doctor, "consultation_date": visit.date, "content": consultation.narrative},
            )
            if created:
                MedicalReport.objects.filter(pk=report.pk).update(created_at=entered, updated_at=entered)
            if consultation.item is not None:
                title = "Prescription Renewal" if index in (4, 6, 9) else "Consultation Prescription"
                prescription, created = Prescription.objects.get_or_create(
                    patient=visit.patient, issued_date=visit.date, title=title,
                    defaults={"author": doctor},
                )
                if created:
                    Prescription.objects.filter(pk=prescription.pk).update(created_at=entered)
                PrescriptionItem.objects.get_or_create(prescription=prescription, medication=consultation.item)

        visit = visits[1]
        if visit.status == Appointment.Status.CONFIRMED and visit.date < today:
            entered = practice_time(visit.date, 17)
            voided_at = entered + timedelta(minutes=25)
            report, created = MedicalReport.objects.get_or_create(
                patient=visit.patient, title="Headache assessment — initial entry",
                defaults={
                    "author": doctor, "consultation_date": visit.date, "voided_by": doctor,
                    "voided_at": voided_at, "void_reason": "The initial note placed the onset on the wrong day. The recurrent headache assessment records the corrected timeline.",
                    "content": "The first history entry recorded symptoms beginning on Monday. The patient later clarified that the episodes began during the previous week.",
                },
            )
            if created:
                MedicalReport.objects.filter(pk=report.pk).update(created_at=entered, updated_at=voided_at)

    def _messages(self, users, visits, today):
        doctor = users["doctor_demo"]
        secretary = users["secretary_demo"]
        recent = open_dates(today, range(-1, -14, -1))
        for index, username in enumerate(PATIENT_LOGINS):
            patient = users[username]
            after_consultation = open_dates(visits[index].date, range(1, 8))
            self._thread(patient, doctor, DOCTOR_THREADS[index], after_consultation[:2])
            self._thread(patient, secretary, RECEPTION_THREADS[index], list(reversed(recent[:2])))
        self._thread(doctor, secretary, STAFF_THREAD, list(reversed(recent[:2])))

    def _thread(self, sender, recipient, bodies, days):
        if not allowed_recipients(sender).filter(pk=recipient.pk).exists():
            raise CommandError("A conversation in the fixture does not have authorized participants.")
        conversation, created = Conversation.direct(sender, recipient)
        schedule = (
            practice_time(days[0], 9, 5), practice_time(days[0], 10, 10),
            practice_time(days[0], 11, 20), practice_time(days[0], 15, 15),
            practice_time(days[1], 9, 35), practice_time(days[1], 11, 10),
            practice_time(days[1], 14, 45),
        )
        if created:
            Conversation.objects.filter(pk=conversation.pk).update(created_at=schedule[0], updated_at=schedule[-1])
        for index, (body, sent_at) in enumerate(zip(bodies, schedule, strict=True)):
            message, created = Message.objects.get_or_create(
                conversation=conversation, sender=(sender, recipient)[index % 2], body=body,
            )
            if created:
                read_at = sent_at + timedelta(minutes=12) if index < 5 else None
                Message.objects.filter(pk=message.pk).update(sent_at=sent_at, read_at=read_at)
