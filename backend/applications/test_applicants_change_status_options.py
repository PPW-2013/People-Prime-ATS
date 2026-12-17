from decimal import Decimal

from django.test import TestCase
from django.utils import timezone
from rest_framework import status as http_status
from rest_framework.test import APIClient

from applications.models import (
    Application,
    ApplicationStatus,
    CareerPortalApplicant,
    Note,
)
from users.models import Role, User


APPLICANTS_NEW_STATUS_LABELS = [
    'Screen reject',
    'Candidate drop',
    'L1 scheduled',
    'L1 selected',
    'L1 rejected',
    'L2 scheduled',
    'L2 selected',
    'L2 rejected',
]


class ApplicantsNewStatusChoicesAndApiTests(TestCase):
    """Regression coverage for the eight Applicants-only status options and role restrictions."""

    def setUp(self):
        self.admin = User.objects.create_superuser(
            email='admin.statuses@example.test',
            full_name='Status Admin',
            password='Password123!',
        )
        self.ceo = User.objects.create_user(
            email='ceo.statuses@example.test',
            full_name='Status CEO',
            password='Password123!',
            role=Role.CEO,
            must_change_password=False,
        )
        self.senior_manager = User.objects.create_user(
            email='sm.statuses@example.test',
            full_name='Status SM',
            password='Password123!',
            role=Role.SENIOR_MANAGER,
            must_change_password=False,
        )
        self.junior_manager = User.objects.create_user(
            email='jm.statuses@example.test',
            full_name='Status JM',
            password='Password123!',
            role=Role.JUNIOR_MANAGER,
            must_change_password=False,
        )
        self.team_lead = User.objects.create_user(
            email='tl.statuses@example.test',
            full_name='Status Team Lead',
            password='Password123!',
            role=Role.TEAM_LEAD,
            must_change_password=False,
        )
        self.sub_lead = User.objects.create_user(
            email='sl.statuses@example.test',
            full_name='Status Sub Lead',
            password='Password123!',
            role=Role.SUB_LEAD,
            must_change_password=False,
        )
        self.other_lead = User.objects.create_user(
            email='other.tl.statuses@example.test',
            full_name='Other Team Lead',
            password='Password123!',
            role=Role.TEAM_LEAD,
            must_change_password=False,
        )
        self.reporting_user = User.objects.create_user(
            email='rep.statuses@example.test',
            full_name='Reporting User',
            password='Password123!',
            role=Role.REPORTING_TEAM,
            must_change_password=False,
        )
        self.associate = User.objects.create_user(
            email='assoc.statuses@example.test',
            full_name='Status Associate',
            password='Password123!',
            role=Role.ASSOCIATE_ANALYST,
            must_change_password=False,
        )
        self.associate.reporting_to.add(self.team_lead, self.sub_lead)
        self.junior_manager.reporting_to.add(self.senior_manager)
        self.team_lead.reporting_to.add(self.junior_manager)

        self.client = APIClient()

    def _create_app(self, *, status=ApplicationStatus.SUBMITTED, assigned_employee=None):
        emp = assigned_employee or self.associate
        return Application.objects.create(
            candidate_name='L1 L2 Candidate',
            candidate_email='l1l2.cand@example.test',
            candidate_phone='9876543210',
            client_name='Acme Client',
            position='Python Engineer',
            technology='Python, Django',
            experience=Decimal('4.0'),
            assigned_employee=emp,
            status=status,
            remarks='Job Code: PPW - 0101',
            recruiter=emp.email,
        )

    def test_application_status_choices_include_all_eight_exact_labels(self):
        choice_values = set(ApplicationStatus.values)
        for label in APPLICANTS_NEW_STATUS_LABELS:
            self.assertIn(label, choice_values)

    def test_team_lead_and_sub_lead_can_persist_all_eight_statuses_record_history_and_reload(self):
        today_iso = timezone.now().date().isoformat()
        app = self._create_app(status=ApplicationStatus.SUBMITTED)
        self.client.force_authenticate(user=self.team_lead)

        for label in APPLICANTS_NEW_STATUS_LABELS:
            patch_resp = self.client.patch(
                f'/api/applications/{app.id}/',
                {'status': label},
                format='json',
            )
            self.assertEqual(patch_resp.status_code, http_status.HTTP_200_OK, label)
            self.assertEqual(patch_resp.data['status'], label)

            note_resp = self.client.post(
                f'/api/applications/{app.id}/add-note/',
                {'content': f'Status updated to {label}.'},
                format='json',
            )
            self.assertEqual(note_resp.status_code, http_status.HTTP_201_CREATED, label)

            list_resp = self.client.get(
                f'/api/applications/?is_job_posting=false&start_date={today_iso}&end_date={today_iso}'
            )
            self.assertEqual(list_resp.status_code, http_status.HTTP_200_OK)
            items = list_resp.data.get('results', list_resp.data)
            matched = [item for item in items if item['id'] == app.id]
            self.assertEqual(len(matched), 1)
            self.assertEqual(matched[0]['status'], label)
            self.assertEqual(matched[0]['transition_dates'].get(label), today_iso)

            detail_resp = self.client.get(f'/api/applications/{app.id}/')
            self.assertEqual(detail_resp.status_code, http_status.HTTP_200_OK)
            self.assertEqual(detail_resp.data['status'], label)
            self.assertTrue(
                any(n['content'] == f'Status updated to {label}.' for n in detail_resp.data['notes'])
            )

        self.assertEqual(
            Note.objects.filter(application=app, content__startswith='Status updated to ').count(),
            1 + len(APPLICANTS_NEW_STATUS_LABELS) * 2,
        )

        # Sub Lead can also set via PATCH, PUT, and POST create
        self.client.force_authenticate(user=self.sub_lead)
        sub_patch = self.client.patch(
            f'/api/applications/{app.id}/',
            {'status': 'Screen reject'},
            format='json',
        )
        self.assertEqual(sub_patch.status_code, http_status.HTTP_200_OK)
        self.assertEqual(sub_patch.data['status'], 'Screen reject')

        sub_put = self.client.put(
            f'/api/applications/{app.id}/',
            {
                'candidate_name': app.candidate_name,
                'candidate_email': app.candidate_email,
                'candidate_phone': app.candidate_phone,
                'client_name': app.client_name,
                'position': app.position,
                'technology': app.technology,
                'experience': '4.0',
                'status': 'Candidate drop',
                'remarks': app.remarks,
            },
            format='json',
        )
        self.assertEqual(sub_put.status_code, http_status.HTTP_200_OK)
        self.assertEqual(sub_put.data['status'], 'Candidate drop')

        sub_create = self.client.post(
            '/api/applications/',
            {
                'candidate_name': 'Direct SubLead Candidate',
                'candidate_email': 'direct.sl@example.test',
                'candidate_phone': '9000011111',
                'client_name': 'Acme Client',
                'position': 'QA Engineer',
                'technology': 'Pytest',
                'experience': '3.0',
                'assigned_employee_id': self.associate.email,
                'status': 'L2 selected',
                'remarks': 'Job Code: PPW - 0102',
            },
            format='json',
        )
        self.assertEqual(sub_create.status_code, http_status.HTTP_201_CREATED)
        self.assertEqual(sub_create.data['status'], 'L2 selected')

    def test_unauthorized_roles_receive_403_on_patch_put_create_without_mutating_state(self):
        app = self._create_app(status=ApplicationStatus.SUBMITTED)
        initial_note_count = Note.objects.filter(application=app).count()

        denied_users = [
            self.admin,
            self.ceo,
            self.senior_manager,
            self.junior_manager,
            self.associate,
            self.reporting_user,
        ]

        # Admin must be rejected for all eight restricted statuses via PATCH
        self.client.force_authenticate(user=self.admin)
        for label in APPLICANTS_NEW_STATUS_LABELS:
            resp = self.client.patch(
                f'/api/applications/{app.id}/',
                {'status': label},
                format='json',
            )
            self.assertEqual(resp.status_code, http_status.HTTP_403_FORBIDDEN, f'ADMIN allowed {label}')

        for denied_user in denied_users:
            self.client.force_authenticate(user=denied_user)
            patch_resp = self.client.patch(
                f'/api/applications/{app.id}/',
                {'status': 'L1 scheduled'},
                format='json',
            )
            self.assertEqual(patch_resp.status_code, http_status.HTTP_403_FORBIDDEN, denied_user.role)

            put_resp = self.client.put(
                f'/api/applications/{app.id}/',
                {
                    'candidate_name': app.candidate_name,
                    'candidate_email': app.candidate_email,
                    'candidate_phone': app.candidate_phone,
                    'client_name': app.client_name,
                    'position': app.position,
                    'technology': app.technology,
                    'experience': '4.0',
                    'status': 'L2 rejected',
                    'remarks': app.remarks,
                },
                format='json',
            )
            self.assertEqual(put_resp.status_code, http_status.HTTP_403_FORBIDDEN, denied_user.role)

            before_count = Application.objects.count()
            create_resp = self.client.post(
                '/api/applications/',
                {
                    'candidate_name': 'Blocked Create Candidate',
                    'candidate_email': 'blocked.create@example.test',
                    'client_name': 'Acme Client',
                    'position': 'Backend Dev',
                    'technology': 'Python',
                    'experience': '2.0',
                    'status': 'Screen reject',
                    'remarks': 'Job Code: PPW - 0103',
                },
                format='json',
            )
            self.assertEqual(create_resp.status_code, http_status.HTTP_403_FORBIDDEN, denied_user.role)
            self.assertEqual(Application.objects.count(), before_count)

        app.refresh_from_db()
        self.assertEqual(app.status, ApplicationStatus.SUBMITTED)
        self.assertEqual(Note.objects.filter(application=app).count(), initial_note_count)

        # CareerPortalApplicantViewSet routes also enforce the same 403 restriction
        job_row = Application.objects.create(
            candidate_name='',
            client_name='Acme Client',
            position='Python Engineer',
            technology='Python',
            experience=Decimal('3.0'),
            country='India',
            status=ApplicationStatus.NEW,
            remarks='Job Code: PPW - 0104',
        )
        portal_app = CareerPortalApplicant.objects.create(
            job=job_row,
            first_name='Portal',
            last_name='Applicant',
            mobile_number='9876500000',
            email='portal.cand@example.test',
            qualification='B.Tech',
            years_of_experience=Decimal('3.0'),
            expected_pay=Decimal('800000.00'),
            primary_skills='Python',
            current_ctc=Decimal('600000.00'),
            current_company='OldCo',
            state='Telangana',
            city='Hyderabad',
            status='New',
        )
        self.client.force_authenticate(user=self.admin)
        for method, url in [
            ('patch', f'/api/applications/career-portal-applicants/{portal_app.id}/'),
            ('put', f'/api/applications/career-portal-applicants/{portal_app.id}/'),
            ('post', f'/api/applications/career-portal-applicants/{portal_app.id}/update-status/'),
            ('patch', f'/api/applications/career-portal-applicants/{portal_app.id}/update-status/'),
        ]:
            payload = (
                {'status': 'L1 selected'}
                if 'update-status' in url or method == 'patch'
                else {
                    'job': job_row.id,
                    'first_name': 'Portal',
                    'last_name': 'Applicant',
                    'mobile_number': '9876500000',
                    'email': 'portal.cand@example.test',
                    'qualification': 'B.Tech',
                    'years_of_experience': '3.0',
                    'expected_pay': '800000.00',
                    'primary_skills': 'Python',
                    'current_ctc': '600000.00',
                    'current_company': 'OldCo',
                    'state': 'Telangana',
                    'city': 'Hyderabad',
                    'status': 'L1 selected',
                }
            )
            resp = getattr(self.client, method)(url, payload, format='json')
            self.assertEqual(resp.status_code, http_status.HTTP_403_FORBIDDEN, f'{method} {url}')
        portal_app.refresh_from_db()
        self.assertEqual(portal_app.status, 'New')

    def test_team_lead_cannot_update_unowned_application_to_restricted_status(self):
        app = self._create_app(status=ApplicationStatus.SUBMITTED)
        self.client.force_authenticate(user=self.other_lead)
        resp = self.client.patch(
            f'/api/applications/{app.id}/',
            {'status': 'L1 scheduled'},
            format='json',
        )
        self.assertEqual(resp.status_code, http_status.HTTP_404_NOT_FOUND)
        app.refresh_from_db()
        self.assertEqual(app.status, ApplicationStatus.SUBMITTED)

    def test_viewing_and_unrelated_edits_allowed_for_application_already_in_restricted_status(self):
        app = self._create_app(status=ApplicationStatus.SUBMITTED)
        self.client.force_authenticate(user=self.team_lead)
        tl_resp = self.client.patch(
            f'/api/applications/{app.id}/',
            {'status': 'L1 scheduled'},
            format='json',
        )
        self.assertEqual(tl_resp.status_code, http_status.HTTP_200_OK)
        self.client.post(
            f'/api/applications/{app.id}/add-note/',
            {'content': 'Status updated to L1 scheduled.'},
            format='json',
        )

        # Existing viewers still see saved restricted status and history
        for viewer in [self.admin, self.ceo, self.associate, self.reporting_user]:
            self.client.force_authenticate(user=viewer)
            detail_resp = self.client.get(f'/api/applications/{app.id}/')
            self.assertEqual(detail_resp.status_code, http_status.HTTP_200_OK, viewer.role)
            self.assertEqual(detail_resp.data['status'], 'L1 scheduled')
            self.assertIn('L1 scheduled', detail_resp.data['transition_dates'])
            self.assertTrue(
                any('L1 scheduled' in n['content'] for n in detail_resp.data['notes'])
            )

        # Admin can edit unrelated fields via PATCH and PUT without changing restricted status
        self.client.force_authenticate(user=self.admin)
        patch_unrelated = self.client.patch(
            f'/api/applications/{app.id}/',
            {'candidate_phone': '9111222333'},
            format='json',
        )
        self.assertEqual(patch_unrelated.status_code, http_status.HTTP_200_OK)
        self.assertEqual(patch_unrelated.data['candidate_phone'], '9111222333')
        self.assertEqual(patch_unrelated.data['status'], 'L1 scheduled')

        put_same_status = self.client.put(
            f'/api/applications/{app.id}/',
            {
                'candidate_name': app.candidate_name,
                'candidate_email': app.candidate_email,
                'candidate_phone': '9222333444',
                'client_name': app.client_name,
                'position': app.position,
                'technology': app.technology,
                'experience': '4.0',
                'status': 'L1 scheduled',
                'remarks': app.remarks,
            },
            format='json',
        )
        self.assertEqual(put_same_status.status_code, http_status.HTTP_200_OK)
        self.assertEqual(put_same_status.data['candidate_phone'], '9222333444')
        self.assertEqual(put_same_status.data['status'], 'L1 scheduled')

        # Changing from one restricted status to another restricted status is still denied for Admin
        denied_switch = self.client.patch(
            f'/api/applications/{app.id}/',
            {'status': 'L2 scheduled'},
            format='json',
        )
        self.assertEqual(denied_switch.status_code, http_status.HTTP_403_FORBIDDEN)
        app.refresh_from_db()
        self.assertEqual(app.status, 'L1 scheduled')

        # Admin can still transition back to an unrestricted standard status
        allowed_standard = self.client.patch(
            f'/api/applications/{app.id}/',
            {'status': ApplicationStatus.REJECTED},
            format='json',
        )
        self.assertEqual(allowed_standard.status_code, http_status.HTTP_200_OK)
        self.assertEqual(allowed_standard.data['status'], ApplicationStatus.REJECTED)

    def test_new_l1_l2_and_screening_statuses_do_not_inflate_dashboard_or_hierarchy_metrics(self):
        for idx, label in enumerate(APPLICANTS_NEW_STATUS_LABELS):
            app = Application.objects.create(
                candidate_name=f'Cand {idx}',
                candidate_email=f'cand{idx}@example.test',
                client_name='Acme Client',
                position='Backend Dev',
                technology='Python',
                experience=Decimal('3.0'),
                assigned_employee=self.associate,
                status=label,
                remarks=f'Job Code: PPW - 020{idx}',
                recruiter=self.associate.email,
            )
            Note.objects.filter(application=app).update(created_at=timezone.now())

        today_iso = timezone.now().date().isoformat()
        self.client.force_authenticate(user=self.admin)
        stats_resp = self.client.get(
            f'/api/applications/hierarchy-stats/?start_date={today_iso}&end_date={today_iso}'
        )
        self.assertEqual(stats_resp.status_code, http_status.HTTP_200_OK)
        assoc_metrics = stats_resp.data['user_metrics'].get(self.associate.email.lower())
        self.assertIsNotNone(assoc_metrics)
        self.assertEqual(assoc_metrics['submissions'], 0)
        self.assertEqual(assoc_metrics['interviews'], 0)
        self.assertEqual(assoc_metrics['offers'], 0)
        self.assertEqual(assoc_metrics['offerAccepted'], 0)
        self.assertEqual(assoc_metrics['onboard'], 0)

        self.client.force_authenticate(user=self.associate)
        dash_resp = self.client.get('/api/applications/dashboard-stats/')
        self.assertEqual(dash_resp.status_code, http_status.HTTP_200_OK)
        self.assertEqual(dash_resp.data['placed_candidates'], 0)
