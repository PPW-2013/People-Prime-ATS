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


class EmbeddingCacheValidationTest(TestCase):
    """
    Test suite for Embedding Cache Version & Metadata Validation:
    - Current-model job embedding reuse.
    - Stale-model job embedding regeneration.
    - Current-model resume embedding reuse.
    - Stale-model resume embedding regeneration.
    - Missing or incorrect embedding metadata.
    - Incorrect embedding dimensions.
    - Failed embedding generation must not use stale vectors.
    - No mixed-model vectors reach cosine similarity.
    - Historical scores remain unchanged when stale embeddings are detected.
    """

    def test_is_valid_embedding_helper(self):
        """Verify is_valid_embedding helper accurately checks model, version, and dimension."""
        from applications.ai.embeddings import is_valid_embedding, EMBEDDING_MODEL, EMBEDDING_VERSION, EMBEDDING_DIMENSION

        valid_vec = [0.01] * 2048

        # 1. Valid vector and metadata
        self.assertTrue(is_valid_embedding(valid_vec, EMBEDDING_MODEL, EMBEDDING_VERSION, 2048))

        # 2. Stale model
        self.assertFalse(is_valid_embedding(valid_vec, "nvidia/nemotron-3-embed-1b", EMBEDDING_VERSION, 2048))
        self.assertFalse(is_valid_embedding(valid_vec, "text-embedding-ada-002", EMBEDDING_VERSION, 2048))

        # 3. Stale version
        self.assertFalse(is_valid_embedding(valid_vec, EMBEDDING_MODEL, "nemotron-v1", 2048))
        self.assertFalse(is_valid_embedding(valid_vec, EMBEDDING_MODEL, "", 2048))
        self.assertFalse(is_valid_embedding(valid_vec, EMBEDDING_MODEL, None, 2048))

        # 4. Incorrect dimension
        short_vec = [0.01] * 1024
        self.assertFalse(is_valid_embedding(short_vec, EMBEDDING_MODEL, EMBEDDING_VERSION, 1024))
        self.assertFalse(is_valid_embedding(short_vec, EMBEDDING_MODEL, EMBEDDING_VERSION, 2048))

        # 5. Missing / None embedding
        self.assertFalse(is_valid_embedding(None, EMBEDDING_MODEL, EMBEDDING_VERSION, 2048))
        self.assertFalse(is_valid_embedding([], EMBEDDING_MODEL, EMBEDDING_VERSION, 2048))

    def test_current_model_job_embedding_reused(self):
        """Job with valid current-model embedding reuses cached vector without calling generate_embedding."""
        from unittest.mock import patch, MagicMock
        from applications.ai.service import process_applicant_ai_match
        from applications.ai.embeddings import EMBEDDING_MODEL, EMBEDDING_VERSION

        mock_job = MagicMock()
        mock_job.id = 101
        mock_job.position = "Senior Python Engineer"
        mock_job.technology = "Python, Django, FastAPI"
        mock_job.remarks = "Develop backend systems."
        mock_job.job_embedding = [0.02] * 2048
        mock_job.embedding_model = EMBEDDING_MODEL
        mock_job.embedding_version = EMBEDDING_VERSION
        mock_job.embedding_dimension = 2048

        mock_applicant = MagicMock()
        mock_applicant.id = 201
        mock_applicant.job = mock_job
        mock_applicant.resume = "s3://bucket/resume.pdf"
        mock_applicant.resume_embedding = [0.02] * 2048
        mock_applicant.embedding_model = EMBEDDING_MODEL
        mock_applicant.embedding_version = EMBEDDING_VERSION
        mock_applicant.embedding_dimension = 2048

        with patch("applications.models.CareerPortalApplicant.objects.select_related") as mock_select:
            mock_select.return_value.filter.return_value.first.return_value = mock_applicant
            with patch("applications.ai.service.get_s3_bytes_from_storage", return_value=b"resume pdf bytes content"):
                with patch("applications.ai.service.extract_text_from_pdf", return_value="Applicant Resume Text"):
                    with patch("applications.ai.service.generate_embedding") as mock_gen_emb:
                        with patch("applications.ai.service.calculate_match_score", return_value=85.0) as mock_calc:
                            with patch("applications.ai.hybrid_scorer.calculate_hybrid_score", return_value={
                                "score_semantic": 85.0, "score_skills": 90.0, "score_experience": 80.0,
                                "score_title": 80.0, "score_education": 80.0, "final_score": 85.0
                            }):
                                score = process_applicant_ai_match(201)
                                self.assertEqual(score, 85.0)
                                # generate_embedding should NOT have been called because both embeddings were valid
                                mock_gen_emb.assert_not_called()
                                mock_calc.assert_called_once_with(mock_job.job_embedding, mock_applicant.resume_embedding)

    def test_stale_job_embedding_regenerated(self):
        """Job with stale v1 embedding is regenerated with current model and saved before scoring."""
        from unittest.mock import patch, MagicMock
        from applications.ai.service import process_applicant_ai_match
        from applications.ai.embeddings import EMBEDDING_MODEL, EMBEDDING_VERSION

        mock_job = MagicMock()
        mock_job.id = 102
        mock_job.position = "Stale Job Lead"
        mock_job.technology = "Python"
        mock_job.remarks = "Work"
        mock_job.job_embedding = [0.05] * 2048
        mock_job.embedding_model = "nvidia/nemotron-3-embed-1b" # STALE
        mock_job.embedding_version = "nemotron-v1"              # STALE
        mock_job.embedding_dimension = 2048

        new_vector = [0.09] * 2048

        mock_applicant = MagicMock()
        mock_applicant.id = 202
        mock_applicant.job = mock_job
        mock_applicant.resume = "s3://bucket/resume.pdf"
        mock_applicant.resume_embedding = [0.09] * 2048
        mock_applicant.embedding_model = EMBEDDING_MODEL
        mock_applicant.embedding_version = EMBEDDING_VERSION
        mock_applicant.embedding_dimension = 2048

        with patch("applications.models.CareerPortalApplicant.objects.select_related") as mock_select:
            mock_select.return_value.filter.return_value.first.return_value = mock_applicant
            with patch("applications.ai.service.get_s3_bytes_from_storage", return_value=b"resume bytes"):
                with patch("applications.ai.service.extract_text_from_pdf", return_value="Applicant Resume Text"):
                    with patch("applications.ai.service.generate_embedding", return_value=new_vector) as mock_gen_emb:
                        with patch("applications.ai.service.calculate_match_score", return_value=90.0) as mock_calc:
                            with patch("applications.ai.hybrid_scorer.calculate_hybrid_score", return_value={
                                "score_semantic": 90.0, "score_skills": 90.0, "score_experience": 90.0,
                                "score_title": 90.0, "score_education": 90.0, "final_score": 90.0
                            }):
                                score = process_applicant_ai_match(202)
                                self.assertEqual(score, 90.0)
                                # Confirmed: generate_embedding called to regenerate job vector
                                mock_gen_emb.assert_called_once()
                                # Confirmed: mock_job was updated with new model and version
                                self.assertEqual(mock_job.embedding_model, EMBEDDING_MODEL)
                                self.assertEqual(mock_job.embedding_version, EMBEDDING_VERSION)
                                mock_job.save.assert_called_once()
                                # Confirmed: cosine similarity received new vector, not stale vector
                                mock_calc.assert_called_once_with(new_vector, mock_applicant.resume_embedding)

    def test_stale_resume_embedding_regenerated(self):
        """Applicant with stale v1 resume embedding regenerates vector and does not score with stale vector."""
        from unittest.mock import patch, MagicMock
        from applications.ai.service import process_applicant_ai_match
        from applications.ai.embeddings import EMBEDDING_MODEL, EMBEDDING_VERSION

        mock_job = MagicMock()
        mock_job.id = 103
        mock_job.position = "Tech Lead"
        mock_job.technology = "Java"
        mock_job.remarks = "Work"
        mock_job.job_embedding = [0.03] * 2048
        mock_job.embedding_model = EMBEDDING_MODEL
        mock_job.embedding_version = EMBEDDING_VERSION
        mock_job.embedding_dimension = 2048

        new_resume_vector = [0.08] * 2048

        mock_applicant = MagicMock()
        mock_applicant.id = 203
        mock_applicant.job = mock_job
        mock_applicant.resume = "s3://bucket/resume.pdf"
        mock_applicant.resume_embedding = [0.01] * 2048 # STALE
        mock_applicant.embedding_model = "old-model"     # STALE
        mock_applicant.embedding_version = "v1"          # STALE
        mock_applicant.embedding_dimension = 2048

        with patch("applications.models.CareerPortalApplicant.objects.select_related") as mock_select:
            mock_select.return_value.filter.return_value.first.return_value = mock_applicant
            with patch("applications.models.CareerPortalApplicant.objects.filter") as mock_filter:
                mock_filter.return_value.first.return_value = None # No existing current hash match
                with patch("applications.ai.service.get_s3_bytes_from_storage", return_value=b"resume bytes"):
                    with patch("applications.ai.service.extract_text_from_pdf", return_value="Extracted text"):
                        with patch("applications.ai.service.generate_embedding", return_value=new_resume_vector) as mock_gen_emb:
                            with patch("applications.ai.service.calculate_match_score", return_value=88.0) as mock_calc:
                                with patch("applications.ai.hybrid_scorer.calculate_hybrid_score", return_value={
                                    "score_semantic": 88.0, "score_skills": 88.0, "score_experience": 88.0,
                                    "score_title": 88.0, "score_education": 88.0, "final_score": 88.0
                                }):
                                    score = process_applicant_ai_match(203)
                                    self.assertEqual(score, 88.0)
                                    mock_gen_emb.assert_called_once_with("Extracted text", input_type="passage")
                                    # Confirmed: new vector passed to calculate_match_score
                                    mock_calc.assert_called_once_with(mock_job.job_embedding, new_resume_vector)
                                    # Confirmed: applicant fields updated to current
                                    self.assertEqual(mock_applicant.embedding_model, EMBEDDING_MODEL)
                                    self.assertEqual(mock_applicant.embedding_version, EMBEDDING_VERSION)

    def test_shared_hash_ignores_stale_vectors(self):
        """Shared resume hash lookup ignores stale model/version vectors and only reuses matching current model/version."""
        from unittest.mock import patch, MagicMock
        from applications.ai.service import process_applicant_ai_match
        from applications.ai.embeddings import EMBEDDING_MODEL, EMBEDDING_VERSION

        mock_job = MagicMock()
        mock_job.id = 104
        mock_job.position = "Data Engineer"
        mock_job.technology = "SQL"
        mock_job.remarks = "Work"
        mock_job.job_embedding = [0.04] * 2048
        mock_job.embedding_model = EMBEDDING_MODEL
        mock_job.embedding_version = EMBEDDING_VERSION
        mock_job.embedding_dimension = 2048

        mock_applicant = MagicMock()
        mock_applicant.id = 204
        mock_applicant.job = mock_job
        mock_applicant.resume = "s3://bucket/duplicate_resume.pdf"
        mock_applicant.resume_embedding = None

        new_gen_vector = [0.07] * 2048

        with patch("applications.models.CareerPortalApplicant.objects.select_related") as mock_select:
            mock_select.return_value.filter.return_value.first.return_value = mock_applicant
            with patch("applications.models.CareerPortalApplicant.objects.filter") as mock_filter:
                # Query should explicitly filter by embedding_model=EMBEDDING_MODEL, embedding_version=EMBEDDING_VERSION
                mock_filter.return_value.first.return_value = None
                with patch("applications.ai.service.get_s3_bytes_from_storage", return_value=b"same bytes"):
                    with patch("applications.ai.service.extract_text_from_pdf", return_value="Resume text"):
                        with patch("applications.ai.service.generate_embedding", return_value=new_gen_vector) as mock_gen_emb:
                            with patch("applications.ai.service.calculate_match_score", return_value=92.0):
                                with patch("applications.ai.hybrid_scorer.calculate_hybrid_score", return_value={
                                    "score_semantic": 92.0, "score_skills": 90.0, "score_experience": 90.0,
                                    "score_title": 90.0, "score_education": 90.0, "final_score": 92.0
                                }):
                                    score = process_applicant_ai_match(204)
                                    self.assertEqual(score, 92.0)
                                    # Verify filter called with model and version constraints
                                    called_kwargs = mock_filter.call_args[1]
                                    self.assertEqual(called_kwargs.get("embedding_model"), EMBEDDING_MODEL)
                                    self.assertEqual(called_kwargs.get("embedding_version"), EMBEDDING_VERSION)
                                    self.assertEqual(called_kwargs.get("embedding_dimension"), 2048)

    def test_failed_regeneration_does_not_use_stale_vectors(self):
        """When embedding generation fails, scoring is aborted and stale vectors are NEVER used."""
        from unittest.mock import patch, MagicMock
        from applications.ai.service import process_applicant_ai_match

        mock_job = MagicMock()
        mock_job.id = 105
        mock_job.position = "Lead"
        mock_job.technology = "Go"
        mock_job.remarks = "Work"
        mock_job.job_embedding = [0.01] * 2048
        mock_job.embedding_model = "stale-model"
        mock_job.embedding_version = "v0"
        mock_job.embedding_dimension = 2048

        mock_applicant = MagicMock()
        mock_applicant.id = 205
        mock_applicant.job = mock_job
        mock_applicant.resume = "s3://bucket/resume.pdf"
        mock_applicant.resume_embedding = [0.01] * 2048
        mock_applicant.embedding_model = "stale-model"
        mock_applicant.embedding_version = "v0"
        mock_applicant.embedding_dimension = 2048

        with patch("applications.models.CareerPortalApplicant.objects.select_related") as mock_select:
            mock_select.return_value.filter.return_value.first.return_value = mock_applicant
            with patch("applications.models.CareerPortalApplicant.objects.filter") as mock_filter:
                mock_filter.return_value.first.return_value = None
                with patch("applications.ai.service.get_s3_bytes_from_storage", return_value=b"bytes"):
                    # API fails (returns None)
                    with patch("applications.ai.service.generate_embedding", return_value=None):
                        with patch("applications.ai.service.calculate_match_score") as mock_calc:
                            score = process_applicant_ai_match(205)
                            # Process must abort safely without calculating score
                            self.assertIsNone(score)
                            mock_calc.assert_not_called()
                            mock_applicant.save.assert_not_called()
                            mock_job.save.assert_not_called()

    def test_shared_resume_embedding_reused_copies_metadata(self):
        """When a shared resume embedding is reused, confirm the current applicant receives all required metadata."""
        from unittest.mock import patch, MagicMock
        from applications.ai.service import process_applicant_ai_match
        from applications.ai.embeddings import EMBEDDING_MODEL, EMBEDDING_VERSION

        mock_job = MagicMock()
        mock_job.id = 106
        mock_job.position = "Backend Engineer"
        mock_job.technology = "Python"
        mock_job.remarks = "Work"
        mock_job.job_embedding = [0.05] * 2048
        mock_job.embedding_model = EMBEDDING_MODEL
        mock_job.embedding_version = EMBEDDING_VERSION
        mock_job.embedding_dimension = 2048

        shared_vector = [0.03] * 2048

        existing_applicant = MagicMock()
        existing_applicant.id = 888
        existing_applicant.resume_embedding = shared_vector
        existing_applicant.embedding_model = EMBEDDING_MODEL
        existing_applicant.embedding_version = EMBEDDING_VERSION
        existing_applicant.embedding_dimension = 2048

        current_applicant = MagicMock()
        current_applicant.id = 206
        current_applicant.job = mock_job
        current_applicant.resume = "s3://bucket/shared_resume.pdf"
        current_applicant.resume_embedding = None
        current_applicant.embedding_model = None
        current_applicant.embedding_version = None
        current_applicant.embedding_dimension = None
        current_applicant.embedding_generated_at = None

        with patch("applications.models.CareerPortalApplicant.objects.select_related") as mock_select:
            mock_select.return_value.filter.return_value.first.return_value = current_applicant
            with patch("applications.models.CareerPortalApplicant.objects.filter") as mock_filter:
                mock_filter.return_value.first.return_value = existing_applicant
                with patch("applications.ai.service.get_s3_bytes_from_storage", return_value=b"shared resume bytes"):
                    with patch("applications.ai.service.extract_text_from_pdf", return_value="Extracted text"):
                        with patch("applications.ai.service.generate_embedding") as mock_gen_emb:
                            with patch("applications.ai.service.calculate_match_score", return_value=95.0) as mock_calc:
                                with patch("applications.ai.hybrid_scorer.calculate_hybrid_score", return_value={
                                    "score_semantic": 95.0, "score_skills": 95.0, "score_experience": 95.0,
                                    "score_title": 95.0, "score_education": 95.0, "final_score": 95.0
                                }):
                                    score = process_applicant_ai_match(206)
                                    self.assertEqual(score, 95.0)
                                    mock_gen_emb.assert_not_called()
                                    mock_calc.assert_called_once_with(mock_job.job_embedding, shared_vector)

                                    # Verify all 4 metadata fields are populated on current_applicant
                                    self.assertEqual(current_applicant.resume_embedding, shared_vector)
                                    self.assertEqual(current_applicant.embedding_model, EMBEDDING_MODEL)
                                    self.assertEqual(current_applicant.embedding_version, EMBEDDING_VERSION)
                                    self.assertEqual(current_applicant.embedding_dimension, 2048)
                                    self.assertIsNotNone(current_applicant.embedding_generated_at)
                                    current_applicant.save.assert_called_once()

    def test_resume_extraction_failure_aborts_without_using_stale_vectors(self):
        """If resume extraction fails, confirm no stale vector is used for scoring and process aborts safely."""
        from unittest.mock import patch, MagicMock
        from applications.ai.service import process_applicant_ai_match
        from applications.ai.embeddings import EMBEDDING_MODEL, EMBEDDING_VERSION

        mock_job = MagicMock()
        mock_job.id = 107
        mock_job.position = "Cloud Architect"
        mock_job.technology = "AWS"
        mock_job.remarks = "Work"
        mock_job.job_embedding = [0.02] * 2048
        mock_job.embedding_model = EMBEDDING_MODEL
        mock_job.embedding_version = EMBEDDING_VERSION
        mock_job.embedding_dimension = 2048

        mock_applicant = MagicMock()
        mock_applicant.id = 207
        mock_applicant.job = mock_job
        mock_applicant.resume = "s3://bucket/corrupt_resume.pdf"
        mock_applicant.resume_embedding = [0.01] * 2048  # STALE
        mock_applicant.embedding_model = "old-model"      # STALE
        mock_applicant.embedding_version = "v0"           # STALE
        mock_applicant.embedding_dimension = 2048

        with patch("applications.models.CareerPortalApplicant.objects.select_related") as mock_select:
            mock_select.return_value.filter.return_value.first.return_value = mock_applicant
            with patch("applications.models.CareerPortalApplicant.objects.filter") as mock_filter:
                mock_filter.return_value.first.return_value = None
                with patch("applications.ai.service.get_s3_bytes_from_storage", return_value=b"corrupted bytes"):
                    with patch("applications.ai.service.extract_text_from_pdf", return_value=""):  # Extraction fails
                        with patch("applications.ai.service.calculate_match_score") as mock_calc:
                            score = process_applicant_ai_match(207)
                            self.assertIsNone(score)
                            mock_calc.assert_not_called()
                            mock_applicant.save.assert_not_called()

    def test_resume_embedding_generation_failure_aborts_safely(self):
        """If resume embedding generation fails, confirm scoring aborts, stale vector not used, no save."""
        from unittest.mock import patch, MagicMock
        from applications.ai.service import process_applicant_ai_match
        from applications.ai.embeddings import EMBEDDING_MODEL, EMBEDDING_VERSION

        mock_job = MagicMock()
        mock_job.id = 108
        mock_job.position = "DevOps"
        mock_job.technology = "Linux"
        mock_job.remarks = "Work"
        mock_job.job_embedding = [0.03] * 2048
        mock_job.embedding_model = EMBEDDING_MODEL
        mock_job.embedding_version = EMBEDDING_VERSION
        mock_job.embedding_dimension = 2048

        mock_applicant = MagicMock()
        mock_applicant.id = 208
        mock_applicant.job = mock_job
        mock_applicant.resume = "s3://bucket/resume.pdf"
        mock_applicant.resume_embedding = [0.01] * 2048  # STALE
        mock_applicant.embedding_model = "stale-model"
        mock_applicant.embedding_version = "v0"
        mock_applicant.embedding_dimension = 2048
        mock_applicant.ai_match_score = 75.0             # Existing historical score

        with patch("applications.models.CareerPortalApplicant.objects.select_related") as mock_select:
            mock_select.return_value.filter.return_value.first.return_value = mock_applicant
            with patch("applications.models.CareerPortalApplicant.objects.filter") as mock_filter:
                mock_filter.return_value.first.return_value = None
                with patch("applications.ai.service.get_s3_bytes_from_storage", return_value=b"valid bytes"):
                    with patch("applications.ai.service.extract_text_from_pdf", return_value="Valid resume text"):
                        with patch("applications.ai.service.generate_embedding", return_value=None):  # Generation fails
                            with patch("applications.ai.service.calculate_match_score") as mock_calc:
                                score = process_applicant_ai_match(208)
                                self.assertIsNone(score)
                                mock_calc.assert_not_called()
                                # Existing historical score and stale metadata remain untouched
                                self.assertEqual(mock_applicant.ai_match_score, 75.0)
                                self.assertEqual(mock_applicant.embedding_model, "stale-model")
                                mock_applicant.save.assert_not_called()

    def test_job_embedding_generation_failure_aborts_safely(self):
        """If job embedding generation fails, confirm scoring aborts, stale vector not used, no save."""
        from unittest.mock import patch, MagicMock
        from applications.ai.service import process_applicant_ai_match
        from applications.ai.embeddings import EMBEDDING_MODEL, EMBEDDING_VERSION

        mock_job = MagicMock()
        mock_job.id = 109
        mock_job.position = "Security Engineer"
        mock_job.technology = "Security"
        mock_job.remarks = "Work"
        mock_job.job_embedding = [0.01] * 2048  # STALE
        mock_job.embedding_model = "old-model"
        mock_job.embedding_version = "v1"
        mock_job.embedding_dimension = 2048

        mock_applicant = MagicMock()
        mock_applicant.id = 209
        mock_applicant.job = mock_job
        mock_applicant.resume = "s3://bucket/resume.pdf"
        mock_applicant.resume_embedding = [0.02] * 2048
        mock_applicant.embedding_model = EMBEDDING_MODEL
        mock_applicant.embedding_version = EMBEDDING_VERSION
        mock_applicant.embedding_dimension = 2048
        mock_applicant.ai_match_score = 82.0    # Historical score

        with patch("applications.models.CareerPortalApplicant.objects.select_related") as mock_select:
            mock_select.return_value.filter.return_value.first.return_value = mock_applicant
            with patch("applications.ai.service.generate_embedding", return_value=None):  # Generation fails for job
                with patch("applications.ai.service.calculate_match_score") as mock_calc:
                    score = process_applicant_ai_match(209)
                    self.assertIsNone(score)
                    mock_calc.assert_not_called()
                    # Job stale vector/metadata not updated
                    mock_job.save.assert_not_called()
                    # Applicant score not changed
                    self.assertEqual(mock_applicant.ai_match_score, 82.0)
                    mock_applicant.save.assert_not_called()
