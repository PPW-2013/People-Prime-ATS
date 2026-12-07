from datetime import datetime, timezone as dt_timezone
from django.core.cache import cache
from django.test import TestCase, override_settings
from rest_framework import status
from rest_framework.test import APIRequestFactory, force_authenticate

from applications.models import Application, Note
from applications.views import ApplicationViewSet, invalidate_hierarchy_stats_cache
from teams.models import Team
from users.models import User, Role


def utc_dt(year, month, day, hour=12, minute=0, second=0):
    return datetime(year, month, day, hour, minute, second, tzinfo=dt_timezone.utc)


@override_settings(
    CACHES={
        'default': {
            'BACKEND': 'django.core.cache.backends.locmem.LocMemCache',
            'LOCATION': 'hierarchy-job-count-fix-tests',
        }
    }
)
class HierarchyJobCountRegressionTests(TestCase):
    """
    Regression tests covering the December 7, 2026 hierarchy Jobs Count discrepancy
    across ApplicationViewSet.hierarchy_stats and ApplicationViewSet.hierarchy_drilldown.
    """

    def setUp(self):
        cache.clear()
        self.factory = APIRequestFactory()
        self.stats_view = ApplicationViewSet.as_view({'get': 'hierarchy_stats'})
        self.drilldown_view = ApplicationViewSet.as_view({'post': 'hierarchy_drilldown'})

        self.admin = User.objects.create(
            email='admin@people-prime.com',
            full_name='Admin User',
            role=Role.ADMIN,
            is_active=True,
        )
        self.team_lead = User.objects.create(
            email='sudher.p@people-prime.com',
            full_name='Meher Sudher Polisetty',
            role=Role.TEAM_LEAD,
            is_active=True,
        )
        self.sandhya = User.objects.create(
            email='sandhya@people-prime.com',
            full_name='Sandhya Gandi',
            role=Role.SUB_LEAD,
            is_active=True,
        )
        self.sandhya.reporting_to.add(self.team_lead)

        self.pandu = User.objects.create(
            email='pandusandeep.a@people-prime.com',
            full_name='Pandu Sandeep Amrutaluri',
            role=Role.ASSOCIATE_ANALYST,
            is_active=True,
        )
        self.pandu.reporting_to.add(self.sandhya)

        self.sathvika = User.objects.create(
            email='sathvika@people-prime.com',
            full_name='Sathvika Kokala',
            role=Role.ASSOCIATE_ANALYST,
            is_active=True,
        )
        self.sathvika.reporting_to.add(self.sandhya)

        self.vijayalakshmi = User.objects.create(
            email='vijayalakshmi.d@people-prime.com',
            full_name='Vijayalakshmi Dasari',
            role=Role.ASSOCIATE_ANALYST,
            is_active=True,
        )
        self.vijayalakshmi.reporting_to.add(self.sandhya)

        self.jayakumar = User.objects.create(
            email='jayakumar.v@people-prime.com',
            full_name='Jaya Kumar Reddy Veeram',
            role=Role.ASSOCIATE_ANALYST,
            is_active=True,
        )

        self.vigneesh = User.objects.create(
            email='Vigneesh.S@people-prime.com',
            full_name='Vigneesh sugumaran',
            role=Role.SUB_LEAD,
            is_active=True,
        )
        self.bhavi = User.objects.create(
            email='bhavi.m@people-prime.com',
            full_name='Bhavatharani M S',
            role=Role.ASSOCIATE_ANALYST,
            is_active=True,
        )
        self.bhavi.reporting_to.add(self.vigneesh)

        self.sandhya_team = Team.objects.create(name='Sandhya Gandi', team_lead=self.team_lead)
        self.sandhya.teams.add(self.sandhya_team)
        self.pandu.teams.add(self.sandhya_team)
        self.sathvika.teams.add(self.sandhya_team)
        self.vijayalakshmi.teams.add(self.sandhya_team)

        self.vigneesh_team = Team.objects.create(name='Vigneesh Team', team_lead=self.vigneesh)
        self.vigneesh.teams.add(self.vigneesh_team)
        self.bhavi.teams.add(self.vigneesh_team)

    def _create_app(self, created_at=None, **kwargs):
        app = Application.objects.create(**kwargs)
        if created_at is not None:
            Application.objects.filter(pk=app.pk).update(created_at=created_at)
            Note.objects.filter(application=app).update(created_at=created_at)
            app.refresh_from_db()
        return app

    def _create_note(self, application, author, content, created_at=None):
        existing = Note.objects.filter(application=application, content=content).first()
        if existing:
            if created_at is not None:
                Note.objects.filter(pk=existing.pk).update(created_at=created_at)
                existing.refresh_from_db()
            return existing
        note = Note.objects.create(application=application, author=author, content=content)
        if created_at is not None:
            Note.objects.filter(pk=note.pk).update(created_at=created_at)
            note.refresh_from_db()
        return note

    def _get_stats(self, start_date=None, end_date=None, user=None):
        invalidate_hierarchy_stats_cache()
        url = '/api/applications/hierarchy-stats/'
        if start_date and end_date:
            url += f'?start_date={start_date}&end_date={end_date}'
        req = self.factory.get(url)
        force_authenticate(req, user=user or self.admin)
        resp = self.stats_view(req)
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        return resp.data['user_metrics']

    def _get_drilldown(self, metric_type, emails, start_date=None, end_date=None, user=None):
        payload = {
            'metric_type': metric_type,
            'emails': emails,
        }
        if start_date and end_date:
            payload['start_date'] = start_date
            payload['end_date'] = end_date
        req = self.factory.post('/api/applications/hierarchy-drilldown/', payload, format='json')
        force_authenticate(req, user=user or self.admin)
        resp = self.drilldown_view(req)
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        return resp.data

    def _aggregated_job_codes(self, metrics, emails):
        codes = set()
        for email in emails:
            for code in metrics.get(email.lower(), {}).get('jobCodes', []):
                codes.add(code.upper().strip())
        return codes

    @staticmethod
    def _extract_codes_from_drilldown(drilldown_data):
        codes = set()
        for row in drilldown_data.get('results', []):
            code = ApplicationViewSet.extract_job_code_fast(row.get('remarks'))
            if code and code != 'N/A':
                codes.add(code.upper().strip())
            else:
                codes.add(f"PPW-{str(row['id']).zfill(4)}")
        return codes

    def test_01_original_sandhya_discrepancy_orphan_historical_candidate_does_not_inflate_jobs_count(self):
        """
        Test 1: Historical July 17, 2026 candidate applications referencing non-existent
        PPW - 9702 (Electrical Engineer / Wipro) must not attach to Vigneesh's December 7, 2026
        job PPW - 101959 or inflate Sandhya's Jobs Count.
        """
        july_dt = utc_dt(2026, 7, 17, 13, 22, 11)
        dec_dt = utc_dt(2026, 12, 7, 6, 34, 27)

        cand_9702 = self._create_app(
            created_at=july_dt,
            candidate_name='Pawanjay kumar lal',
            candidate_email='pawanjay@example.com',
            position='Electrical Engineer',
            client_name='Wipro',
            technology='Electrical',
            experience=4.0,
            recruiter='sandhya@people-prime.com',
            assigned_employee=self.jayakumar,
            status='Submitted',
            remarks='Job Code: PPW - 9702\nLocation: Bangalore',
        )
        cand_9703 = self._create_app(
            created_at=july_dt,
            candidate_name='VIJAYCHANDER V',
            candidate_email='vijaychander@example.com',
            position='Electrical Engineer',
            client_name='Wipro',
            technology='Electrical',
            experience=5.0,
            recruiter='sandhya@people-prime.com',
            assigned_employee=self.pandu,
            status='Submitted',
            remarks='Job Code: PPW - 9702\nLocation: Bangalore',
        )
        cand_9704 = self._create_app(
            created_at=july_dt,
            candidate_name='Sameer Bhalchandra Sutar',
            candidate_email='sameer@example.com',
            position='Electrical Engineer',
            client_name='Wipro',
            technology='Electrical',
            experience=6.0,
            recruiter='sandhya@people-prime.com',
            assigned_employee=None,
            status='Submitted',
            remarks='Job Code: PPW - 9702\nLocation: Bangalore',
        )

        # Vigneesh's unrelated job created on Dec 7, 2026
        self._create_app(
            created_at=dec_dt,
            candidate_name='',
            position='Electrical Engineer',
            client_name='Wipro',
            technology='Electrical',
            experience=3.0,
            country='India',
            recruiter='Vigneesh.S@people-prime.com',
            assigned_employee=self.bhavi,
            status='New',
            remarks='Job Code: PPW - 101959\nJob Status: Active',
        )

        metrics = self._get_stats('2026-12-07', '2026-12-07')
        sandhya_subtree = [
            'sandhya@people-prime.com',
            'pandusandeep.a@people-prime.com',
            'sathvika@people-prime.com',
            'vijayalakshmi.d@people-prime.com',
        ]
        self.assertEqual(metrics['sandhya@people-prime.com']['jobsCount'], 0)
        self.assertEqual(metrics['sandhya@people-prime.com']['jobCodes'], [])
        self.assertEqual(metrics['pandusandeep.a@people-prime.com']['jobsCount'], 0)
        self.assertEqual(len(self._aggregated_job_codes(metrics, sandhya_subtree)), 0)

        dd_sandhya = self._get_drilldown('JOBS', sandhya_subtree, '2026-12-07', '2026-12-07', user=self.sandhya)
        self.assertEqual(dd_sandhya['count'], 0)
        self.assertEqual(dd_sandhya['results'], [])

        # Unrelated job must be counted accurately under its actual owner (Vigneesh & Bhavi)
        self.assertEqual(metrics['vigneesh.s@people-prime.com']['jobsCount'], 1)
        self.assertEqual(metrics['vigneesh.s@people-prime.com']['jobCodes'], ['PPW - 101959'])
        self.assertEqual(metrics['bhavi.m@people-prime.com']['jobsCount'], 1)
        dd_vigneesh = self._get_drilldown(
            'JOBS',
            ['Vigneesh.S@people-prime.com', 'bhavi.m@people-prime.com'],
            '2026-12-07',
            '2026-12-07',
        )
        self.assertEqual(dd_vigneesh['count'], 1)
        self.assertEqual(self._extract_codes_from_drilldown(dd_vigneesh), {'PPW - 101959'})

        # Historical candidate records remain intact and available
        self.assertTrue(Application.objects.filter(id__in=[cand_9702.id, cand_9703.id, cand_9704.id]).count() == 3)

    def test_02_legitimate_job_created_by_sandhya_and_drilldown_parity(self):
        """
        Test 2: A real job created by Sandhya appears in both Jobs Count and Jobs drilldown,
        even when Vigneesh's unrelated job with the same title/client as an orphan historical
        candidate also exists on the same day.
        """
        self._create_app(
            created_at=utc_dt(2026, 7, 17, 13, 22, 11),
            candidate_name='VIJAYCHANDER V',
            candidate_email='vijay@example.com',
            position='Electrical Engineer',
            client_name='Wipro',
            technology='Electrical',
            experience=5.0,
            recruiter='sandhya@people-prime.com',
            assigned_employee=self.pandu,
            status='Submitted',
            remarks='Job Code: PPW - 9702',
        )
        self._create_app(
            created_at=utc_dt(2026, 12, 7, 6, 34, 27),
            candidate_name='',
            position='Electrical Engineer',
            client_name='Wipro',
            technology='Electrical',
            experience=3.0,
            country='India',
            recruiter='Vigneesh.S@people-prime.com',
            assigned_employee=self.bhavi,
            status='New',
            remarks='Job Code: PPW - 101959',
        )
        self._create_app(
            created_at=utc_dt(2026, 12, 7, 6, 47, 52),
            candidate_name='',
            position='Senior Software Engineer',
            client_name='Lyric Ai',
            technology='Python',
            experience=5.0,
            country='India',
            recruiter='sandhya@people-prime.com',
            assigned_employee=self.sathvika,
            status='New',
            remarks='Job Code: PPW - 101990',
        )

        metrics = self._get_stats('2026-12-07', '2026-12-07')
        sandhya_subtree = ['sandhya@people-prime.com', 'sathvika@people-prime.com', 'pandusandeep.a@people-prime.com']

        self.assertEqual(metrics['sandhya@people-prime.com']['jobsCount'], 1)
        self.assertEqual(metrics['sandhya@people-prime.com']['jobCodes'], ['PPW - 101990'])
        self.assertEqual(self._aggregated_job_codes(metrics, sandhya_subtree), {'PPW - 101990'})

        dd_self = self._get_drilldown('JOBS', ['sandhya@people-prime.com'], '2026-12-07', '2026-12-07', user=self.sandhya)
        dd_team = self._get_drilldown('JOBS', sandhya_subtree, '2026-12-07', '2026-12-07', user=self.sandhya)
        self.assertEqual(dd_self['count'], 1)
        self.assertEqual(dd_team['count'], 1)
        self.assertEqual(self._extract_codes_from_drilldown(dd_team), {'PPW - 101990'})

    def test_03_multiple_recruiter_assignments_count_once_per_hierarchy(self):
        """
        Test 3: Multiple Application rows sharing the same job code for different
        recruiters count as 1 unique job at both creator and aggregated hierarchy levels.
        """
        dec_dt = utc_dt(2026, 12, 7, 6, 47, 52)
        for emp in [self.sathvika, self.vijayalakshmi, self.pandu]:
            self._create_app(
                created_at=dec_dt,
                candidate_name='',
                position='Senior Software Engineer',
                client_name='Lyric Ai',
                technology='Python',
                experience=5.0,
                country='India',
                recruiter='sandhya@people-prime.com',
                assigned_employee=emp,
                status='New',
                remarks='Job Code: PPW - 101990',
            )

        metrics = self._get_stats('2026-12-07', '2026-12-07')
        sandhya_subtree = [
            'sandhya@people-prime.com',
            'sathvika@people-prime.com',
            'vijayalakshmi.d@people-prime.com',
            'pandusandeep.a@people-prime.com',
        ]
        for email in sandhya_subtree:
            self.assertEqual(metrics[email]['jobsCount'], 1)
            self.assertEqual(metrics[email]['jobCodes'], ['PPW - 101990'])

        self.assertEqual(len(self._aggregated_job_codes(metrics, sandhya_subtree)), 1)
        dd_team = self._get_drilldown('JOBS', sandhya_subtree, '2026-12-07', '2026-12-07')
        self.assertEqual(dd_team['count'], 1)
        self.assertEqual(len(dd_team['results'][0]['associatedApps']), 3)

    def test_04_valid_historical_candidate_association_preserves_pipeline_without_double_counting(self):
        """
        Test 4: A candidate application referencing an existing job code preserves
        candidate attribution and pipeline metrics while never double-counting the job
        or synthesizing a job count on candidate submission date.
        """
        job_dt = utc_dt(2026, 7, 15, 10, 0, 0)
        cand_dt = utc_dt(2026, 7, 17, 14, 0, 0)

        self._create_app(
            created_at=job_dt,
            candidate_name='',
            position='Backend Engineer',
            client_name='Acme Corp',
            technology='Django',
            experience=4.0,
            country='India',
            recruiter='sandhya@people-prime.com',
            assigned_employee=self.sathvika,
            status='New',
            remarks='Job Code: PPW - 9001',
        )
        cand = self._create_app(
            created_at=cand_dt,
            candidate_name='Valid Candidate',
            candidate_email='valid.cand@example.com',
            position='Backend Engineer',
            client_name='Acme Corp',
            technology='Django',
            experience=4.0,
            recruiter='sathvika@people-prime.com',
            assigned_employee=self.sathvika,
            status='Submitted',
            remarks='Job Code: PPW - 9001',
        )
        self._create_note(cand, self.sathvika, 'Status updated to Submitted.', created_at=cand_dt)

        # On job creation date: 1 job, 0 submissions
        m_job_day = self._get_stats('2026-07-15', '2026-07-15')
        self.assertEqual(m_job_day['sathvika@people-prime.com']['jobsCount'], 1)
        self.assertEqual(m_job_day['sathvika@people-prime.com']['submissions'], 0)

        # On candidate submission date: 0 new jobs, 1 submission
        m_cand_day = self._get_stats('2026-07-17', '2026-07-17')
        self.assertEqual(m_cand_day['sathvika@people-prime.com']['jobsCount'], 0)
        self.assertEqual(m_cand_day['sathvika@people-prime.com']['submissions'], 1)
        self.assertEqual(m_cand_day['sathvika@people-prime.com']['submissionIds'], [cand.id])

        # Across full range: job counted once (not double-counted by candidate), submission = 1
        m_range = self._get_stats('2026-07-15', '2026-07-17')
        self.assertEqual(m_range['sathvika@people-prime.com']['jobsCount'], 1)
        self.assertEqual(m_range['sathvika@people-prime.com']['submissions'], 1)

        dd_jobs = self._get_drilldown('JOBS', ['sathvika@people-prime.com'], '2026-07-15', '2026-07-17')
        dd_subs = self._get_drilldown('SUBMISSIONS', ['sathvika@people-prime.com'], '2026-07-15', '2026-07-17')
        self.assertEqual(dd_jobs['count'], 1)
        self.assertEqual(dd_subs['count'], 1)

    def test_05_chronological_fallback_protection_never_attaches_future_job(self):
        """
        Test 5: Chronological position/client fallback must never resolve a candidate
        application to a job created after the candidate's creation timestamp.
        """
        earlier_job = self._create_app(
            created_at=utc_dt(2026, 7, 10, 9, 0, 0),
            candidate_name='',
            position='Electrical Engineer',
            client_name='Wipro',
            technology='Electrical',
            experience=3.0,
            country='India',
            recruiter='sandhya@people-prime.com',
            assigned_employee=self.pandu,
            status='New',
            remarks='Job Code: PPW - 8000',
        )
        cand_july = utc_dt(2026, 7, 17, 13, 0, 0)
        future_job = self._create_app(
            created_at=utc_dt(2026, 12, 7, 6, 34, 27),
            candidate_name='',
            position='Electrical Engineer',
            client_name='Wipro',
            technology='Electrical',
            experience=3.0,
            country='India',
            recruiter='Vigneesh.S@people-prime.com',
            assigned_employee=self.bhavi,
            status='New',
            remarks='Job Code: PPW - 101959',
        )

        # Tuple index 0=id, 10=created_at
        earlier_tuple = (earlier_job.id, '', '', 'Electrical Engineer', 'Wipro', 'PPW - 8000', '', '', 'New', '', earlier_job.created_at)
        future_tuple = (future_job.id, '', '', 'Electrical Engineer', 'Wipro', 'PPW - 101959', '', '', 'New', '', future_job.created_at)

        # Only future job exists -> must return None
        self.assertIsNone(ApplicationViewSet._resolve_fallback_parent_job([future_tuple], cand_july))
        # Same-day earlier candidate vs later job -> must return None
        self.assertIsNone(
            ApplicationViewSet._resolve_fallback_parent_job([future_tuple], utc_dt(2026, 12, 7, 5, 0, 0))
        )
        # Both earlier and future jobs exist -> must select earlier job, never future job
        resolved = ApplicationViewSet._resolve_fallback_parent_job([future_tuple, earlier_tuple], cand_july)
        self.assertIsNotNone(resolved)
        self.assertEqual(resolved[0], earlier_job.id)

    def test_06_existing_hierarchy_aggregation_across_roles(self):
        """
        Test 6: Recruiter, sub-lead, and team-lead hierarchy counts aggregate cleanly
        without duplicate counting or cross-team leakage.
        """
        dec_dt = utc_dt(2026, 12, 7, 8, 0, 0)
        # Job 1: Assigned to TeamLead directly
        self._create_app(
            created_at=dec_dt,
            candidate_name='',
            position='Architect',
            client_name='Client A',
            technology='Cloud',
            experience=8.0,
            country='India',
            recruiter='sudher.p@people-prime.com',
            assigned_employee=self.team_lead,
            status='New',
            remarks='Job Code: PPW - 2001',
        )
        # Job 2: Created by Sandhya, shared across Sathvika & Vijayalakshmi
        for emp in [self.sathvika, self.vijayalakshmi]:
            self._create_app(
                created_at=dec_dt,
                candidate_name='',
                position='Data Engineer',
                client_name='Client B',
                technology='Spark',
                experience=5.0,
                country='India',
                recruiter='sandhya@people-prime.com',
                assigned_employee=emp,
                status='New',
                remarks='Job Code: PPW - 2002',
            )
        # Job 3: Created by Admin/TeamLead, assigned only to Pandu (under Sandhya)
        self._create_app(
            created_at=dec_dt,
            candidate_name='',
            position='QA Engineer',
            client_name='Client C',
            technology='Selenium',
            experience=3.0,
            country='India',
            recruiter='admin@people-prime.com',
            assigned_employee=self.pandu,
            status='New',
            remarks='Job Code: PPW - 2003',
        )
        # Job 4: Unrelated team (Vigneesh -> Bhavi)
        self._create_app(
            created_at=dec_dt,
            candidate_name='',
            position='Support Engineer',
            client_name='Client D',
            technology='Linux',
            experience=2.0,
            country='India',
            recruiter='Vigneesh.S@people-prime.com',
            assigned_employee=self.bhavi,
            status='New',
            remarks='Job Code: PPW - 2004',
        )

        metrics = self._get_stats('2026-12-07', '2026-12-07')

        # Individual recruiter counts
        self.assertEqual(metrics['sathvika@people-prime.com']['jobsCount'], 1)
        self.assertEqual(metrics['vijayalakshmi.d@people-prime.com']['jobsCount'], 1)
        self.assertEqual(metrics['pandusandeep.a@people-prime.com']['jobsCount'], 1)
        self.assertEqual(metrics['sandhya@people-prime.com']['jobsCount'], 1)  # Direct PPW - 2002
        self.assertEqual(metrics['sudher.p@people-prime.com']['jobsCount'], 1)  # Direct PPW - 2001

        # Sub-lead aggregated (Sandhya + her 3 reports): PPW - 2002, PPW - 2003 => 2
        sandhya_subtree = [
            'sandhya@people-prime.com',
            'sathvika@people-prime.com',
            'vijayalakshmi.d@people-prime.com',
            'pandusandeep.a@people-prime.com',
        ]
        self.assertEqual(self._aggregated_job_codes(metrics, sandhya_subtree), {'PPW - 2002', 'PPW - 2003'})
        dd_sublead = self._get_drilldown('JOBS', sandhya_subtree, '2026-12-07', '2026-12-07')
        self.assertEqual(dd_sublead['count'], 2)
        self.assertEqual(self._extract_codes_from_drilldown(dd_sublead), {'PPW - 2002', 'PPW - 2003'})

        # Team-lead aggregated (Meher + Sandhya + her 3 reports): PPW - 2001, 2002, 2003 => 3
        tl_subtree = ['sudher.p@people-prime.com'] + sandhya_subtree
        self.assertEqual(self._aggregated_job_codes(metrics, tl_subtree), {'PPW - 2001', 'PPW - 2002', 'PPW - 2003'})
        dd_tl = self._get_drilldown('JOBS', tl_subtree, '2026-12-07', '2026-12-07')
        self.assertEqual(dd_tl['count'], 3)
        self.assertEqual(self._extract_codes_from_drilldown(dd_tl), {'PPW - 2001', 'PPW - 2002', 'PPW - 2003'})

    def test_07_other_business_metrics_remain_intact(self):
        """
        Test 7: Submissions, interviews, offers sent, offers accepted, and onboarding
        metrics remain unchanged in both hierarchy_stats and hierarchy_drilldown.
        """
        dec_dt = utc_dt(2026, 12, 7, 9, 0, 0)
        self._create_app(
            created_at=dec_dt,
            candidate_name='',
            position='Platform Engineer',
            client_name='TechCorp',
            technology='Go',
            experience=4.0,
            country='India',
            recruiter='sandhya@people-prime.com',
            assigned_employee=self.sathvika,
            status='New',
            remarks='Job Code: PPW - 3001',
        )
        cand = self._create_app(
            created_at=dec_dt,
            candidate_name='Pipeline Candidate',
            candidate_email='pipeline@example.com',
            position='Platform Engineer',
            client_name='TechCorp',
            technology='Go',
            experience=4.0,
            recruiter='sathvika@people-prime.com',
            assigned_employee=self.sathvika,
            modified_by='Sathvika Kokala',
            status='Placed',
            remarks='Job Code: PPW - 3001',
        )
        for st in ['Submitted', 'Interview Scheduled', 'Offer Sent', 'Offer Accepted', 'Placed']:
            self._create_note(cand, self.sathvika, f'Status updated to {st}.', created_at=dec_dt)

        metrics = self._get_stats('2026-12-07', '2026-12-07')
        s_metrics = metrics['sathvika@people-prime.com']
        self.assertEqual(s_metrics['jobsCount'], 1)
        self.assertEqual(s_metrics['submissions'], 1)
        self.assertEqual(s_metrics['interviews'], 1)
        self.assertEqual(s_metrics['offers'], 1)
        self.assertEqual(s_metrics['offerAccepted'], 1)
        self.assertEqual(s_metrics['onboard'], 1)

        for mtype in ['JOBS', 'SUBMISSIONS', 'INTERVIEWS', 'OFFERS', 'OFFER_ACCEPTED', 'ONBOARD']:
            dd = self._get_drilldown(mtype, ['sathvika@people-prime.com'], '2026-12-07', '2026-12-07')
            self.assertEqual(dd['count'], 1, f'Drilldown mismatch for {mtype}')

    def test_08_drilldown_consistency_including_job_without_explicit_job_code(self):
        """
        Test 8: Job postings with auto-generated PPW - {id} or without an explicit PPW job
        code in remarks resolve identically in both hierarchy_stats and hierarchy_drilldown.
        """
        job_auto = self._create_app(
            created_at=utc_dt(2026, 12, 7, 10, 0, 0),
            candidate_name='',
            position='Security Analyst',
            client_name='FinBank',
            technology='SIEM',
            experience=3.0,
            country='India',
            recruiter='sandhya@people-prime.com',
            assigned_employee=self.sathvika,
            status='New',
            remarks='Description: Auto job code generated on save',
        )
        job_blank = self._create_app(
            created_at=utc_dt(2026, 12, 7, 10, 5, 0),
            candidate_name='',
            position='Network Analyst',
            client_name='FinBank',
            technology='Cisco',
            experience=3.0,
            country='India',
            recruiter='sandhya@people-prime.com',
            assigned_employee=self.sathvika,
            status='New',
            remarks='Description: Blank job code',
        )
        Application.objects.filter(pk=job_blank.pk).update(remarks='Description: Blank job code')

        expected_codes = {
            f'PPW - {str(job_auto.id).zfill(4)}',
            f'PPW-{str(job_blank.id).zfill(4)}',
        }

        metrics = self._get_stats('2026-12-07', '2026-12-07')
        self.assertEqual(metrics['sandhya@people-prime.com']['jobsCount'], 2)
        self.assertEqual(set(metrics['sandhya@people-prime.com']['jobCodes']), expected_codes)

        dd = self._get_drilldown('JOBS', ['sandhya@people-prime.com'], '2026-12-07', '2026-12-07')
        self.assertEqual(dd['count'], 2)
        self.assertEqual(self._extract_codes_from_drilldown(dd), expected_codes)

    def test_09_date_filters_single_day_multi_day_ddmmyyyy_and_utc_boundaries(self):
        """
        Test 9: Single-day, DD-MM-YYYY, multi-day, and exact UTC boundary dates filter
        jobs consistently across hierarchy_stats and hierarchy_drilldown.
        """
        # Before boundary: Dec 6 23:59:59 UTC
        self._create_app(
            created_at=utc_dt(2026, 12, 6, 23, 59, 59),
            candidate_name='',
            position='Job Before',
            client_name='Client X',
            technology='Java',
            experience=3.0,
            country='India',
            recruiter='sandhya@people-prime.com',
            assigned_employee=self.sathvika,
            status='New',
            remarks='Job Code: PPW - 4001',
        )
        # Start boundary: Dec 7 00:00:00 UTC
        self._create_app(
            created_at=utc_dt(2026, 12, 7, 0, 0, 0),
            candidate_name='',
            position='Job Start',
            client_name='Client X',
            technology='Java',
            experience=3.0,
            country='India',
            recruiter='sandhya@people-prime.com',
            assigned_employee=self.sathvika,
            status='New',
            remarks='Job Code: PPW - 4002',
        )
        # End boundary: Dec 7 23:59:59 UTC
        self._create_app(
            created_at=utc_dt(2026, 12, 7, 23, 59, 59),
            candidate_name='',
            position='Job End',
            client_name='Client X',
            technology='Java',
            experience=3.0,
            country='India',
            recruiter='sandhya@people-prime.com',
            assigned_employee=self.sathvika,
            status='New',
            remarks='Job Code: PPW - 4003',
        )
        # After boundary: Dec 8 00:00:00 UTC
        self._create_app(
            created_at=utc_dt(2026, 12, 8, 0, 0, 0),
            candidate_name='',
            position='Job After',
            client_name='Client X',
            technology='Java',
            experience=3.0,
            country='India',
            recruiter='sandhya@people-prime.com',
            assigned_employee=self.sathvika,
            status='New',
            remarks='Job Code: PPW - 4004',
        )

        # Single-day YYYY-MM-DD
        m_single = self._get_stats('2026-12-07', '2026-12-07')
        self.assertEqual(set(m_single['sandhya@people-prime.com']['jobCodes']), {'PPW - 4002', 'PPW - 4003'})
        dd_single = self._get_drilldown('JOBS', ['sandhya@people-prime.com'], '2026-12-07', '2026-12-07')
        self.assertEqual(self._extract_codes_from_drilldown(dd_single), {'PPW - 4002', 'PPW - 4003'})

        # Single-day DD-MM-YYYY
        m_dmy = self._get_stats('07-12-2026', '07-12-2026')
        self.assertEqual(set(m_dmy['sandhya@people-prime.com']['jobCodes']), {'PPW - 4002', 'PPW - 4003'})
        dd_dmy = self._get_drilldown('JOBS', ['sandhya@people-prime.com'], '07-12-2026', '07-12-2026')
        self.assertEqual(self._extract_codes_from_drilldown(dd_dmy), {'PPW - 4002', 'PPW - 4003'})

        # Multi-day inclusive range
        m_multi = self._get_stats('2026-12-06', '2026-12-08')
        self.assertEqual(
            set(m_multi['sandhya@people-prime.com']['jobCodes']),
            {'PPW - 4001', 'PPW - 4002', 'PPW - 4003', 'PPW - 4004'},
        )
        dd_multi = self._get_drilldown('JOBS', ['sandhya@people-prime.com'], '2026-12-06', '2026-12-08')
        self.assertEqual(
            self._extract_codes_from_drilldown(dd_multi),
            {'PPW - 4001', 'PPW - 4002', 'PPW - 4003', 'PPW - 4004'},
        )


@override_settings(
    CACHES={
        'default': {
            'BACKEND': 'django.core.cache.backends.locmem.LocMemCache',
            'LOCATION': 'balamoorthi-surendhar-sruthi-tests',
        }
    }
)
class BalamoorthiTeamSurendharSruthiRegressionTests(TestCase):
    """
    Regression tests for the Balamoorthi Tamilselvam team discrepancy involving
    Surendhar, Sruthi, and Vigneesh Sugumaran on 2026-12-07.
    """

    def setUp(self):
        cache.clear()
        self.factory = APIRequestFactory()
        self.stats_view = ApplicationViewSet.as_view({'get': 'hierarchy_stats'})
        self.drilldown_view = ApplicationViewSet.as_view({'post': 'hierarchy_drilldown'})
        self.job_postings_view = ApplicationViewSet.as_view({'get': 'job_postings'})

        self.admin = User.objects.create(
            email='admin@people-prime.com',
            full_name='Admin User',
            role=Role.ADMIN,
            is_active=True,
        )
        self.balamoorthi = User.objects.create(
            email='balamoorthi.t@people-prime.com',
            full_name='Balamoorthi  Tamilselvam',
            role=Role.TEAM_LEAD,
            is_active=True,
        )
        self.deeksha = User.objects.create(
            email='deeksha@people-prime.com',
            full_name='Deeksha Rajendran',
            role=Role.SUB_LEAD,
            is_active=True,
        )
        self.deeksha.reporting_to.add(self.balamoorthi)

        self.surendhar = User.objects.create(
            email='surendhar@people-prime.com',
            full_name='Surendhar',
            role=Role.SUB_LEAD,
            is_active=True,
        )
        self.surendhar.reporting_to.add(self.balamoorthi)
        self.surendhar_rec = User.objects.create(
            email='surendhar.rec@people-prime.com',
            full_name='Surendhar Recruiter',
            role=Role.ASSOCIATE_ANALYST,
            is_active=True,
        )
        self.surendhar_rec.reporting_to.add(self.surendhar)

        self.sruthi = User.objects.create(
            email='sruthi.s@people-prime.com',
            full_name='Sruthi',
            role=Role.SUB_LEAD,
            is_active=True,
        )
        self.sruthi.reporting_to.add(self.balamoorthi)
        self.vellaichamy = User.objects.create(
            email='vellaichamy.s@people-prime.com',
            full_name='Vellai Chamy S',
            role=Role.ASSOCIATE_ANALYST,
            is_active=True,
        )
        self.vellaichamy.reporting_to.add(self.sruthi)
        self.rajkumar = User.objects.create(
            email='rajkumar.c@people-prime.com',
            full_name='Raj Kumar C',
            role=Role.ASSOCIATE_ANALYST,
            is_active=True,
        )
        self.rajkumar.reporting_to.add(self.sruthi)

        self.vigneesh = User.objects.create(
            email='Vigneesh.S@people-prime.com',
            full_name='Vigneesh  sugumaran',
            role=Role.SUB_LEAD,
            is_active=True,
        )
        self.vigneesh.reporting_to.add(self.balamoorthi)
        self.bhavi = User.objects.create(
            email='bhavi.m@people-prime.com',
            full_name='Bhavatharani M S',
            role=Role.ASSOCIATE_ANALYST,
            is_active=True,
        )
        self.bhavi.reporting_to.add(self.vigneesh)

        self.team_deeksha = Team.objects.create(name='Deeksha Rajendran', team_lead=self.balamoorthi)
        self.balamoorthi.teams.add(self.team_deeksha)
        self.deeksha.teams.add(self.team_deeksha)

    def _create_app(self, created_at=None, **kwargs):
        app = Application.objects.create(**kwargs)
        if created_at is not None:
            Application.objects.filter(pk=app.pk).update(created_at=created_at)
            Note.objects.filter(application=app).update(created_at=created_at)
            app.refresh_from_db()
        return app

    def _get_stats(self, start_date='2026-12-07', end_date='2026-12-07', user=None):
        invalidate_hierarchy_stats_cache()
        req = self.factory.get(f'/api/applications/hierarchy-stats/?start_date={start_date}&end_date={end_date}')
        force_authenticate(req, user=user or self.balamoorthi)
        resp = self.stats_view(req)
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        return resp.data['user_metrics']

    def _get_drilldown(self, emails, start_date='2026-12-07', end_date='2026-12-07', user=None):
        req = self.factory.post(
            '/api/applications/hierarchy-drilldown/',
            {'metric_type': 'JOBS', 'emails': emails, 'start_date': start_date, 'end_date': end_date},
            format='json',
        )
        force_authenticate(req, user=user or self.balamoorthi)
        resp = self.drilldown_view(req)
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        return resp.data

    @staticmethod
    def _union_codes(metrics, emails):
        codes = set()
        for em in emails:
            for code in metrics.get(em.lower(), {}).get('jobCodes', []):
                codes.add(code.upper().strip())
        return codes

    def test_a_surendhar_one_actual_job_and_unrelated_historical_candidate(self):
        """A. Surendhar with one actual job and one unrelated historical candidate record -> Jobs Count = 1."""
        # Historical orphan candidate from July 17, 2026 under Surendhar matching Vigneesh's Dec 7 position/client
        self._create_app(
            created_at=utc_dt(2026, 7, 17, 13, 11, 2),
            candidate_name='Historical Candidate S1',
            candidate_email='hist.s1@example.com',
            position='Electrical Engineer',
            client_name='Wipro',
            technology='Electrical',
            experience=4.0,
            recruiter='surendhar@people-prime.com',
            assigned_employee=self.surendhar_rec,
            status='Submitted',
            remarks='Job Code: PPW - 7701',
        )
        # Vigneesh's Dec 7 job with same Electrical Engineer / Wipro
        self._create_app(
            created_at=utc_dt(2026, 12, 7, 6, 34, 27),
            candidate_name='',
            position='Electrical Engineer',
            client_name='Wipro',
            technology='Electrical',
            experience=3.0,
            country='India',
            recruiter='Vigneesh.S@people-prime.com',
            assigned_employee=self.bhavi,
            status='New',
            remarks='Job Code: PPW - 101959',
        )
        # Surendhar's 1 actual job on Dec 7
        self._create_app(
            created_at=utc_dt(2026, 12, 7, 7, 0, 0),
            candidate_name='',
            position='Cloud Security Engineer',
            client_name='Client S',
            technology='AWS',
            experience=5.0,
            country='India',
            recruiter='surendhar@people-prime.com',
            assigned_employee=self.surendhar_rec,
            status='New',
            remarks='Job Code: PPW - 102001',
        )

        metrics = self._get_stats()
        subtree = ['surendhar@people-prime.com', 'surendhar.rec@people-prime.com']
        self.assertEqual(metrics['surendhar@people-prime.com']['jobsCount'], 1)
        self.assertEqual(metrics['surendhar@people-prime.com']['jobCodes'], ['PPW - 102001'])
        self.assertEqual(self._union_codes(metrics, subtree), {'PPW - 102001'})

        dd = self._get_drilldown(subtree)
        self.assertEqual(dd['count'], 1)

    def test_b_sruthi_one_actual_job_and_unrelated_historical_candidate(self):
        """B. Sruthi with one actual job and historical July 2026 PPW - 6631 / PPW - 9628 orphan candidates -> Jobs Count = 1."""
        # Matches real local ats_local pattern: Sruthi's direct reports vellaichamy & rajkumar on July 2026 Electrical Engineer / WIPRO
        self._create_app(
            created_at=utc_dt(2026, 7, 14, 12, 53, 38),
            candidate_name='Dinesh Pachiappan',
            candidate_email='dinesh@example.com',
            position='Electrical Engineer',
            client_name='WIPRO',
            technology='Electrical',
            experience=4.0,
            recruiter='Vellai Chamy S',
            assigned_employee=self.vellaichamy,
            status='Submitted',
            remarks='Job Code: PPW - 6631',
        )
        self._create_app(
            created_at=utc_dt(2026, 7, 17, 13, 11, 2),
            candidate_name='Naved Khan',
            candidate_email='naved@example.com',
            position='ELECTRICAL ENGINEER',
            client_name='WIPRO',
            technology='Electrical',
            experience=5.0,
            recruiter='balamoorthi.t@people-prime.com',
            assigned_employee=self.rajkumar,
            status='Submitted',
            remarks='Job Code: PPW - 9628',
        )
        # Vigneesh's Dec 7 job (PPW - 101959)
        self._create_app(
            created_at=utc_dt(2026, 12, 7, 6, 34, 27),
            candidate_name='',
            position='Electrical Engineer',
            client_name='Wipro',
            technology='Electrical',
            experience=3.0,
            country='India',
            recruiter='Vigneesh.S@people-prime.com',
            assigned_employee=self.bhavi,
            status='New',
            remarks='Job Code: PPW - 101959',
        )
        # Sruthi's 1 actual job on Dec 7
        self._create_app(
            created_at=utc_dt(2026, 12, 7, 7, 15, 0),
            candidate_name='',
            position='Java Lead',
            client_name='Client R',
            technology='Java',
            experience=6.0,
            country='India',
            recruiter='sruthi.s@people-prime.com',
            assigned_employee=self.vellaichamy,
            status='New',
            remarks='Job Code: PPW - 102002',
        )

        metrics = self._get_stats()
        subtree = ['sruthi.s@people-prime.com', 'vellaichamy.s@people-prime.com', 'rajkumar.c@people-prime.com']
        self.assertEqual(metrics['sruthi.s@people-prime.com']['jobsCount'], 1)
        self.assertEqual(metrics['sruthi.s@people-prime.com']['jobCodes'], ['PPW - 102002'])
        self.assertEqual(self._union_codes(metrics, subtree), {'PPW - 102002'})

        dd = self._get_drilldown(subtree)
        self.assertEqual(dd['count'], 1)

    def test_c_d_e_balamoorthi_team_aggregation_and_vigneesh_two_jobs_and_pipeline_parity(self):
        """
        C, D, E. Full Balamoorthi team scenario:
        - Surendhar: 1 actual job (+ historical orphan) -> 1
        - Sruthi: 1 actual job (+ historical orphans) -> 1
        - Vigneesh: 2 actual jobs (1 shared across two recruiters) -> 2
        - Deeksha: 0 jobs -> 0
        - Balamoorthi Team Lead aggregate: 4 unique jobs (no duplicate counting)
        - hierarchy_stats, hierarchy_drilldown, and job_postings all agree (count = 4).
        """
        # Historical orphan candidates under Surendhar, Sruthi, and Balamoorthi matching Vigneesh's jobs
        self._create_app(
            created_at=utc_dt(2026, 7, 14, 12, 53, 38),
            candidate_name='Orphan Sruthi 1',
            candidate_email='os1@example.com',
            position='Electrical Engineer',
            client_name='WIPRO',
            technology='Electrical',
            experience=4.0,
            recruiter='Vellai Chamy S',
            assigned_employee=self.vellaichamy,
            status='Submitted',
            remarks='Job Code: PPW - 6631',
        )
        self._create_app(
            created_at=utc_dt(2026, 7, 17, 13, 11, 2),
            candidate_name='Orphan Balamoorthi 1',
            candidate_email='ob1@example.com',
            position='ELECTRICAL ENGINEER',
            client_name='WIPRO',
            technology='Electrical',
            experience=5.0,
            recruiter='balamoorthi.t@people-prime.com',
            assigned_employee=self.rajkumar,
            status='Submitted',
            remarks='Job Code: PPW - 9628',
        )
        self._create_app(
            created_at=utc_dt(2026, 7, 18, 10, 0, 0),
            candidate_name='Orphan Surendhar 1',
            candidate_email='osu1@example.com',
            position='Mechanical Engineer',
            client_name='WIPRO',
            technology='CAD',
            experience=4.0,
            recruiter='surendhar@people-prime.com',
            assigned_employee=self.surendhar_rec,
            status='Submitted',
            remarks='Job Code: PPW - 7705',
        )

        # Surendhar's 1 actual job (assigned to 2 users -> still counts as 1)
        self._create_app(
            created_at=utc_dt(2026, 12, 7, 6, 10, 0),
            candidate_name='',
            position='Cloud Security Engineer',
            client_name='Client S',
            technology='AWS',
            experience=5.0,
            country='India',
            recruiter='surendhar@people-prime.com',
            assigned_employee=self.surendhar_rec,
            status='New',
            remarks='Job Code: PPW - 102001',
        )
        # Sruthi's 1 actual job (2 assignment rows -> counts as 1)
        for emp in [self.vellaichamy, self.rajkumar]:
            self._create_app(
                created_at=utc_dt(2026, 12, 7, 6, 20, 0),
                candidate_name='',
                position='Java Lead',
                client_name='Client R',
                technology='Java',
                experience=6.0,
                country='India',
                recruiter='sruthi.s@people-prime.com',
                assigned_employee=emp,
                status='New',
                remarks='Job Code: PPW - 102002',
            )
        # Vigneesh's 2 actual jobs
        self._create_app(
            created_at=utc_dt(2026, 12, 7, 6, 34, 27),
            candidate_name='',
            position='Electrical Engineer',
            client_name='Wipro',
            technology='Electrical',
            experience=3.0,
            country='India',
            recruiter='Vigneesh.S@people-prime.com',
            assigned_employee=self.bhavi,
            status='New',
            remarks='Job Code: PPW - 101959',
        )
        self._create_app(
            created_at=utc_dt(2026, 12, 7, 6, 40, 0),
            candidate_name='',
            position='Mechanical Engineer',
            client_name='Wipro',
            technology='CAD',
            experience=4.0,
            country='India',
            recruiter='Vigneesh.S@people-prime.com',
            assigned_employee=self.bhavi,
            status='New',
            remarks='Job Code: PPW - 101960',
        )

        metrics = self._get_stats()

        surendhar_tree = ['surendhar@people-prime.com', 'surendhar.rec@people-prime.com']
        sruthi_tree = ['sruthi.s@people-prime.com', 'vellaichamy.s@people-prime.com', 'rajkumar.c@people-prime.com']
        vigneesh_tree = ['Vigneesh.S@people-prime.com', 'bhavi.m@people-prime.com']
        deeksha_tree = ['deeksha@people-prime.com']
        bala_tree = ['balamoorthi.t@people-prime.com'] + surendhar_tree + sruthi_tree + vigneesh_tree + deeksha_tree

        # Verify expected hierarchy_stats counts
        self.assertEqual(self._union_codes(metrics, surendhar_tree), {'PPW - 102001'})
        self.assertEqual(self._union_codes(metrics, sruthi_tree), {'PPW - 102002'})
        self.assertEqual(self._union_codes(metrics, vigneesh_tree), {'PPW - 101959', 'PPW - 101960'})
        self.assertEqual(self._union_codes(metrics, deeksha_tree), set())
        self.assertEqual(
            self._union_codes(metrics, bala_tree),
            {'PPW - 102001', 'PPW - 102002', 'PPW - 101959', 'PPW - 101960'},
        )

        # Verify hierarchy_drilldown parity for every node
        self.assertEqual(self._get_drilldown(surendhar_tree)['count'], 1)
        self.assertEqual(self._get_drilldown(sruthi_tree)['count'], 1)
        self.assertEqual(self._get_drilldown(vigneesh_tree)['count'], 2)
        self.assertEqual(self._get_drilldown(deeksha_tree)['count'], 0)
        self.assertEqual(self._get_drilldown(bala_tree)['count'], 4)

        # Verify job_postings endpoint parity for Balamoorthi (count = 4)
        jp_req = self.factory.get('/api/applications/job-postings/?start_date=2026-12-07&end_date=2026-12-07&page=1&page_size=50')
        force_authenticate(jp_req, user=self.balamoorthi)
        jp_resp = self.job_postings_view(jp_req)
        self.assertEqual(jp_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(jp_resp.data['count'], 4)
