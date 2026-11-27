from django.core.management.base import BaseCommand
from django.db import transaction
from django.db.models import Q
from applications.models import CareerPortalApplicant, ApplicantSource


class Command(BaseCommand):
    help = "Targeted correction of misclassified CareerPortalApplicant sources. Safe and dry-run by default."

    def add_arguments(self, parser):
        parser.add_argument(
            '--apply',
            action='store_true',
            help='Execute database mutations (defaults to dry-run if omitted)',
        )

    def handle(self, *args, **options):
        apply_changes = options['apply']
        mode_str = "LIVE EXECUTION" if apply_changes else "DRY-RUN (No changes applied)"
        self.stdout.write(self.style.NOTICE(f"=== APPLICANT SOURCE CORRECTION: {mode_str} ==="))

        # 1. Classify LinkedIn referrals directly to ApplicantSource.LINKEDIN
        linkedin_qs = CareerPortalApplicant.objects.filter(
            Q(source='Company Career Portal') | Q(source=''),
            raw_profile_data__referral_source__iexact='LinkedIn'
        )
        linkedin_count = linkedin_qs.count()

        # 2. Classify Foundit external ID records to ApplicantSource.FOUNDIT
        foundit_qs = CareerPortalApplicant.objects.filter(
            ~Q(source='Foundit'),
            ~Q(foundit_application_id='')
        )
        foundit_count = foundit_qs.count()

        self.stdout.write(f"Identified for correction:")
        self.stdout.write(f"  - LinkedIn referral records to update to source='LinkedIn': {linkedin_count}")
        self.stdout.write(f"  - Foundit application records to update to source='Foundit': {foundit_count}")

        if not apply_changes:
            self.stdout.write(self.style.WARNING("\nDry-run complete. Run with --apply to commit these corrections."))
            return

        with transaction.atomic():
            updated_li = linkedin_qs.update(source=ApplicantSource.LINKEDIN)
            updated_fnd = foundit_qs.update(source=ApplicantSource.FOUNDIT)

            self.stdout.write(self.style.SUCCESS(
                f"\nSuccessfully updated {updated_li} LinkedIn and {updated_fnd} Foundit applicant records."
            ))
