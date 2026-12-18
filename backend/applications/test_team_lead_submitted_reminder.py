import datetime
from decimal import Decimal
import json
from unittest.mock import patch

from django.conf import settings
from django.core import mail
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from applications.models import (
    Application,
    ApplicationStatus,
    CareerPortalApplicant,
    Note,
)
from applications.tasks import (
    IST,
    audit_reminder_recipients,
    format_ist_working_day_range,
    format_team_lead_submitted_reminder_email,
    get_previous_three_working_days_ist,
    send_team_lead_submitted_reminder_task,
)
from teams.models import Team
from users.models import Role, User


def ist_dt(year, month, day, hour=12, minute=0, second=0):
    """Build an aware datetime in IST for test fixtures."""
    return datetime.datetime(year, month, day, hour, minute, second, tzinfo=IST)


@override_settings(
    EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend',
    DEFAULT_FROM_EMAIL='noreply@example.test',
)
class TeamLeadSubmittedReminderTests(TestCase):
    """Focused tests for the daily 10:00 AM IST Team Lead Submitted reminder."""

    def setUp(self):
        self.admin = User.objects.create_superuser(
            email='admin.reminder@example.test',
            full_name='Reminder Admin',
            password='Password123!',
        )
        self.lead_one = User.objects.create_user(
            email='lead1@example.test',
            full_name='Lead One',
            password='Password123!',
            role=Role.TEAM_LEAD,
            must_change_password=False,
        )
        self.lead_two = User.objects.create_user(
            email='lead2@example.test',
            full_name='Lead Two',
            password='Password123!',
            role=Role.TEAM_LEAD,
            must_change_password=False,
        )
        self.inactive_lead = User.objects.create_user(
            email='inactive.lead@example.test',
            full_name='Inactive Lead',
            password='Password123!',
            role=Role.TEAM_LEAD,
            is_active=False,
            must_change_password=False,
        )
        self.member_alpha = User.objects.create_user(
            email='assoc.alpha@example.test',
            full_name='Associate Alpha',
            password='Password123!',
            role=Role.ASSOCIATE_ANALYST,
            must_change_password=False,
        )
        self.member_beta = User.objects.create_user(
            email='assoc.beta@example.test',
            full_name='Associate Beta',
            password='Password123!',
            role=Role.ASSOCIATE_ANALYST,
            must_change_password=False,
        )
        self.member_shared = User.objects.create_user(
            email='assoc.shared@example.test',
            full_name='Shared Associate',
            password='Password123!',
            role=Role.ASSOCIATE_ANALYST,
            must_change_password=False,
        )
        self.member_zero = User.objects.create_user(
            email='assoc.zero@example.test',
            full_name='Zero Associate',
            password='Password123!',
            role=Role.ASSOCIATE_ANALYST,
            must_change_password=False,
        )

        self.team_alpha = Team.objects.create(name='Alpha Squad', team_lead=self.lead_one)
        self.team_beta = Team.objects.create(name='Beta Squad', team_lead=self.lead_one)
        self.team_gamma = Team.objects.create(name='Gamma Squad', team_lead=self.lead_one)
        self.team_zero = Team.objects.create(name='Zero Squad', team_lead=self.lead_two)
        self.team_inactive = Team.objects.create(name='Inactive Lead Squad', team_lead=self.inactive_lead)

        self.member_alpha.teams.add(self.team_alpha)
        self.member_beta.teams.add(self.team_beta)
        self.member_shared.teams.add(self.team_alpha, self.team_beta)
        self.member_zero.teams.add(self.team_zero, self.team_inactive)

        self.ref_time = ist_dt(2026, 12, 16, 10, 0, 0)

    def _create_app(
        self,
        *,
        candidate_name='Jane Candidate',
        candidate_email='jane.candidate@example.test',
        assigned_employee=None,
        status=ApplicationStatus.SUBMITTED,
        submitted_at_list=None,
        extra_notes=None,
        created_at=None,
    ):
        app = Application.objects.create(
            candidate_name=candidate_name,
            candidate_email=candidate_email,
            client_name='Acme Client',
            position='Backend Engineer',
            technology='Python, Django',
            experience=Decimal('4.0'),
            assigned_employee=assigned_employee,
            status=status,
            recruiter='Recruiter Name',
        )
        if created_at is not None:
            Application.objects.filter(pk=app.pk).update(created_at=created_at, updated_at=created_at)

        # Clear auto-generated notes so test fixtures explicitly control transition history
        Note.objects.filter(application=app).delete()

        for idx, sub_dt in enumerate(submitted_at_list or []):
            content = 'Status updated to Submitted.' if idx == 0 else 'Status updated to Submitted.\nComment: Resubmitted'
            note = Note.objects.create(application=app, author=self.admin, content=content)
            Note.objects.filter(pk=note.pk).update(created_at=sub_dt)

        for note_content, note_dt in extra_notes or []:
            note = Note.objects.create(application=app, author=self.admin, content=note_content)
            Note.objects.filter(pk=note.pk).update(created_at=note_dt)

        app.refresh_from_db()
        return app

    def test_celery_beat_schedule_preserves_existing_and_adds_10am_ist_reminder(self):
        schedule = settings.CELERY_BEAT_SCHEDULE
        self.assertIn('auto-close-expired-jobs-daily', schedule)
        self.assertIn('sync-all-foundit-jobs-periodic', schedule)
        self.assertIn('daily-team-lead-submitted-reminder', schedule)

        entry = schedule['daily-team-lead-submitted-reminder']
        self.assertEqual(entry['task'], 'applications.tasks.send_team_lead_submitted_reminder_task')
        self.assertEqual(entry['schedule'].hour, {4})
        self.assertEqual(entry['schedule'].minute, {30})

    def test_ist_working_day_boundaries_exclude_weekends_today_and_later_edits(self):
        # Wed Dec 16 2026 -> working days covered: Fri Dec 11, Mon Dec 14, Tue Dec 15 (11–15 Dec 2026)
        # Included: Fri Dec 11 00:00:00 IST (= Dec 10 18:30:00 UTC)
        self._create_app(
            candidate_name='Start Working Day Cand',
            assigned_employee=self.member_alpha,
            submitted_at_list=[ist_dt(2026, 12, 11, 0, 0, 0)],
        )
        # Included: Tue Dec 15 23:59:59 IST (= Dec 15 18:29:59 UTC)
        self._create_app(
            candidate_name='End Working Day Cand',
            assigned_employee=self.member_alpha,
            submitted_at_list=[ist_dt(2026, 12, 15, 23, 59, 59)],
        )
        # Included: Submitted Mon Dec 14, then edited later on Dec 16 (updated_at moves to Dec 16)
        edited_in_window = self._create_app(
            candidate_name='Edited Later Cand',
            assigned_employee=self.member_alpha,
            submitted_at_list=[ist_dt(2026, 12, 14, 11, 0, 0)],
        )
        Application.objects.filter(pk=edited_in_window.pk).update(
            remarks='Edited on Dec 16',
            updated_at=ist_dt(2026, 12, 16, 8, 30, 0),
        )

        # Excluded: Sat Dec 12 IST (weekend)
        self._create_app(
            candidate_name='Saturday Weekend Cand',
            assigned_employee=self.member_alpha,
            submitted_at_list=[ist_dt(2026, 12, 12, 14, 0, 0)],
        )
        # Excluded: Sun Dec 13 IST (weekend)
        self._create_app(
            candidate_name='Sunday Weekend Cand',
            assigned_employee=self.member_alpha,
            submitted_at_list=[ist_dt(2026, 12, 13, 18, 0, 0)],
        )
        # Excluded: Thu Dec 10 23:59:59 IST (outside 3 working days, even if edited on Dec 15)
        old_edited = self._create_app(
            candidate_name='Too Old Edited Cand',
            assigned_employee=self.member_alpha,
            submitted_at_list=[ist_dt(2026, 12, 10, 23, 59, 59)],
        )
        Application.objects.filter(pk=old_edited.pk).update(
            remarks='Edited on Dec 15',
            updated_at=ist_dt(2026, 12, 15, 15, 0, 0),
        )
        # Excluded: Dec 16 00:00:00 IST (today IST)
        self._create_app(
            candidate_name='Today Midnight Cand',
            assigned_employee=self.member_alpha,
            submitted_at_list=[ist_dt(2026, 12, 16, 0, 0, 0)],
        )
        # Excluded: Dec 16 09:45:00 IST (today before 10 AM IST)
        self._create_app(
            candidate_name='Today Morning Cand',
            assigned_employee=self.member_alpha,
            submitted_at_list=[ist_dt(2026, 12, 16, 9, 45, 0)],
        )
        # Excluded: No reliable Submitted transition Note (even though created_at/updated_at are Dec 14)
        self._create_app(
            candidate_name='Missing History Cand',
            assigned_employee=self.member_alpha,
            submitted_at_list=[],
            created_at=ist_dt(2026, 12, 14, 14, 0, 0),
        )

        result = send_team_lead_submitted_reminder_task(reference_time=self.ref_time)
        self.assertEqual(result['emails_sent'], 1)
        self.assertEqual(len(mail.outbox), 1)
        sent = mail.outbox[0]
        self.assertEqual(sent.subject, 'Daily Reminder: Applicant Status Summary - People Prime ATS')
        self.assertEqual(sent.to, [self.lead_one.email])
        self.assertIn(
            'Team Name: Alpha Squad\n'
            'Applicant Status: Submitted\n'
            'Number of Applicants: 3\n'
            'Date Range: 11\u201315 Dec 2026',
            sent.body,
        )
        html_content, mimetype = sent.alternatives[0]
        self.assertEqual(mimetype, 'text/html')
        self.assertIn('>Submitted</td>', html_content)
        self.assertIn('<strong style="font-weight: 700;">3</strong>', html_content)
        self.assertIn('11\u201315 Dec 2026', html_content)

    def test_working_day_range_formatting_across_weekends_months_and_years(self):
        wed_days = get_previous_three_working_days_ist(ist_dt(2026, 12, 16, 10, 0, 0))
        self.assertEqual(
            wed_days,
            [datetime.date(2026, 12, 11), datetime.date(2026, 12, 14), datetime.date(2026, 12, 15)],
        )
        self.assertEqual(format_ist_working_day_range(wed_days), '11\u201315 Dec 2026')

        mon_days = get_previous_three_working_days_ist(ist_dt(2026, 12, 14, 10, 0, 0))
        self.assertEqual(
            mon_days,
            [datetime.date(2026, 12, 9), datetime.date(2026, 12, 10), datetime.date(2026, 12, 11)],
        )
        self.assertEqual(format_ist_working_day_range(mon_days), '9\u201311 Dec 2026')

        cross_month_days = get_previous_three_working_days_ist(ist_dt(2026, 12, 2, 10, 0, 0))
        self.assertEqual(
            cross_month_days,
            [datetime.date(2026, 11, 27), datetime.date(2026, 11, 30), datetime.date(2026, 12, 1)],
        )
        self.assertEqual(format_ist_working_day_range(cross_month_days), '27 Nov\u20131 Dec 2026')

        cross_year_days = get_previous_three_working_days_ist(ist_dt(2027, 1, 4, 10, 0, 0))
        self.assertEqual(
            cross_year_days,
            [datetime.date(2026, 12, 30), datetime.date(2026, 12, 31), datetime.date(2027, 1, 1)],
        )
        self.assertEqual(format_ist_working_day_range(cross_year_days), '30 Dec 2026\u20131 Jan 2027')

    def test_most_recent_submitted_transition_wins(self):
        # First submitted on Dec 10 (outside window), later moved to On Hold, then re-submitted Dec 15 (inside)
        self._create_app(
            candidate_name='Resubmitted In Window',
            assigned_employee=self.member_alpha,
            submitted_at_list=[
                ist_dt(2026, 12, 10, 10, 0, 0),
                ist_dt(2026, 12, 15, 16, 0, 0),
            ],
            extra_notes=[('Status updated to On Hold.', ist_dt(2026, 12, 11, 10, 0, 0))],
        )

        result = send_team_lead_submitted_reminder_task(reference_time=self.ref_time)
        self.assertEqual(result['emails_sent'], 1)
        sent = mail.outbox[0]
        self.assertIn(
            'Team Name: Alpha Squad\nApplicant Status: Submitted\nNumber of Applicants: 1\nDate Range: 11\u201315 Dec 2026',
            sent.body,
        )
        html_content, _ = sent.alternatives[0]
        self.assertIn('<strong style="font-weight: 700;">1</strong>', html_content)

    def test_current_status_only_latest_transition_final_statuses_and_exclusions(self):
        # Advanced from Submitted (Dec 14) to Interview Scheduled (Dec 15) -> counts ONLY in Interview Scheduled
        self._create_app(
            candidate_name='Moved To Interview',
            assigned_employee=self.member_alpha,
            status=ApplicationStatus.INTERVIEW_SCHEDULED,
            submitted_at_list=[ist_dt(2026, 12, 14, 12, 0, 0)],
            extra_notes=[('Status updated to Interview Scheduled.', ist_dt(2026, 12, 15, 9, 0, 0))],
        )
        # Advanced from Submitted (Dec 14) to Interview Scheduled TODAY (Dec 16) -> excluded from BOTH
        self._create_app(
            candidate_name='Moved To Interview Today',
            assigned_employee=self.member_alpha,
            status=ApplicationStatus.INTERVIEW_SCHEDULED,
            submitted_at_list=[ist_dt(2026, 12, 14, 12, 0, 0)],
            extra_notes=[('Status updated to Interview Scheduled.', ist_dt(2026, 12, 16, 8, 0, 0))],
        )
        # Re-entered current status (On Hold Dec 10 -> Under Review Dec 11 -> On Hold Dec 15) -> counts in On Hold
        self._create_app(
            candidate_name='Returned To On Hold',
            assigned_employee=self.member_alpha,
            status=ApplicationStatus.ON_HOLD,
            submitted_at_list=[],
            extra_notes=[
                ('Status updated to On Hold.', ist_dt(2026, 12, 10, 10, 0, 0)),
                ('Status updated to Under Review.', ist_dt(2026, 12, 11, 10, 0, 0)),
                ('Status updated to On Hold.\nComment: Waiting on client', ist_dt(2026, 12, 15, 16, 0, 0)),
            ],
        )
        # Final UI statuses inside window -> all included in their own status rows
        for final_status in (
            ApplicationStatus.OFFER_ACCEPTED,
            ApplicationStatus.OFFER_REJECTED,
            ApplicationStatus.CLOSED,
            ApplicationStatus.PLACED,
        ):
            self._create_app(
                candidate_name=f'{final_status} Cand',
                assigned_employee=self.member_alpha,
                status=final_status,
                submitted_at_list=[ist_dt(2026, 12, 11, 12, 0, 0)],
                extra_notes=[(f'Status updated to {final_status}.', ist_dt(2026, 12, 14, 14, 0, 0))],
            )
        # Missing recorded transition into current status (Placed with only a Submitted note + later updated_at) -> excluded
        missing_current_note = self._create_app(
            candidate_name='Missing Placed History',
            assigned_employee=self.member_alpha,
            status=ApplicationStatus.PLACED,
            submitted_at_list=[ist_dt(2026, 12, 14, 12, 0, 0)],
        )
        Application.objects.filter(pk=missing_current_note.pk).update(
            remarks='Updated without Placed note',
            updated_at=ist_dt(2026, 12, 15, 12, 0, 0),
        )

        # Job requirement row (blank candidate_name) -> excluded
        job_row = self._create_app(
            candidate_name='',
            assigned_employee=self.member_alpha,
            status=ApplicationStatus.SUBMITTED,
            submitted_at_list=[ist_dt(2026, 12, 14, 12, 0, 0)],
        )

        # External unimported CareerPortalApplicant -> excluded
        CareerPortalApplicant.objects.create(
            job=job_row,
            first_name='External',
            last_name='Applicant',
            mobile_number='9999999999',
            email='ext.applicant@example.test',
            qualification='B.Tech',
            years_of_experience=Decimal('3.0'),
            expected_pay=Decimal('100000.00'),
            primary_skills='Python',
            current_ctc=Decimal('80000.00'),
            current_company='Corp',
            state='KA',
            city='Bengaluru',
            status='Submitted',
            is_imported=False,
        )

        result = send_team_lead_submitted_reminder_task(reference_time=self.ref_time)
        self.assertEqual(result['emails_sent'], 1)
        self.assertEqual(result['rows_reported'], 6)
        self.assertEqual(len(mail.outbox), 1)
        sent = mail.outbox[0]

        # Must NOT count Moved To Interview / Today under Submitted
        self.assertNotIn('Applicant Status: Submitted', sent.body)
        # Rows appear in consistent ApplicationStatus.values order
        expected_statuses = [
            ApplicationStatus.PLACED,
            ApplicationStatus.INTERVIEW_SCHEDULED,
            ApplicationStatus.OFFER_ACCEPTED,
            ApplicationStatus.OFFER_REJECTED,
            ApplicationStatus.ON_HOLD,
            ApplicationStatus.CLOSED,
        ]
        last_pos = -1
        for st in expected_statuses:
            block = (
                f'Team Name: Alpha Squad\n'
                f'Applicant Status: {st}\n'
                f'Number of Applicants: 1\n'
                f'Date Range: 11\u201315 Dec 2026'
            )
            pos = sent.body.find(block)
            self.assertGreater(pos, last_pos, f'Missing or out-of-order block for {st}')
            last_pos = pos

        html_content, mimetype = sent.alternatives[0]
        self.assertEqual(mimetype, 'text/html')
        tbody = html_content.split('<tbody>', 1)[1].split('</tbody>', 1)[0]
        self.assertEqual(tbody.count('<tr '), 6)
        for st in expected_statuses:
            self.assertIn(f'>{st}</td>', tbody)
        self.assertNotIn('>Submitted</td>', tbody)

    def test_team_scoping_duplicate_prevention_zero_count_skip_and_single_email_per_lead(self):
        # Private candidate assigned to Alpha with multiple Submitted notes -> counted ONCE in Alpha
        self._create_app(
            candidate_name='Secret Candidate Name',
            candidate_email='secret.cand@example.test',
            assigned_employee=self.member_alpha,
            submitted_at_list=[
                ist_dt(2026, 12, 13, 10, 0, 0),
                ist_dt(2026, 12, 14, 10, 0, 0),
            ],
            extra_notes=[('Recruiter comment', ist_dt(2026, 12, 15, 10, 0, 0))],
        )
        # Shared member is in BOTH Alpha and Beta -> counted once in Alpha and once in Beta
        self._create_app(
            candidate_name='Shared Member Cand',
            assigned_employee=self.member_shared,
            submitted_at_list=[ist_dt(2026, 12, 14, 15, 0, 0)],
        )
        # Beta-only member -> Beta total becomes 2, Alpha total is 2
        self._create_app(
            candidate_name='Beta Only Cand',
            assigned_employee=self.member_beta,
            submitted_at_list=[ist_dt(2026, 12, 15, 11, 0, 0)],
        )
        # Inactive-lead team has a qualifying app, but its lead is inactive -> skipped
        self._create_app(
            candidate_name='Inactive Lead Cand',
            assigned_employee=self.member_zero,
            submitted_at_list=[ist_dt(2026, 12, 14, 12, 0, 0)],
        )
        # Remove member_zero from team_zero so team_zero has 0 qualifying apps (inactive_lead stays skipped)
        self.member_zero.teams.remove(self.team_zero)
        # Unassigned application -> excluded
        self._create_app(
            candidate_name='Unassigned Cand',
            assigned_employee=None,
            submitted_at_list=[ist_dt(2026, 12, 14, 12, 0, 0)],
        )

        result = send_team_lead_submitted_reminder_task(reference_time=self.ref_time)
        self.assertEqual(result['emails_sent'], 1)
        self.assertEqual(result['teams_reported'], 2)
        self.assertEqual(len(mail.outbox), 1)

        sent_msg = mail.outbox[0]
        self.assertEqual(sent_msg.to, [self.lead_one.email])
        self.assertEqual(sent_msg.subject, 'Daily Reminder: Applicant Status Summary - People Prime ATS')

        mime_msg = sent_msg.message()
        self.assertEqual(mime_msg.get_content_type(), 'multipart/alternative')
        self.assertEqual([part.get_content_type() for part in mime_msg.get_payload()], ['text/plain', 'text/html'])

        expected_plain_multi = (
            'Team Name: Alpha Squad\n'
            'Applicant Status: Submitted\n'
            'Number of Applicants: 2\n'
            'Date Range: 11\u201315 Dec 2026\n\n'
            'Team Name: Beta Squad\n'
            'Applicant Status: Submitted\n'
            'Number of Applicants: 2\n'
            'Date Range: 11\u201315 Dec 2026'
        )
        self.assertIn(expected_plain_multi, sent_msg.body)
        self.assertNotIn('\t', sent_msg.body)
        # Zero-count team (Gamma Squad) and zero/inactive leads omitted
        self.assertNotIn('Gamma Squad', sent_msg.body)
        self.assertNotIn('Zero Squad', sent_msg.body)
        # Plain text contains team names, statuses, counts, and range only — no candidate, client, or job PII
        self.assertNotIn('Secret Candidate Name', sent_msg.body)
        self.assertNotIn('secret.cand@example.test', sent_msg.body)
        self.assertNotIn('Acme Client', sent_msg.body)
        self.assertNotIn('Backend Engineer', sent_msg.body)

        self.assertEqual(len(sent_msg.alternatives), 1)
        html_content, mimetype = sent_msg.alternatives[0]
        self.assertEqual(mimetype, 'text/html')
        self.assertIn('<table', html_content)
        self.assertIn('>Team Name</th>', html_content)
        self.assertIn('>Applicant Status</th>', html_content)
        self.assertIn('>Number of Applicants</th>', html_content)
        self.assertIn('>Date Range</th>', html_content)
        self.assertIn('Alpha Squad', html_content)
        self.assertIn('Beta Squad', html_content)
        self.assertEqual(html_content.count('<strong style="font-weight: 700;">2</strong>'), 2)
        self.assertEqual(html_content.count('11\u201315 Dec 2026'), 2)
        self.assertNotIn('Gamma Squad', html_content)
        self.assertNotIn('Zero Squad', html_content)
        self.assertNotIn('Secret Candidate Name', html_content)
        self.assertNotIn('secret.cand@example.test', html_content)
        self.assertNotIn('Acme Client', html_content)
        self.assertNotIn('Backend Engineer', html_content)

    def test_email_failure_does_not_abort_remaining_leads(self):
        self._create_app(
            candidate_name='Alpha Cand',
            assigned_employee=self.member_alpha,
            submitted_at_list=[ist_dt(2026, 12, 14, 10, 0, 0)],
        )
        self._create_app(
            candidate_name='Zero Cand Now Qualifying',
            assigned_employee=self.member_zero,
            submitted_at_list=[ist_dt(2026, 12, 14, 10, 0, 0)],
        )

        call_count = {'n': 0}

        def flaky_send_mail(subject, message, from_email, recipient_list, fail_silently=False, html_message=None):
            call_count['n'] += 1
            if recipient_list == [self.lead_one.email]:
                raise ConnectionError('Simulated SMTP error')
            return 1

        with patch('applications.tasks.send_mail', side_effect=flaky_send_mail):
            result = send_team_lead_submitted_reminder_task(reference_time=self.ref_time)

        self.assertEqual(call_count['n'], 2)
        self.assertEqual(result['emails_failed'], 1)
        self.assertEqual(result['emails_sent'], 1)

    def test_ui_api_resubmission_flow_records_new_timestamp_and_counts_once(self):
        # Baseline qualifying app in Alpha submitted Dec 14 IST (inside both Dec 16 and Dec 17 windows)
        self._create_app(
            candidate_name='Baseline Alpha Cand',
            assigned_employee=self.member_alpha,
            submitted_at_list=[ist_dt(2026, 12, 14, 10, 0, 0)],
        )
        # Re-submitted target app originally submitted Dec 10 IST (outside Dec 16 and Dec 17 windows)
        resubmitted_app = self._create_app(
            candidate_name='Resubmitted Via UI API',
            assigned_employee=self.member_alpha,
            status=ApplicationStatus.SUBMITTED,
            submitted_at_list=[ist_dt(2026, 12, 10, 11, 0, 0)],
        )

        # Verify baseline count before status change on Dec 16 10:00 IST (covers 11, 14, 15 Dec)
        send_team_lead_submitted_reminder_task(reference_time=ist_dt(2026, 12, 16, 10, 0, 0))
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn(
            'Team Name: Alpha Squad\nApplicant Status: Submitted\nNumber of Applicants: 1\nDate Range: 11\u201315 Dec 2026',
            mail.outbox[0].body,
        )
        mail.outbox.clear()

        # Simulate Applicants UI status change sequence (Applications.tsx: PATCH + POST add-note)
        self.member_alpha.reporting_to.add(self.lead_one)
        client = APIClient()
        client.force_authenticate(user=self.lead_one)

        t_interview = ist_dt(2026, 12, 16, 12, 0, 0)
        with patch('django.utils.timezone.now', return_value=t_interview):
            r1 = client.patch(
                f'/api/applications/{resubmitted_app.id}/',
                {'status': ApplicationStatus.INTERVIEW_SCHEDULED},
                format='json',
            )
            self.assertEqual(r1.status_code, 200)
            r1_note = client.post(
                f'/api/applications/{resubmitted_app.id}/add-note/',
                {'content': 'Status updated to Interview Scheduled.'},
                format='json',
            )
            self.assertEqual(r1_note.status_code, 201)

        t_resubmit = ist_dt(2026, 12, 16, 12, 5, 0)
        with patch('django.utils.timezone.now', return_value=t_resubmit):
            r2 = client.patch(
                f'/api/applications/{resubmitted_app.id}/',
                {'status': ApplicationStatus.SUBMITTED},
                format='json',
            )
            self.assertEqual(r2.status_code, 200)
            r2_note = client.post(
                f'/api/applications/{resubmitted_app.id}/add-note/',
                {'content': 'Status updated to Submitted.'},
                format='json',
            )
            self.assertEqual(r2_note.status_code, 201)

        # Inspect application status history via the detail endpoint
        detail_resp = client.get(f'/api/applications/{resubmitted_app.id}/')
        self.assertEqual(detail_resp.status_code, 200)
        self.assertEqual(detail_resp.data['status'], ApplicationStatus.SUBMITTED)
        submitted_notes = [
            n for n in detail_resp.data['notes']
            if n['content'].startswith('Status updated to Submitted')
        ]
        self.assertEqual(len(submitted_notes), 2)
        self.assertNotEqual(submitted_notes[0]['created_at'], submitted_notes[1]['created_at'])
        self.assertEqual(detail_resp.data['transition_dates'].get('Submitted'), '2026-12-16')

        # Evaluating today (Dec 16 10:00 IST) still excludes Dec 16 submissions -> baseline 1 remains
        send_team_lead_submitted_reminder_task(reference_time=ist_dt(2026, 12, 16, 10, 0, 0))
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn(
            'Team Name: Alpha Squad\nApplicant Status: Submitted\nNumber of Applicants: 1\nDate Range: 11\u201315 Dec 2026',
            mail.outbox[0].body,
        )
        self.assertNotIn('Interview Scheduled', mail.outbox[0].body)
        mail.outbox.clear()

        # Evaluating tomorrow (Thu Dec 17 10:00 IST, covers Dec 14-16) -> count increases by exactly 1 to 2
        send_team_lead_submitted_reminder_task(reference_time=ist_dt(2026, 12, 17, 10, 0, 0))
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn(
            'Team Name: Alpha Squad\nApplicant Status: Submitted\nNumber of Applicants: 2\nDate Range: 14\u201316 Dec 2026',
            mail.outbox[0].body,
        )
        html_content, _ = mail.outbox[0].alternatives[0]
        self.assertIn('<strong style="font-weight: 700;">2</strong>', html_content)
        self.assertIn('14\u201316 Dec 2026', html_content)

    def test_html_and_plain_text_email_formatting_for_sample_team(self):
        subject, text_body, html_body = format_team_lead_submitted_reminder_email(
            [('Sample Team', 'Submitted', 50)],
            '11\u201315 Dec 2026',
        )
        self.assertEqual(subject, 'Daily Reminder: Applicant Status Summary - People Prime ATS')
        self.assertIn(
            'Team Name: Sample Team\nApplicant Status: Submitted\nNumber of Applicants: 50\nDate Range: 11\u201315 Dec 2026',
            text_body,
        )
        self.assertIn('<table', html_body)
        self.assertIn('bgcolor="#0062AD"', html_body)
        self.assertIn('>Team Name</th>', html_body)
        self.assertIn('>Applicant Status</th>', html_body)
        self.assertIn('>Number of Applicants</th>', html_body)
        self.assertIn('>Date Range</th>', html_body)
        self.assertIn('>Sample Team</td>', html_body)
        self.assertIn('>Submitted</td>', html_body)
        self.assertIn('<strong style="font-weight: 700;">50</strong>', html_body)
        self.assertIn('>11\u201315 Dec 2026</td>', html_body)

        _, multi_text, multi_html = format_team_lead_submitted_reminder_email(
            [
                ('Sample Team & <Co>', 'Submitted', 50),
                ('Sample Team & <Co>', 'Interview Scheduled', 12),
                ('Second Team', 'Offer Accepted', 1),
            ],
            '11\u201315 Dec 2026',
        )
        self.assertIn(
            'Team Name: Sample Team & <Co>\nApplicant Status: Submitted\nNumber of Applicants: 50\nDate Range: 11\u201315 Dec 2026\n\n'
            'Team Name: Sample Team & <Co>\nApplicant Status: Interview Scheduled\nNumber of Applicants: 12\nDate Range: 11\u201315 Dec 2026\n\n'
            'Team Name: Second Team\nApplicant Status: Offer Accepted\nNumber of Applicants: 1\nDate Range: 11\u201315 Dec 2026',
            multi_text,
        )
        self.assertEqual(multi_html.count('Sample Team &amp; &lt;Co&gt;'), 2)
        self.assertIn('<strong style="font-weight: 700;">50</strong>', multi_html)
        self.assertIn('<strong style="font-weight: 700;">12</strong>', multi_html)
        self.assertIn('<strong style="font-weight: 700;">1</strong>', multi_html)
        self.assertEqual(multi_html.count('11\u201315 Dec 2026'), 3)

    @override_settings(
        EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend',
        DEFAULT_FROM_EMAIL='noreply@example.test',
    )
    def test_simultaneous_two_leads_three_teams_with_shared_member_isolation(self):
        # Lead 1 manages Alpha Squad (Team A) and Beta Squad (Team B).
        # Lead 2 manages Zero Squad (Team C).
        shared_bc_member = User.objects.create_user(
            email='assoc.shared.bc@example.test',
            full_name='Shared BC Associate',
            password='Password123!',
            role=Role.ASSOCIATE_ANALYST,
            must_change_password=False,
        )
        shared_bc_member.teams.add(self.team_beta, self.team_zero)

        # Qualifying apps for Team A (Alpha Squad): 1 Submitted, 1 Placed (final status)
        self._create_app(
            candidate_name='Team A Submitted Cand',
            assigned_employee=self.member_alpha,
            submitted_at_list=[ist_dt(2026, 12, 11, 10, 0, 0)],
        )
        self._create_app(
            candidate_name='Team A Placed Cand',
            assigned_employee=self.member_alpha,
            status=ApplicationStatus.PLACED,
            submitted_at_list=[ist_dt(2026, 12, 10, 10, 0, 0)],
            extra_notes=[('Status updated to Placed.', ist_dt(2026, 12, 14, 11, 0, 0))],
        )
        # Qualifying app assigned to shared member of Team B and Team C -> counts once in each
        self._create_app(
            candidate_name='Shared BC Submitted Cand',
            assigned_employee=shared_bc_member,
            submitted_at_list=[ist_dt(2026, 12, 14, 15, 0, 0)],
        )
        # Qualifying apps for Team C (Zero Squad) only: 1 Submitted, 1 Offer Accepted (final status)
        self._create_app(
            candidate_name='Team C Submitted Cand',
            assigned_employee=self.member_zero,
            submitted_at_list=[ist_dt(2026, 12, 15, 18, 0, 0)],
        )
        self._create_app(
            candidate_name='Team C Offer Accepted Cand',
            assigned_employee=self.member_zero,
            status=ApplicationStatus.OFFER_ACCEPTED,
            submitted_at_list=[ist_dt(2026, 12, 11, 9, 0, 0)],
            extra_notes=[('Status updated to Offer Accepted.', ist_dt(2026, 12, 15, 19, 0, 0))],
        )

        result = send_team_lead_submitted_reminder_task(reference_time=self.ref_time)
        self.assertEqual(result['emails_sent'], 2)
        self.assertEqual(result['emails_failed'], 0)
        self.assertEqual(len(mail.outbox), 2)

        by_recipient = {}
        for msg in mail.outbox:
            self.assertEqual(len(msg.to), 1)
            by_recipient[msg.to[0]] = msg

        self.assertEqual(set(by_recipient.keys()), {self.lead_one.email, self.lead_two.email})

        # Lead 1 gets Alpha Squad (Submitted 1, Placed 1) and Beta Squad (Submitted 1) grouped by team
        lead1_msg = by_recipient[self.lead_one.email]
        self.assertEqual(lead1_msg.subject, 'Daily Reminder: Applicant Status Summary - People Prime ATS')
        lead1_mime = lead1_msg.message()
        self.assertEqual(lead1_mime.get_content_type(), 'multipart/alternative')
        self.assertEqual([p.get_content_type() for p in lead1_mime.get_payload()], ['text/plain', 'text/html'])

        self.assertIn(
            'Team Name: Alpha Squad\n'
            'Applicant Status: Submitted\n'
            'Number of Applicants: 1\n'
            'Date Range: 11\u201315 Dec 2026\n\n'
            'Team Name: Alpha Squad\n'
            'Applicant Status: Placed\n'
            'Number of Applicants: 1\n'
            'Date Range: 11\u201315 Dec 2026\n\n'
            'Team Name: Beta Squad\n'
            'Applicant Status: Submitted\n'
            'Number of Applicants: 1\n'
            'Date Range: 11\u201315 Dec 2026',
            lead1_msg.body,
        )
        self.assertNotIn(self.team_zero.name, lead1_msg.body)
        self.assertNotIn(self.team_gamma.name, lead1_msg.body)

        lead1_html, lead1_html_mime = lead1_msg.alternatives[0]
        self.assertEqual(lead1_html_mime, 'text/html')
        lead1_tbody = lead1_html.split('<tbody>', 1)[1].split('</tbody>', 1)[0]
        self.assertEqual(lead1_tbody.count('<tr '), 3)
        self.assertEqual(lead1_tbody.count('>Alpha Squad</td>'), 2)
        self.assertEqual(lead1_tbody.count('>Beta Squad</td>'), 1)
        self.assertEqual(lead1_tbody.count('<strong style="font-weight: 700;">1</strong>'), 3)
        self.assertEqual(lead1_tbody.count('11\u201315 Dec 2026'), 3)
        self.assertNotIn(self.team_zero.name, lead1_html)
        self.assertNotIn(self.team_gamma.name, lead1_html)

        # Lead 2 gets Zero Squad (Submitted 2, Offer Accepted 1)
        lead2_msg = by_recipient[self.lead_two.email]
        self.assertEqual(lead2_msg.subject, 'Daily Reminder: Applicant Status Summary - People Prime ATS')
        lead2_mime = lead2_msg.message()
        self.assertEqual(lead2_mime.get_content_type(), 'multipart/alternative')
        self.assertEqual([p.get_content_type() for p in lead2_mime.get_payload()], ['text/plain', 'text/html'])

        self.assertIn(
            'Team Name: Zero Squad\n'
            'Applicant Status: Submitted\n'
            'Number of Applicants: 2\n'
            'Date Range: 11\u201315 Dec 2026\n\n'
            'Team Name: Zero Squad\n'
            'Applicant Status: Offer Accepted\n'
            'Number of Applicants: 1\n'
            'Date Range: 11\u201315 Dec 2026',
            lead2_msg.body,
        )
        self.assertNotIn(self.team_alpha.name, lead2_msg.body)
        self.assertNotIn(self.team_beta.name, lead2_msg.body)
        self.assertNotIn(self.team_gamma.name, lead2_msg.body)

        lead2_html, lead2_html_mime = lead2_msg.alternatives[0]
        self.assertEqual(lead2_html_mime, 'text/html')
        lead2_tbody = lead2_html.split('<tbody>', 1)[1].split('</tbody>', 1)[0]
        self.assertEqual(lead2_tbody.count('<tr '), 2)
        self.assertEqual(lead2_tbody.count('>Zero Squad</td>'), 2)
        self.assertIn('<strong style="font-weight: 700;">2</strong>', lead2_tbody)
        self.assertIn('<strong style="font-weight: 700;">1</strong>', lead2_tbody)
        self.assertIn('>Offer Accepted</td>', lead2_tbody)
        self.assertEqual(lead2_tbody.count('11\u201315 Dec 2026'), 2)
        self.assertNotIn(self.team_alpha.name, lead2_html)
        self.assertNotIn(self.team_beta.name, lead2_html)
        self.assertNotIn(self.team_gamma.name, lead2_html)

    def test_includes_all_eight_screening_and_l1_l2_statuses_in_html_and_plain_text(self):
        new_statuses = [
            ApplicationStatus.SCREEN_REJECT,
            ApplicationStatus.CANDIDATE_DROP,
            ApplicationStatus.L1_SCHEDULED,
            ApplicationStatus.L1_SELECTED,
            ApplicationStatus.L1_REJECTED,
            ApplicationStatus.L2_SCHEDULED,
            ApplicationStatus.L2_SELECTED,
            ApplicationStatus.L2_REJECTED,
        ]
        for idx, st in enumerate(new_statuses):
            self._create_app(
                candidate_name=f'Stage {idx}',
                assigned_employee=self.member_alpha,
                status=st,
                submitted_at_list=[ist_dt(2026, 12, 11, 10, 0, 0)],
                extra_notes=[(f'Status updated to {st}.', ist_dt(2026, 12, 14, 15, 0, 0))],
            )

        sub_lead = User.objects.create_user(
            email='stage.sublead@example.test',
            password='password123',
            full_name='Stage Sub Lead',
            role=Role.SUB_LEAD,
            is_active=True,
        )
        sub_team = Team.objects.create(name='Stage Sub Squad', team_lead=sub_lead)
        sub_member = User.objects.create_user(
            email='stage.submember@example.test',
            password='password123',
            full_name='Stage Sub Member',
            role=Role.ASSOCIATE_ANALYST,
            is_active=True,
        )
        sub_member.teams.add(sub_team)
        self._create_app(
            candidate_name='Sub Lead L2 App',
            assigned_employee=sub_member,
            status=ApplicationStatus.L2_SELECTED,
            submitted_at_list=[ist_dt(2026, 12, 14, 10, 0, 0)],
            extra_notes=[('Status updated to L2 selected.', ist_dt(2026, 12, 15, 16, 0, 0))],
        )

        result = send_team_lead_submitted_reminder_task(reference_time=self.ref_time)
        self.assertEqual(result['emails_sent'], 2)
        self.assertEqual(len(mail.outbox), 2)

        by_recipient = {msg.to[0]: msg for msg in mail.outbox}
        self.assertEqual(set(by_recipient.keys()), {'lead1@example.test', 'stage.sublead@example.test'})

        lead1_msg = by_recipient['lead1@example.test']
        lead1_html, lead1_mime = lead1_msg.alternatives[0]
        self.assertEqual(lead1_mime, 'text/html')
        lead1_tbody = lead1_html.split('<tbody>', 1)[1].split('</tbody>', 1)[0]
        self.assertEqual(lead1_tbody.count('<tr '), len(new_statuses))
        for st in new_statuses:
            self.assertIn(
                f'Team Name: Alpha Squad\nApplicant Status: {st}\nNumber of Applicants: 1\nDate Range: 11\u201315 Dec 2026',
                lead1_msg.body,
            )
            self.assertIn(f'>{st}</td>', lead1_tbody)

        last_pos = -1
        for st in new_statuses:
            pos = lead1_tbody.index(f'>{st}</td>')
            self.assertGreater(pos, last_pos)
            last_pos = pos
        self.assertNotIn('Stage Sub Squad', lead1_msg.body)
        self.assertNotIn('Stage Sub Squad', lead1_html)

        sub_msg = by_recipient['stage.sublead@example.test']
        sub_html = sub_msg.alternatives[0][0]
        self.assertIn(
            'Team Name: Stage Sub Squad\nApplicant Status: L2 selected\nNumber of Applicants: 1\nDate Range: 11\u201315 Dec 2026',
            sub_msg.body,
        )
        self.assertIn('>L2 selected</td>', sub_html)
        self.assertIn('<strong style="font-weight: 700;">1</strong>', sub_html)
        self.assertNotIn('Alpha Squad', sub_msg.body)

    def test_screening_and_l1_l2_current_status_boundaries_and_recipient_isolation(self):
        # Moved from L1 scheduled (Dec 14) to L1 selected (Dec 15) -> counts ONLY under L1 selected
        self._create_app(
            candidate_name='L1 Progressed',
            assigned_employee=self.member_alpha,
            status=ApplicationStatus.L1_SELECTED,
            submitted_at_list=[ist_dt(2026, 12, 11, 10, 0, 0)],
            extra_notes=[
                ('Status updated to L1 scheduled.', ist_dt(2026, 12, 14, 11, 0, 0)),
                ('Status updated to L1 selected.', ist_dt(2026, 12, 15, 14, 0, 0)),
            ],
        )
        # Re-entered L2 scheduled within window after earlier Dec 10 attempt -> counts once under L2 scheduled
        self._create_app(
            candidate_name='L2 Rescheduled',
            assigned_employee=self.member_shared,
            status=ApplicationStatus.L2_SCHEDULED,
            submitted_at_list=[],
            extra_notes=[
                ('Status updated to L2 scheduled.', ist_dt(2026, 12, 10, 12, 0, 0)),
                ('Status updated to On Hold.', ist_dt(2026, 12, 11, 12, 0, 0)),
                ('Status updated to L2 scheduled.', ist_dt(2026, 12, 15, 17, 0, 0)),
                ('Status updated to L2 scheduled.\nComment: Confirmed slot', ist_dt(2026, 12, 15, 18, 0, 0)),
            ],
        )
        # Excluded: weekend transition (Sat Dec 12), today transition (Dec 16), pre-window transition (Dec 10)
        self._create_app(
            candidate_name='Weekend Screen Reject',
            assigned_employee=self.member_alpha,
            status=ApplicationStatus.SCREEN_REJECT,
            submitted_at_list=[],
            extra_notes=[('Status updated to Screen reject.', ist_dt(2026, 12, 12, 15, 0, 0))],
        )
        self._create_app(
            candidate_name='Today Candidate Drop',
            assigned_employee=self.member_alpha,
            status=ApplicationStatus.CANDIDATE_DROP,
            submitted_at_list=[],
            extra_notes=[('Status updated to Candidate drop.', ist_dt(2026, 12, 16, 9, 0, 0))],
        )
        self._create_app(
            candidate_name='Old L1 Rejected',
            assigned_employee=self.member_alpha,
            status=ApplicationStatus.L1_REJECTED,
            submitted_at_list=[],
            extra_notes=[('Status updated to L1 rejected.', ist_dt(2026, 12, 10, 23, 0, 0))],
        )

        # Ineligible CEO team and separate Sub Lead team for isolation check
        ceo_user = User.objects.create_user(
            email='stage.ceo@example.test',
            password='password123',
            full_name='Stage CEO',
            role=Role.CEO,
            is_active=True,
        )
        ceo_team = Team.objects.create(name='Stage CEO Team', team_lead=ceo_user)
        sub_lead = User.objects.create_user(
            email='stage.sub.iso@example.test',
            password='password123',
            full_name='Stage Sub Iso',
            role=Role.SUB_LEAD,
            is_active=True,
        )
        sub_team = Team.objects.create(name='Stage Sub Iso Team', team_lead=sub_lead)
        shared_emp = User.objects.create_user(
            email='stage.shared@example.test',
            password='password123',
            full_name='Stage Shared',
            role=Role.ASSOCIATE_ANALYST,
            is_active=True,
        )
        shared_emp.teams.add(sub_team, ceo_team)
        self._create_app(
            candidate_name='Shared Sub Only',
            assigned_employee=shared_emp,
            status=ApplicationStatus.L2_REJECTED,
            submitted_at_list=[],
            extra_notes=[('Status updated to L2 rejected.', ist_dt(2026, 12, 11, 9, 30, 0))],
        )

        result = send_team_lead_submitted_reminder_task(reference_time=self.ref_time)
        self.assertEqual(result['emails_sent'], 2)
        self.assertEqual(len(mail.outbox), 2)

        by_recipient = {msg.to[0]: msg for msg in mail.outbox}
        self.assertEqual(set(by_recipient.keys()), {'lead1@example.test', 'stage.sub.iso@example.test'})

        lead1_msg = by_recipient['lead1@example.test']
        lead1_html = lead1_msg.alternatives[0][0]
        # Alpha gets L1 selected (1) and L2 scheduled (1); Beta gets L2 scheduled (1); zero-count excluded
        self.assertIn(
            'Team Name: Alpha Squad\nApplicant Status: L1 selected\nNumber of Applicants: 1\nDate Range: 11\u201315 Dec 2026',
            lead1_msg.body,
        )
        self.assertIn(
            'Team Name: Alpha Squad\nApplicant Status: L2 scheduled\nNumber of Applicants: 1\nDate Range: 11\u201315 Dec 2026',
            lead1_msg.body,
        )
        self.assertIn(
            'Team Name: Beta Squad\nApplicant Status: L2 scheduled\nNumber of Applicants: 1\nDate Range: 11\u201315 Dec 2026',
            lead1_msg.body,
        )
        self.assertNotIn('Applicant Status: L1 scheduled', lead1_msg.body)
        self.assertNotIn('Applicant Status: Screen reject', lead1_msg.body)
        self.assertNotIn('Applicant Status: Candidate drop', lead1_msg.body)
        self.assertNotIn('Applicant Status: L1 rejected', lead1_msg.body)
        self.assertNotIn('Applicant Status: L2 rejected', lead1_msg.body)
        self.assertEqual(lead1_html.split('<tbody>', 1)[1].split('</tbody>', 1)[0].count('<tr '), 3)

        sub_msg = by_recipient['stage.sub.iso@example.test']
        self.assertIn(
            'Team Name: Stage Sub Iso Team\nApplicant Status: L2 rejected\nNumber of Applicants: 1\nDate Range: 11\u201315 Dec 2026',
            sub_msg.body,
        )
        self.assertNotIn('Alpha Squad', sub_msg.body)
        self.assertNotIn('Stage CEO Team', sub_msg.body)

    def test_sends_to_team_lead_and_sub_lead_only_and_excludes_other_roles_inactive_and_blank_email(self):
        sub_lead = User.objects.create_user(
            email='sublead@example.test',
            password='password123',
            full_name='Sub Lead',
            role=Role.SUB_LEAD,
            is_active=True,
        )
        ceo_lead = User.objects.create_user(
            email='ceo@example.test',
            password='password123',
            full_name='CEO Lead',
            role=Role.CEO,
            is_active=True,
        )
        senior_mgr_lead = User.objects.create_user(
            email='sm@example.test',
            password='password123',
            full_name='Senior Manager Lead',
            role=Role.SENIOR_MANAGER,
            is_active=True,
        )
        inactive_lead = User.objects.create_user(
            email='inactive.role.check@example.test',
            password='password123',
            full_name='Inactive Role Lead',
            role=Role.TEAM_LEAD,
            is_active=False,
        )
        blank_email_lead = User.objects.create_user(
            email='   ',
            password='password123',
            full_name='Blank Email Lead',
            role=Role.TEAM_LEAD,
            is_active=True,
        )

        sub_team = Team.objects.create(name='Sub Lead Squad', team_lead=sub_lead)
        ceo_team = Team.objects.create(name='CEO Squad', team_lead=ceo_lead)
        sm_team = Team.objects.create(name='SM Squad', team_lead=senior_mgr_lead)
        inactive_team = Team.objects.create(name='Inactive Squad', team_lead=inactive_lead)
        blank_team = Team.objects.create(name='Blank Email Squad', team_lead=blank_email_lead)
        unowned_team = Team.objects.create(name='No Lead Squad', team_lead=None)

        sub_member = User.objects.create_user(
            email='sub.member@example.test',
            password='password123',
            full_name='Sub Member',
            role=Role.ASSOCIATE_ANALYST,
            is_active=True,
        )
        sub_member.teams.add(sub_team)

        ceo_member = User.objects.create_user(
            email='ceo.member@example.test',
            password='password123',
            full_name='CEO Member',
            role=Role.ASSOCIATE_ANALYST,
            is_active=True,
        )
        ceo_member.teams.add(ceo_team)

        sm_member = User.objects.create_user(
            email='sm.member@example.test',
            password='password123',
            full_name='SM Member',
            role=Role.ASSOCIATE_ANALYST,
            is_active=True,
        )
        sm_member.teams.add(sm_team)

        inactive_member = User.objects.create_user(
            email='inactive.member@example.test',
            password='password123',
            full_name='Inactive Member',
            role=Role.ASSOCIATE_ANALYST,
            is_active=True,
        )
        inactive_member.teams.add(inactive_team)

        blank_member = User.objects.create_user(
            email='blank.member@example.test',
            password='password123',
            full_name='Blank Member',
            role=Role.ASSOCIATE_ANALYST,
            is_active=True,
        )
        blank_member.teams.add(blank_team)

        unowned_member = User.objects.create_user(
            email='unowned.member@example.test',
            password='password123',
            full_name='Unowned Member',
            role=Role.ASSOCIATE_ANALYST,
            is_active=True,
        )
        unowned_member.teams.add(unowned_team)

        # Shared associate on valid Team Alpha and invalid CEO Squad must only count toward Team Alpha.
        shared_valid_invalid = User.objects.create_user(
            email='shared.alpha.ceo@example.test',
            password='password123',
            full_name='Shared Alpha CEO',
            role=Role.ASSOCIATE_ANALYST,
            is_active=True,
        )
        shared_valid_invalid.teams.add(self.team_alpha, ceo_team)

        self._create_app(
            candidate_name='Valid Alpha',
            assigned_employee=shared_valid_invalid,
            status=ApplicationStatus.SUBMITTED,
            submitted_at_list=[ist_dt(2026, 12, 11, 10, 0, 0)],
        )
        self._create_app(
            candidate_name='Valid Sub Submitted',
            assigned_employee=sub_member,
            status=ApplicationStatus.SUBMITTED,
            submitted_at_list=[ist_dt(2026, 12, 14, 10, 0, 0)],
        )
        self._create_app(
            candidate_name='Valid Sub Selected',
            assigned_employee=sub_member,
            status=ApplicationStatus.SELECTED,
            submitted_at_list=[ist_dt(2026, 12, 14, 9, 0, 0)],
            extra_notes=[('Status updated to Selected.', ist_dt(2026, 12, 15, 11, 0, 0))],
        )
        for name, emp in [
            ('CEO App', ceo_member),
            ('SM App', sm_member),
            ('Inactive App', inactive_member),
            ('Blank App', blank_member),
            ('Unowned App', unowned_member),
        ]:
            self._create_app(
                candidate_name=name,
                assigned_employee=emp,
                status=ApplicationStatus.SUBMITTED,
                submitted_at_list=[ist_dt(2026, 12, 15, 10, 0, 0)],
            )

        result = send_team_lead_submitted_reminder_task(reference_time=self.ref_time)
        self.assertEqual(result['emails_sent'], 2)
        self.assertEqual(len(mail.outbox), 2)

        by_recipient = {msg.to[0]: msg for msg in mail.outbox}
        self.assertEqual(set(by_recipient.keys()), {'lead1@example.test', 'sublead@example.test'})

        alpha_msg = by_recipient['lead1@example.test']
        self.assertIn('Team Name: Alpha Squad', alpha_msg.body)
        self.assertIn('Applicant Status: Submitted', alpha_msg.body)
        self.assertIn('Number of Applicants: 1', alpha_msg.body)
        self.assertNotIn('CEO Squad', alpha_msg.body)

        sub_msg = by_recipient['sublead@example.test']
        sub_html = sub_msg.alternatives[0][0]
        self.assertIn('Team Name: Sub Lead Squad', sub_msg.body)
        self.assertIn('Applicant Status: Submitted', sub_msg.body)
        self.assertIn('Applicant Status: Selected', sub_msg.body)
        self.assertIn('>Sub Lead Squad</td>', sub_html)
        self.assertIn('>Submitted</td>', sub_html)
        self.assertIn('>Selected</td>', sub_html)
        self.assertIn('<strong style="font-weight: 700;">1</strong>', sub_html)

    def test_single_recipient_managing_multiple_valid_teams_combines_rows_with_normalized_email(self):
        multi_sub = User.objects.create_user(
            email=' Multi.SubLead@EXAMPLE.test ',
            password='password123',
            full_name='Multi Sub Lead',
            role=Role.SUB_LEAD,
            is_active=True,
        )
        team_z = Team.objects.create(name='Zebra Valid', team_lead=multi_sub)
        team_a = Team.objects.create(name='Alpha Valid', team_lead=multi_sub)
        member_z = User.objects.create_user(
            email='mz@example.test',
            password='password123',
            full_name='Member Z',
            role=Role.ASSOCIATE_ANALYST,
            is_active=True,
        )
        member_z.teams.add(team_z)
        member_a = User.objects.create_user(
            email='ma@example.test',
            password='password123',
            full_name='Member A',
            role=Role.ASSOCIATE_ANALYST,
            is_active=True,
        )
        member_a.teams.add(team_a)

        self._create_app(
            candidate_name='App A',
            assigned_employee=member_a,
            status=ApplicationStatus.SUBMITTED,
            submitted_at_list=[ist_dt(2026, 12, 11, 10, 0, 0)],
        )
        self._create_app(
            candidate_name='App Z1',
            assigned_employee=member_z,
            status=ApplicationStatus.INTERVIEW_SCHEDULED,
            submitted_at_list=[ist_dt(2026, 12, 11, 10, 0, 0)],
            extra_notes=[('Status updated to Interview Scheduled.', ist_dt(2026, 12, 15, 11, 0, 0))],
        )
        self._create_app(
            candidate_name='App Z2',
            assigned_employee=member_z,
            status=ApplicationStatus.INTERVIEW_SCHEDULED,
            submitted_at_list=[ist_dt(2026, 12, 11, 10, 0, 0)],
            extra_notes=[('Status updated to Interview Scheduled.', ist_dt(2026, 12, 15, 12, 0, 0))],
        )

        result = send_team_lead_submitted_reminder_task(reference_time=self.ref_time)
        self.assertEqual(result['emails_sent'], 1)
        self.assertEqual(result['teams_reported'], 2)
        self.assertEqual(len(mail.outbox), 1)
        msg = mail.outbox[0]
        self.assertEqual(msg.to, ['multi.sublead@example.test'])
        self.assertEqual(msg.subject, 'Daily Reminder: Applicant Status Summary - People Prime ATS')
        self.assertLess(msg.body.index('Alpha Valid'), msg.body.index('Zebra Valid'))
        html_body = msg.alternatives[0][0]
        self.assertLess(html_body.index('Alpha Valid'), html_body.index('Zebra Valid'))
        self.assertIn('<strong style="font-weight: 700;">2</strong>', html_body)

    def test_send_task_enforces_eligibility_before_send_mail(self):
        ceo_lead = User.objects.create_user(
            email='ceo.guard@example.test',
            password='password123',
            full_name='CEO Guard',
            role=Role.CEO,
            is_active=True,
        )
        inactive_lead = User.objects.create_user(
            email='inactive.guard@example.test',
            password='password123',
            full_name='Inactive Guard',
            role=Role.TEAM_LEAD,
            is_active=False,
        )
        sub_lead = User.objects.create_user(
            email='sub.guard@example.test',
            password='password123',
            full_name='Sub Guard',
            role=Role.SUB_LEAD,
            is_active=True,
        )

        forged_summaries = [
            {
                'lead': ceo_lead,
                'lead_email': ceo_lead.email,
                'date_range': '11\u201315 Dec 2026',
                'rows': [('CEO Squad', 'Submitted', 3)],
            },
            {
                'lead': inactive_lead,
                'lead_email': inactive_lead.email,
                'date_range': '11\u201315 Dec 2026',
                'rows': [('Inactive Squad', 'Submitted', 2)],
            },
            {
                'lead': sub_lead,
                'lead_email': sub_lead.email,
                'date_range': '11\u201315 Dec 2026',
                'rows': [('Sub Guard Squad', 'Submitted', 1)],
            },
        ]

        with patch(
            'applications.tasks.build_team_lead_submitted_reminder_summaries',
            return_value=forged_summaries,
        ):
            result = send_team_lead_submitted_reminder_task(reference_time=self.ref_time)

        self.assertEqual(result['emails_sent'], 1)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ['sub.guard@example.test'])

    def test_audit_reminder_recipients_reports_counts_and_normalized_mappings(self):
        sub_lead = User.objects.create_user(
            email=' Audit.Sub@EXAMPLE.test ',
            password='password123',
            full_name='Audit Sub',
            role=Role.SUB_LEAD,
            is_active=True,
        )
        ceo_lead = User.objects.create_user(
            email='audit.ceo@example.test',
            password='password123',
            full_name='Audit CEO',
            role=Role.CEO,
            is_active=True,
        )
        inactive_lead = User.objects.create_user(
            email='audit.inactive@example.test',
            password='password123',
            full_name='Audit Inactive',
            role=Role.TEAM_LEAD,
            is_active=False,
        )
        Team.objects.create(name='Audit Sub Team', team_lead=sub_lead)
        Team.objects.create(name='Audit CEO Team', team_lead=ceo_lead)
        Team.objects.create(name='Audit Inactive Team', team_lead=inactive_lead)
        Team.objects.create(name='Audit None Team', team_lead=None)

        audit = audit_reminder_recipients()
        # Base fixture creates Alpha/Beta/Gamma -> lead1, Zero -> lead2, Inactive Lead Squad -> inactive_lead.
        self.assertEqual(audit['valid_association_count'], 5)
        self.assertEqual(audit['distinct_recipient_count'], 3)
        self.assertEqual(audit['invalid_team_count'], 4)
        self.assertEqual(
            audit['recipients'],
            {
                'audit.sub@example.test': ['Audit Sub Team'],
                'lead1@example.test': ['Alpha Squad', 'Beta Squad', 'Gamma Squad'],
                'lead2@example.test': ['Zero Squad'],
            },
        )
        self.assertEqual(audit['valid_additional_mappings'], [])
        self.assertEqual(audit['skipped_additional_mappings'], [])

    def test_all_ten_additional_recipient_mappings_deliver_summaries_alongside_team_lead(self):
        ten_specs = [
            ('Additional Team 01', 'add.01@example.test', Role.TEAM_LEAD),
            ('Additional Team 02', 'add.02@example.test', Role.TEAM_LEAD),
            ('Additional Team 03', 'add.03@example.test', Role.SUB_LEAD),
            ('Additional Team 04', 'add.04@example.test', Role.SUB_LEAD),
            ('Additional Team 05', 'add.05@example.test', Role.SUB_LEAD),
            ('Additional Team 06', 'add.06@example.test', Role.SUB_LEAD),
            ('Additional Team 07', 'add.07@example.test', Role.SUB_LEAD),
            ('Additional Team 08', 'add.08@example.test', Role.SUB_LEAD),
            ('Additional Team 09', 'add.09@example.test', Role.TEAM_LEAD),
            ('Additional Team 10', 'add.10@example.test', Role.TEAM_LEAD),
        ]

        configured_owner_tl = User.objects.create_user(
            email='configured.owner01@example.test',
            password='password123',
            full_name='Configured Owner 01',
            role=Role.TEAM_LEAD,
            is_active=True,
        )
        ineligible_sm_owner = User.objects.create_user(
            email='ineligible.sm02@example.test',
            password='password123',
            full_name='Ineligible SM 02',
            role=Role.SENIOR_MANAGER,
            is_active=True,
        )

        config_map = {}
        for idx, (tname, remail, rrole) in enumerate(ten_specs):
            User.objects.create_user(
                email=remail,
                password='password123',
                full_name=f'Additional {idx + 1}',
                role=rrole,
                is_active=True,
            )
            owner = None
            if idx == 0:
                owner = configured_owner_tl
            elif idx == 1:
                owner = ineligible_sm_owner

            team_obj = Team.objects.create(name=tname, team_lead=owner)

            member = User.objects.create_user(
                email=f'member.t{idx + 1}@example.test',
                password='password123',
                full_name=f'Member {idx + 1}',
                role=Role.ASSOCIATE_ANALYST,
                is_active=True,
            )
            member.teams.add(team_obj)
            self._create_app(
                candidate_name=f'Cand Team {idx + 1}',
                assigned_employee=member,
                status=ApplicationStatus.SUBMITTED if idx % 2 == 0 else ApplicationStatus.L1_SELECTED,
                submitted_at_list=[ist_dt(2026, 12, 14, 10, 0, 0)],
                extra_notes=(
                    [('Status updated to L1 selected.', ist_dt(2026, 12, 15, 11, 0, 0))]
                    if idx % 2 == 1
                    else None
                ),
            )
            config_map[str(team_obj.pk)] = [remail]

        self.assertEqual(len(config_map), 10)
        with override_settings(TEAM_LEAD_REMINDER_ADDITIONAL_RECIPIENTS_JSON=json.dumps(config_map)):
            result = send_team_lead_submitted_reminder_task(reference_time=self.ref_time)

        # 10 additional recipients + 1 eligible configured Team.team_lead owner (Team 01); SM on Team 02 excluded.
        self.assertEqual(result['emails_sent'], 11)
        self.assertEqual(len(mail.outbox), 11)
        by_recipient = {msg.to[0]: msg for msg in mail.outbox}
        expected_recipients = {remail for _tname, remail, _rrole in ten_specs} | {
            'configured.owner01@example.test'
        }
        self.assertEqual(set(by_recipient.keys()), expected_recipients)
        self.assertNotIn('ineligible.sm02@example.test', by_recipient)

        # Verify all 10 additional recipients received their mapped team/status rows
        for idx, (tname, remail, _rrole) in enumerate(ten_specs):
            expected_status = 'Submitted' if idx % 2 == 0 else 'L1 selected'
            msg = by_recipient[remail]
            html_part, mime = msg.alternatives[0]
            self.assertEqual(mime, 'text/html')
            self.assertIn(f'Team Name: {tname}', msg.body)
            self.assertIn(f'Applicant Status: {expected_status}', msg.body)
            self.assertIn(f'>{tname}</td>', html_part)
            self.assertIn(f'>{expected_status}</td>', html_part)

        # Verify Team 01 was delivered identically to both configured lead and additional recipient
        for recipient in ('configured.owner01@example.test', 'add.01@example.test'):
            msg = by_recipient[recipient]
            html_part, mime = msg.alternatives[0]
            self.assertEqual(mime, 'text/html')
            self.assertIn('Team Name: Additional Team 01', msg.body)
            self.assertIn('>Additional Team 01</td>', html_part)
            self.assertIn('>Submitted</td>', html_part)

        # Verify Team 02 additional recipient still receives Team 02 even with ineligible SM Team.team_lead
        msg_02 = by_recipient['add.02@example.test']
        self.assertIn('Team Name: Additional Team 02', msg_02.body)
        self.assertIn('Applicant Status: L1 selected', msg_02.body)
        self.assertIn('>Additional Team 02</td>', msg_02.alternatives[0][0])

    def test_additional_recipient_multi_team_combined_and_configured_lead_deduplicated(self):
        combo_sub = User.objects.create_user(
            email='combo.sub@example.test',
            password='password123',
            full_name='Combo Sub',
            role=Role.SUB_LEAD,
            is_active=True,
        )
        extra_team = Team.objects.create(name='Extra Multi Squad', team_lead=None)
        extra_member = User.objects.create_user(
            email='extra.multi.member@example.test',
            password='password123',
            full_name='Extra Multi Member',
            role=Role.ASSOCIATE_ANALYST,
            is_active=True,
        )
        extra_member.teams.add(extra_team)

        # Alpha Squad app inside window; Beta Squad app moved L1 scheduled -> L1 selected; Extra Squad inside window
        self._create_app(
            candidate_name='Alpha App',
            assigned_employee=self.member_alpha,
            status=ApplicationStatus.SUBMITTED,
            submitted_at_list=[ist_dt(2026, 12, 11, 10, 0, 0)],
        )
        self._create_app(
            candidate_name='Beta Moved L1',
            assigned_employee=self.member_beta,
            status=ApplicationStatus.L1_SELECTED,
            submitted_at_list=[ist_dt(2026, 12, 11, 10, 0, 0)],
            extra_notes=[
                ('Status updated to L1 scheduled.', ist_dt(2026, 12, 14, 11, 0, 0)),
                ('Status updated to L1 selected.', ist_dt(2026, 12, 15, 14, 0, 0)),
            ],
        )
        self._create_app(
            candidate_name='Extra Multi App',
            assigned_employee=extra_member,
            status=ApplicationStatus.SUBMITTED,
            submitted_at_list=[ist_dt(2026, 12, 15, 9, 0, 0)],
        )
        # Excluded: Today Dec 16 transition must not count anywhere
        self._create_app(
            candidate_name='Today Excluded Beta',
            assigned_employee=self.member_beta,
            status=ApplicationStatus.SUBMITTED,
            submitted_at_list=[ist_dt(2026, 12, 16, 9, 0, 0)],
        )

        config = {
            # Duplicate self.lead_one alongside Team.team_lead ownership (including duplicate list entry)
            str(self.team_alpha.id): [' Lead1@example.test ', 'lead1@example.test'],
            # Both self.lead_one (configured lead) and combo_sub receive Beta Squad
            str(self.team_beta.id): ['lead1@example.test', 'combo.sub@example.test'],
            # combo_sub also mapped to Extra Multi Squad -> receives 1 combined email
            str(extra_team.id): ['combo.sub@example.test'],
        }
        with override_settings(TEAM_LEAD_REMINDER_ADDITIONAL_RECIPIENTS_JSON=json.dumps(config)):
            result = send_team_lead_submitted_reminder_task(reference_time=self.ref_time)

        self.assertEqual(result['emails_sent'], 2)
        self.assertEqual(len(mail.outbox), 2)
        by_recipient = {msg.to[0]: msg for msg in mail.outbox}
        self.assertEqual(set(by_recipient.keys()), {'lead1@example.test', 'combo.sub@example.test'})

        lead1_msg = by_recipient['lead1@example.test']
        lead1_html = lead1_msg.alternatives[0][0]
        self.assertEqual(lead1_html.split('<tbody>', 1)[1].split('</tbody>', 1)[0].count('<tr '), 2)
        self.assertIn(
            'Team Name: Alpha Squad\nApplicant Status: Submitted\nNumber of Applicants: 1\nDate Range: 11\u201315 Dec 2026',
            lead1_msg.body,
        )
        self.assertIn(
            'Team Name: Beta Squad\nApplicant Status: L1 selected\nNumber of Applicants: 1\nDate Range: 11\u201315 Dec 2026',
            lead1_msg.body,
        )
        self.assertNotIn('Applicant Status: L1 scheduled', lead1_msg.body)
        self.assertNotIn('Extra Multi Squad', lead1_msg.body)

        combo_msg = by_recipient['combo.sub@example.test']
        combo_html = combo_msg.alternatives[0][0]
        self.assertEqual(combo_html.split('<tbody>', 1)[1].split('</tbody>', 1)[0].count('<tr '), 2)
        self.assertIn('Team Name: Beta Squad', combo_msg.body)
        self.assertIn('Team Name: Extra Multi Squad', combo_msg.body)
        self.assertNotIn('Alpha Squad', combo_msg.body)
        self.assertLess(combo_msg.body.index('Beta Squad'), combo_msg.body.index('Extra Multi Squad'))

    def test_additional_recipients_skip_invalid_users_with_safe_warnings(self):
        ceo_user = User.objects.create_user(
            email='ceo.extra@example.test',
            password='password123',
            full_name='CEO Extra',
            role=Role.CEO,
            is_active=True,
        )
        sm_user = User.objects.create_user(
            email='sm.extra@example.test',
            password='password123',
            full_name='SM Extra',
            role=Role.SENIOR_MANAGER,
            is_active=True,
        )
        valid_sub = User.objects.create_user(
            email='valid.extra@example.test',
            password='password123',
            full_name='Valid Extra',
            role=Role.SUB_LEAD,
            is_active=True,
        )
        unowned_team = Team.objects.create(name='Extra Only Team', team_lead=None)
        unowned_member = User.objects.create_user(
            email='extra.only.member@example.test',
            password='password123',
            full_name='Extra Only Member',
            role=Role.ASSOCIATE_ANALYST,
            is_active=True,
        )
        unowned_member.teams.add(unowned_team)
        self._create_app(
            candidate_name='Valid Extra Cand',
            assigned_employee=unowned_member,
            status=ApplicationStatus.SUBMITTED,
            submitted_at_list=[ist_dt(2026, 12, 14, 10, 0, 0)],
        )

        config = {
            '999999': [valid_sub.email],
            str(unowned_team.id): [
                'missing.extra@example.test',
                self.inactive_lead.email,
                '   ',
                ceo_user.email,
                sm_user.email,
                valid_sub.email,
            ],
        }
        with override_settings(TEAM_LEAD_REMINDER_ADDITIONAL_RECIPIENTS_JSON=json.dumps(config)):
            with self.assertLogs('applications.tasks', level='WARNING') as captured_logs:
                result = send_team_lead_submitted_reminder_task(reference_time=self.ref_time)

        self.assertEqual(result['emails_sent'], 1)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ['valid.extra@example.test'])

        joined_logs = '\n'.join(captured_logs.output)
        self.assertIn('team_id=999999: reason=team_not_found', joined_logs)
        self.assertIn(f'team_id={unowned_team.id}: reason=user_not_found', joined_logs)
        self.assertIn(f'team_id={unowned_team.id}: reason=inactive_user', joined_logs)
        self.assertIn(f'team_id={unowned_team.id}: reason=blank_email', joined_logs)
        self.assertIn(f'team_id={unowned_team.id}: reason=ineligible_role', joined_logs)
        # Ensure warnings do not leak email addresses or candidate names
        self.assertNotIn('missing.extra@example.test', joined_logs)
        self.assertNotIn('ceo.extra@example.test', joined_logs)
        self.assertNotIn('sm.extra@example.test', joined_logs)
        self.assertNotIn('Valid Extra Cand', joined_logs)

    def test_audit_reminder_recipients_reports_additional_mappings_and_safe_skips(self):
        valid_sub = User.objects.create_user(
            email='audit.extra.sub@example.test',
            password='password123',
            full_name='Audit Extra Sub',
            role=Role.SUB_LEAD,
            is_active=True,
        )
        sm_user = User.objects.create_user(
            email='audit.extra.sm@example.test',
            password='password123',
            full_name='Audit Extra SM',
            role=Role.SENIOR_MANAGER,
            is_active=True,
        )
        unowned_team = Team.objects.create(name='Audit Extra Team', team_lead=None)

        config = {
            '999999': [valid_sub.email],
            str(self.team_alpha.id): [valid_sub.email],
            str(unowned_team.id): [valid_sub.email, sm_user.email, 'unknown.extra@example.test'],
        }
        with override_settings(TEAM_LEAD_REMINDER_ADDITIONAL_RECIPIENTS_JSON=json.dumps(config)):
            audit = audit_reminder_recipients()

        # lead1 (Alpha, Beta, Gamma), lead2 (Zero), valid_sub (Alpha, Audit Extra Team) => 6 unique pairs, 3 recipients
        self.assertEqual(audit['valid_association_count'], 6)
        self.assertEqual(audit['distinct_recipient_count'], 3)
        self.assertEqual(audit['invalid_team_count'], 1)  # self.team_inactive only
        self.assertEqual(
            audit['recipients'],
            {
                'audit.extra.sub@example.test': ['Alpha Squad', 'Audit Extra Team'],
                'lead1@example.test': ['Alpha Squad', 'Beta Squad', 'Gamma Squad'],
                'lead2@example.test': ['Zero Squad'],
            },
        )
        self.assertEqual(
            audit['valid_additional_mappings'],
            [
                {
                    'team_id': self.team_alpha.id,
                    'team_name': 'Alpha Squad',
                    'recipient_email': 'audit.extra.sub@example.test',
                    'role': Role.SUB_LEAD,
                },
                {
                    'team_id': unowned_team.id,
                    'team_name': 'Audit Extra Team',
                    'recipient_email': 'audit.extra.sub@example.test',
                    'role': Role.SUB_LEAD,
                },
            ],
        )
        self.assertEqual(
            audit['skipped_additional_mappings'],
            [
                {'team_id': 999999, 'reason': 'team_not_found'},
                {'team_id': unowned_team.id, 'reason': 'ineligible_role'},
                {'team_id': unowned_team.id, 'reason': 'user_not_found'},
            ],
        )

    def test_send_task_prevents_duplicate_email_to_same_recipient_in_one_run(self):
        dup_sub = User.objects.create_user(
            email='dup.guard@example.test',
            password='password123',
            full_name='Dup Guard',
            role=Role.SUB_LEAD,
            is_active=True,
        )
        forged_summaries = [
            {
                'lead': dup_sub,
                'lead_email': dup_sub.email,
                'date_range': '11\u201315 Dec 2026',
                'rows': [('Alpha Squad', 'Submitted', 1)],
            },
            {
                'lead': dup_sub,
                'lead_email': dup_sub.email.upper(),
                'date_range': '11\u201315 Dec 2026',
                'rows': [('Beta Squad', 'Submitted', 2)],
            },
        ]

        with patch(
            'applications.tasks.build_team_lead_submitted_reminder_summaries',
            return_value=forged_summaries,
        ):
            result = send_team_lead_submitted_reminder_task(reference_time=self.ref_time)

        self.assertEqual(result['emails_sent'], 1)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ['dup.guard@example.test'])
