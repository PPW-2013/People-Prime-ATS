import os
import sys
import django
from django.test import TestCase, override_settings
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient
from rest_framework import status

# Setup Django environment
sys.path.insert(0, r"C:\ATS\backend")
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "ats_backend.settings")
django.setup()

from applications.models import Application, CareerPortalApplicant, ApplicantSource
from applications.serializers import CareerPortalApplicantSerializer

User = get_user_model()


@override_settings(CACHES={'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}})
class ApplicantSourceClassificationRegressionTest(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.user = User.objects.create_user(
            email='recruiter.source.test@example.com',
            full_name='Source Test Recruiter',
            password='TestPassword123!',
            role='ADMIN'
        )
        self.client.force_authenticate(user=self.user)

        self.job = Application.objects.create(
            position='Fullstack Lead Engineer',
            client_name='Alpha Global',
            technology='Python, React',
            experience=6.0,
            status='New',
            publish_to_career_page=True,
            publish_to_linkedin=True,
            remarks='Job Code: PPW - 9001'
        )

    def _create_applicant(self, **kwargs):
        defaults = {
            'job': self.job,
            'first_name': 'Test',
            'last_name': 'Candidate',
            'email': 'test.candidate@example.com',
            'mobile_number': '9998887776',
            'qualification': 'B.Tech',
            'years_of_experience': 5.0,
            'expected_pay': 1500000.0,
            'current_ctc': 1000000.0,
            'current_company': 'Tech Solutions',
            'primary_skills': 'Python, Django',
            'state': 'Telangana',
            'city': 'Hyderabad',
            'accepted_terms': True,
            'status': 'New',
        }
        defaults.update(kwargs)
        return CareerPortalApplicant.objects.create(**defaults)

    def test_canonical_source_serializer_field(self):
        """Serializer accurately detects canonical source across all combinations."""
        app_portal = self._create_applicant(source=ApplicantSource.CAREER_PORTAL)
        app_linkedin_direct = self._create_applicant(source=ApplicantSource.LINKEDIN)
        app_linkedin_ref = self._create_applicant(
            source=ApplicantSource.CAREER_PORTAL,
            raw_profile_data={'referral_source': 'LinkedIn'}
        )
        app_foundit = self._create_applicant(
            source=ApplicantSource.FOUNDIT,
            foundit_application_id='FND-APP-999'
        )
        app_other = self._create_applicant(source='Indeed Referral')
        app_empty = self._create_applicant(source='')

        self.assertEqual(CareerPortalApplicantSerializer(app_portal).data['canonical_source'], 'Company Career Portal')
        self.assertEqual(CareerPortalApplicantSerializer(app_linkedin_direct).data['canonical_source'], 'LinkedIn')
        self.assertEqual(CareerPortalApplicantSerializer(app_linkedin_ref).data['canonical_source'], 'LinkedIn')
        self.assertEqual(CareerPortalApplicantSerializer(app_foundit).data['canonical_source'], 'Foundit')
        self.assertEqual(CareerPortalApplicantSerializer(app_other).data['canonical_source'], 'Indeed Referral')
        self.assertEqual(CareerPortalApplicantSerializer(app_empty).data['canonical_source'], 'Unknown')

    def test_source_isolation_api_queries(self):
        """API endpoints isolate Career Portal, LinkedIn, Foundit, and Other applicants without leaking."""
        app_portal = self._create_applicant(first_name='Portal', email='p@ex.com', source=ApplicantSource.CAREER_PORTAL)
        app_linkedin = self._create_applicant(first_name='LinkedIn', email='li@ex.com', source=ApplicantSource.LINKEDIN)
        app_foundit = self._create_applicant(first_name='Foundit', email='f@ex.com', source=ApplicantSource.FOUNDIT, foundit_application_id='FND-1')
        app_other = self._create_applicant(first_name='Other', email='o@ex.com', source='Campus Recruitment')

        # 1. Career Portal query
        res_portal = self.client.get(f'/api/applications/career-portal-applicants/?job_id={self.job.id}&source=career_portal')
        self.assertEqual(res_portal.status_code, status.HTTP_200_OK)
        ids_portal = [r['id'] for r in res_portal.data['results']]
        self.assertIn(app_portal.id, ids_portal)
        self.assertNotIn(app_linkedin.id, ids_portal)
        self.assertNotIn(app_foundit.id, ids_portal)
        self.assertNotIn(app_other.id, ids_portal)

        # 2. LinkedIn query
        res_li = self.client.get(f'/api/applications/career-portal-applicants/?job_id={self.job.id}&source=linkedin')
        self.assertEqual(res_li.status_code, status.HTTP_200_OK)
        ids_li = [r['id'] for r in res_li.data['results']]
        self.assertIn(app_linkedin.id, ids_li)
        self.assertNotIn(app_portal.id, ids_li)
        self.assertNotIn(app_foundit.id, ids_li)
        self.assertNotIn(app_other.id, ids_li)

        # 3. Foundit query
        res_fnd = self.client.get(f'/api/applications/career-portal-applicants/?job_id={self.job.id}&source=foundit')
        self.assertEqual(res_fnd.status_code, status.HTTP_200_OK)
        ids_fnd = [r['id'] for r in res_fnd.data['results']]
        self.assertIn(app_foundit.id, ids_fnd)
        self.assertNotIn(app_portal.id, ids_fnd)
        self.assertNotIn(app_linkedin.id, ids_fnd)
        self.assertNotIn(app_other.id, ids_fnd)

        # 4. Other query
        res_other = self.client.get(f'/api/applications/career-portal-applicants/?job_id={self.job.id}&source=other')
        self.assertEqual(res_other.status_code, status.HTTP_200_OK)
        ids_other = [r['id'] for r in res_other.data['results']]
        self.assertIn(app_other.id, ids_other)
        self.assertNotIn(app_portal.id, ids_other)
        self.assertNotIn(app_linkedin.id, ids_other)
        self.assertNotIn(app_foundit.id, ids_other)

    def test_empty_and_unknown_source_filtering_rules(self):
        """
        Verify specific source filtering rules:
        - Empty source excluded from Career Portal.
        - Empty source included in Unknown.
        - Explicit Unknown included in Unknown.
        - Unknown excluded from Other.
        - Other source included in Other.
        - LinkedIn referral excluded from Other and Unknown.
        """
        app_portal = self._create_applicant(first_name='Portal', email='portal.std@ex.com', source='Company Career Portal')
        app_empty = self._create_applicant(first_name='Empty', email='empty.src@ex.com', source='')
        app_unknown = self._create_applicant(first_name='ExplicitUnknown', email='unknown.src@ex.com', source='Unknown')
        app_other = self._create_applicant(first_name='Campus', email='other.src@ex.com', source='Campus Referral')
        app_linkedin_ref = self._create_applicant(
            first_name='LiRef',
            email='liref@ex.com',
            source='Company Career Portal',
            raw_profile_data={'referral_source': 'LinkedIn'}
        )

        # 1. Career Portal filter: matches only recognized values, excludes empty
        res_portal = self.client.get(f'/api/applications/career-portal-applicants/?job_id={self.job.id}&source=career_portal')
        self.assertEqual(res_portal.status_code, status.HTTP_200_OK)
        portal_ids = [r['id'] for r in res_portal.data['results']]
        self.assertIn(app_portal.id, portal_ids)
        self.assertNotIn(app_empty.id, portal_ids, "Empty source must be excluded from Career Portal.")
        self.assertNotIn(app_unknown.id, portal_ids, "Explicit Unknown must be excluded from Career Portal.")
        self.assertNotIn(app_linkedin_ref.id, portal_ids, "LinkedIn referral must be excluded from Career Portal.")

        # 2. Unknown filter: includes empty and explicit Unknown, excludes Other and LinkedIn referral
        res_unknown = self.client.get(f'/api/applications/career-portal-applicants/?job_id={self.job.id}&source=unknown')
        self.assertEqual(res_unknown.status_code, status.HTTP_200_OK)
        unknown_ids = [r['id'] for r in res_unknown.data['results']]
        self.assertIn(app_empty.id, unknown_ids, "Empty source must be included in Unknown.")
        self.assertIn(app_unknown.id, unknown_ids, "Explicit Unknown must be included in Unknown.")
        self.assertNotIn(app_other.id, unknown_ids, "Other source must be excluded from Unknown.")
        self.assertNotIn(app_portal.id, unknown_ids, "Portal source must be excluded from Unknown.")
        self.assertNotIn(app_linkedin_ref.id, unknown_ids, "LinkedIn referral must be excluded from Unknown.")

        # 3. Other filter: includes recognized non-standard sources, excludes Unknown, empty, and LinkedIn referrals
        res_other = self.client.get(f'/api/applications/career-portal-applicants/?job_id={self.job.id}&source=other')
        self.assertEqual(res_other.status_code, status.HTTP_200_OK)
        other_ids = [r['id'] for r in res_other.data['results']]
        self.assertIn(app_other.id, other_ids, "Other source must be included in Other.")
        self.assertNotIn(app_unknown.id, other_ids, "Unknown must be excluded from Other.")
        self.assertNotIn(app_empty.id, other_ids, "Empty source must be excluded from Other.")
        self.assertNotIn(app_portal.id, other_ids, "Career Portal must be excluded from Other.")
        self.assertNotIn(app_linkedin_ref.id, other_ids, "LinkedIn referral must be excluded from Other.")

    def test_case_insensitive_source_filtering(self):
        """
        Verify case-insensitivity rules:
        - 'career portal' and 'PORTAL' match Career Portal and do NOT appear under Other.
        - 'unknown' and 'UNKNOWN' appear under Unknown.
        - Empty and NULL source records remain excluded from Other.
        - Existing LinkedIn and Foundit filtering continues working.
        """
        app_lower_cp = self._create_applicant(first_name='LowerCP', email='lowercp@ex.com', source='career portal')
        app_upper_portal = self._create_applicant(first_name='UpperPortal', email='upperportal@ex.com', source='PORTAL')
        app_lower_unknown = self._create_applicant(first_name='LowerUnk', email='lowerunk@ex.com', source='unknown')
        app_upper_unknown = self._create_applicant(first_name='UpperUnk', email='upperunk@ex.com', source='UNKNOWN')
        app_empty = self._create_applicant(first_name='Empty', email='emptycase@ex.com', source='')
        app_other = self._create_applicant(first_name='Campus', email='campus@ex.com', source='Campus Placement')
        app_linkedin = self._create_applicant(first_name='LinkedIn', email='licase@ex.com', source='LinkedIn')
        app_foundit = self._create_applicant(first_name='Foundit', email='fndcase@ex.com', source='Foundit', foundit_application_id='FND-CASE-1')

        # 1. 'career portal' and 'PORTAL' match Career Portal
        res_cp = self.client.get(f'/api/applications/career-portal-applicants/?job_id={self.job.id}&source=career_portal')
        cp_ids = [r['id'] for r in res_cp.data['results']]
        self.assertIn(app_lower_cp.id, cp_ids)
        self.assertIn(app_upper_portal.id, cp_ids)

        # 2. 'career portal' and 'PORTAL' do NOT appear under Other
        # Empty and NULL records also remain excluded from Other
        res_other = self.client.get(f'/api/applications/career-portal-applicants/?job_id={self.job.id}&source=other')
        other_ids = [r['id'] for r in res_other.data['results']]
        self.assertIn(app_other.id, other_ids)
        self.assertNotIn(app_lower_cp.id, other_ids)
        self.assertNotIn(app_upper_portal.id, other_ids)
        self.assertNotIn(app_lower_unknown.id, other_ids)
        self.assertNotIn(app_upper_unknown.id, other_ids)
        self.assertNotIn(app_empty.id, other_ids)
        self.assertNotIn(app_linkedin.id, other_ids)
        self.assertNotIn(app_foundit.id, other_ids)

        # 3. 'unknown' and 'UNKNOWN' appear under Unknown
        res_unk = self.client.get(f'/api/applications/career-portal-applicants/?job_id={self.job.id}&source=unknown')
        unk_ids = [r['id'] for r in res_unk.data['results']]
        self.assertIn(app_lower_unknown.id, unk_ids)
        self.assertIn(app_upper_unknown.id, unk_ids)
        self.assertIn(app_empty.id, unk_ids)
        self.assertNotIn(app_other.id, unk_ids)
        self.assertNotIn(app_lower_cp.id, unk_ids)
        self.assertNotIn(app_upper_portal.id, unk_ids)

        # 4. LinkedIn and Foundit filtering continues working
        res_li = self.client.get(f'/api/applications/career-portal-applicants/?job_id={self.job.id}&source=linkedin')
        li_ids = [r['id'] for r in res_li.data['results']]
        self.assertIn(app_linkedin.id, li_ids)
        self.assertNotIn(app_foundit.id, li_ids)

        res_fnd = self.client.get(f'/api/applications/career-portal-applicants/?job_id={self.job.id}&source=foundit')
        fnd_ids = [r['id'] for r in res_fnd.data['results']]
        self.assertIn(app_foundit.id, fnd_ids)
        self.assertNotIn(app_linkedin.id, fnd_ids)

    def test_aggregated_applicant_counts_endpoint(self):
        """The /counts/ endpoint provides accurate aggregate counts for each source."""
        self._create_applicant(first_name='P1', email='p1@ex.com', source=ApplicantSource.CAREER_PORTAL)
        self._create_applicant(first_name='P2', email='p2@ex.com', source=ApplicantSource.CAREER_PORTAL)
        self._create_applicant(first_name='LI1', email='li1@ex.com', source=ApplicantSource.LINKEDIN)
        self._create_applicant(first_name='F1', email='f1@ex.com', source=ApplicantSource.FOUNDIT, foundit_application_id='FND-101')
        self._create_applicant(first_name='O1', email='o1@ex.com', source='Job Fair')

        res = self.client.get(f'/api/applications/career-portal-applicants/counts/?job_id={self.job.id}')
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        data = res.data
        self.assertEqual(data['career_portal_count'], 2)
        self.assertEqual(data['linkedin_count'], 1)
        self.assertEqual(data['foundit_count'], 1)
        self.assertEqual(data['other_count'], 1)
        self.assertEqual(data['total_external_count'], 5)

    def test_multi_source_same_candidate_legitimate_preservation(self):
        """The same candidate applying to different sources creates two distinct valid applications."""
        email = 'multisource.candidate@example.com'
        app_portal = self._create_applicant(
            first_name='Multi',
            last_name='Candidate',
            email=email,
            source=ApplicantSource.CAREER_PORTAL
        )
        app_linkedin = self._create_applicant(
            first_name='Multi',
            last_name='Candidate',
            email=email,
            source=ApplicantSource.LINKEDIN
        )

        self.assertNotEqual(app_portal.id, app_linkedin.id)
        self.assertEqual(CareerPortalApplicant.objects.filter(email=email).count(), 2)

        # Confirm each appears only in its own source query
        portal_ids = [r['id'] for r in self.client.get(f'/api/applications/career-portal-applicants/?job_id={self.job.id}&source=career_portal').data['results']]
        li_ids = [r['id'] for r in self.client.get(f'/api/applications/career-portal-applicants/?job_id={self.job.id}&source=linkedin').data['results']]

        self.assertIn(app_portal.id, portal_ids)
        self.assertNotIn(app_linkedin.id, portal_ids)

        self.assertIn(app_linkedin.id, li_ids)
        self.assertNotIn(app_portal.id, li_ids)

    def test_import_applicant_preserves_source(self):
        """Importing an applicant into ATS copies their original source to Application."""
        app_li = self._create_applicant(
            first_name='Imported',
            last_name='LinkedInUser',
            email='import.li@example.com',
            source=ApplicantSource.LINKEDIN
        )

        res = self.client.post(f'/api/applications/career-portal-applicants/{app_li.id}/import/')
        self.assertEqual(res.status_code, status.HTTP_200_OK)

        ats_app_id = res.data['application_id']
        ats_app = Application.objects.get(id=ats_app_id)
        self.assertEqual(ats_app.source, 'LinkedIn')
        self.assertEqual(ats_app.candidate_name, 'Imported LinkedInUser')

    def test_unknown_source_accepted_and_serialized(self):
        """ApplicantSource.UNKNOWN is an accepted choice and serializes as Unknown."""
        app_unknown = self._create_applicant(
            first_name='Unknown',
            last_name='SourceCandidate',
            email='unknown.src@example.com',
            source=ApplicantSource.UNKNOWN
        )
        self.assertEqual(app_unknown.source, 'Unknown')
        serializer_data = CareerPortalApplicantSerializer(app_unknown).data
        self.assertEqual(serializer_data['source'], 'Unknown')
        self.assertEqual(serializer_data['canonical_source'], 'Unknown')

    def test_imported_applicant_remains_in_external_category_without_double_counting(self):
        """Importing an applicant creates an internal ATS record without altering external category count."""
        app_portal = self._create_applicant(
            first_name='PortalUser',
            last_name='ToImport',
            email='portal.import@example.com',
            source=ApplicantSource.CAREER_PORTAL
        )

        # Before import
        counts_before = self.client.get(f'/api/applications/career-portal-applicants/counts/?job_id={self.job.id}').data
        self.assertEqual(counts_before['career_portal_count'], 1)

        # Import into ATS
        res = self.client.post(f'/api/applications/career-portal-applicants/{app_portal.id}/import/')
        self.assertEqual(res.status_code, status.HTTP_200_OK)

        app_portal.refresh_from_db()
        self.assertTrue(app_portal.is_imported)

        # After import: external counts must remain 1 for portal (not duplicated or erased)
        counts_after = self.client.get(f'/api/applications/career-portal-applicants/counts/?job_id={self.job.id}').data
        self.assertEqual(counts_after['career_portal_count'], 1)
        self.assertEqual(counts_after['total_external_count'], 1)

        # Internal ATS Application candidate count is now 1
        ats_candidates = Application.objects.exclude(candidate_name='').filter(
            position=self.job.position,
            client_name=self.job.client_name
        ).count()
        self.assertEqual(ats_candidates, 1)

    def test_internal_ats_counts_independent_of_external_applicant_counts(self):
        """Internal ATS candidate Application records do not pollute CareerPortalApplicant counts."""
        # Create an internal ATS Application candidate directly (recruiter sourced)
        Application.objects.create(
            candidate_name='Direct Recruiter Candidate',
            candidate_email='recruiter.cand@example.com',
            candidate_phone='9990001112',
            client_name=self.job.client_name,
            position=self.job.position,
            technology=self.job.technology,
            experience=4.0,
            status='New',
            source='Recruiter Sourced',
            remarks='Job Code: PPW - 9001'
        )

        # Create one external portal applicant
        self._create_applicant(
            first_name='Web',
            last_name='Applicant',
            email='web.app@example.com',
            source=ApplicantSource.CAREER_PORTAL
        )

        counts = self.client.get(f'/api/applications/career-portal-applicants/counts/?job_id={self.job.id}').data
        self.assertEqual(counts['career_portal_count'], 1)
        self.assertEqual(counts['total_external_count'], 1)

        # Internal candidate endpoint returns only the internal record
        job_cand_res = self.client.get(f'/api/applications/job-candidates/?job_id={self.job.id}').data
        cand_names = [c['candidate_name'] for c in job_cand_res.get('candidates', [])]
        self.assertIn('Direct Recruiter Candidate', cand_names)
        self.assertNotIn('Web Applicant', cand_names)
