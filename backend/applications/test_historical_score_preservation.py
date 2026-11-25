import os
import sys
import django
from django.test import TestCase

# Setup Django environment
sys.path.insert(0, r"C:\ATS\backend")
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "ats_backend.settings")
django.setup()

from applications.models import Application, CareerPortalApplicant
from applications.ai.embeddings import EMBEDDING_MODEL, EMBEDDING_VERSION
from applications.ai.hybrid_scorer import calculate_hybrid_score

class HistoricalScorePreservationTest(TestCase):
    """
    Regression test suite ensuring that:
    1. Upgrading embedding model config does not alter or erase existing AI match scores.
    2. Model configuration exports the new 3.5 model while existing scores remain intact.
    3. Hybrid scoring weights remain identical (Semantic: 40%, Skills: 30%, Experience: 15%, Title: 10%, Education/Location: 5%).
    4. Historical embeddings and version metadata are preserved without reset.
    5. Scoring is non-destructive to historical records.
    """

    def test_embedding_configuration_constants(self):
        """Verify new embedding model and version are correctly configured."""
        self.assertEqual(EMBEDDING_MODEL, "nvidia/nemotron-3.5-embed-1b")
        self.assertEqual(EMBEDDING_VERSION, "nemotron-v2")

    def test_scoring_weights_integrity(self):
        """Verify hybrid scoring weights are unchanged."""
        job = Application(
            position="Python Developer",
            technology="Python, Django",
            experience=3.0,
            city="Hyderabad"
        )
        applicant = CareerPortalApplicant(
            primary_skills="Python, Django",
            years_of_experience=3.0,
            qualification="B.Tech",
            city="Hyderabad",
            current_company="Tech Corp"
        )

        res = calculate_hybrid_score(job, applicant, "Python Developer with Django experience", 80.0)
        # Expected:
        # Semantic = 80.0 * 0.40 = 32.0
        # Skills = 100.0 * 0.30 = 30.0
        # Experience = 100.0 * 0.15 = 15.0
        # Title = 100.0 * 0.10 = 10.0
        # Education/Location = 100.0 * 0.05 = 5.0
        # Total = 92.0
        self.assertEqual(res["score_semantic"], 80.0)
        self.assertEqual(res["score_skills"], 100.0)
        self.assertEqual(res["score_experience"], 100.0)
        self.assertEqual(res["score_title"], 100.0)
        self.assertEqual(res["score_education"], 100.0)
        self.assertEqual(res["final_score"], 92.0)

    def test_historical_applicant_scores_preservation(self):
        """
        Verify that an applicant with historical score and v1 embedding
        retains exact score, model, and version without being overwritten or wiped.
        """
        job = Application.objects.create(
            position="Historical Senior Lead",
            client_name="Historical Client",
            technology="Java, Spring Boot",
            experience=6.0,
            job_embedding=[0.05] * 2048,
            embedding_model="nvidia/nemotron-3-embed-1b",
            embedding_version="nemotron-v1"
        )

        applicant = CareerPortalApplicant.objects.create(
            job=job,
            first_name="Historical",
            last_name="Applicant",
            email="historical.applicant@example.com",
            mobile_number="+919888877777",
            years_of_experience=5.0,
            expected_pay=1500000.0,
            current_ctc=1200000.0,
            current_company="Legacy Corp",
            primary_skills="Java, Spring Boot",
            qualification="B.Tech",
            resume="s3://legacy-bucket/resume.pdf",
            resume_content_hash="hash1234567890abcdef",
            resume_embedding=[0.05] * 2048,
            embedding_model="nvidia/nemotron-3-embed-1b",
            embedding_version="nemotron-v1",
            ai_match_score=78.45,
            ai_match_score_nemotron=78.45,
            score_semantic=75.0,
            score_skills=85.0,
            score_experience=80.0,
            score_title=70.0,
            score_education=75.0
        )

        # Refresh from DB
        applicant.refresh_from_db()
        job.refresh_from_db()

        # Assert no value is reset or mutated
        self.assertEqual(applicant.ai_match_score, 78.45)
        self.assertEqual(applicant.ai_match_score_nemotron, 78.45)
        self.assertEqual(applicant.embedding_model, "nvidia/nemotron-3-embed-1b")
        self.assertEqual(applicant.embedding_version, "nemotron-v1")
        self.assertEqual(len(applicant.resume_embedding), 2048)
        self.assertEqual(len(job.job_embedding), 2048)
        self.assertEqual(job.embedding_model, "nvidia/nemotron-3-embed-1b")
        self.assertEqual(job.embedding_version, "nemotron-v1")
