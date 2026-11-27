import json
from django.core.management.base import BaseCommand
from django.db.models import Count, Q
from applications.models import CareerPortalApplicant, Application, ApplicantSource


class Command(BaseCommand):
    help = "Read-only audit of applicant source classification across CareerPortalApplicant and Application models."

    def add_arguments(self, parser):
        parser.add_argument(
            '--json',
            action='store_true',
            help='Output audit summary in JSON format',
        )

    def handle(self, *args, **options):
        self.stdout.write(self.style.NOTICE("=== ATS APPLICANT SOURCE AUDIT (READ-ONLY) ==="))

        total_ext = CareerPortalApplicant.objects.count()
        source_counts = dict(
            CareerPortalApplicant.objects.values('source')
            .annotate(cnt=Count('id'))
            .values_list('source', 'cnt')
        )

        # 1. LinkedIn in raw_profile_data but source='Company Career Portal'
        linkedin_referrals = CareerPortalApplicant.objects.filter(
            Q(source='Company Career Portal') | Q(source=''),
            raw_profile_data__referral_source__iexact='LinkedIn'
        ).count()

        # 2. Foundit application id present but source is not Foundit
        foundit_mismatched = CareerPortalApplicant.objects.filter(
            ~Q(source='Foundit'),
            ~Q(foundit_application_id='')
        ).count()

        # 3. Missing or empty source
        empty_source_count = CareerPortalApplicant.objects.filter(
            Q(source='') | Q(source__isnull=True)
        ).count()

        # 4. Unknown / Other sources
        other_sources = CareerPortalApplicant.objects.exclude(
            source__in=[
                ApplicantSource.CAREER_PORTAL,
                ApplicantSource.LINKEDIN,
                ApplicantSource.FOUNDIT,
            ]
        ).values('source').annotate(cnt=Count('id'))

        # 5. Potential duplicates: same job_id and email across sources
        multi_source_candidates = (
            CareerPortalApplicant.objects.values('job_id', 'email')
            .annotate(src_count=Count('source', distinct=True), total_count=Count('id'))
            .filter(src_count__gt=1)
            .count()
        )

        same_source_duplicates = (
            CareerPortalApplicant.objects.values('job_id', 'email', 'source')
            .annotate(total_count=Count('id'))
            .filter(total_count__gt=1)
            .count()
        )

        summary = {
            "total_career_portal_applicants": total_ext,
            "source_distribution": source_counts,
            "linkedin_referrals_under_portal_source": linkedin_referrals,
            "foundit_id_with_non_foundit_source": foundit_mismatched,
            "empty_source_records": empty_source_count,
            "unrecognized_source_records": list(other_sources),
            "legitimate_multi_source_applications": multi_source_candidates,
            "potential_same_source_duplicate_groups": same_source_duplicates,
        }

        if options['json']:
            self.stdout.write(json.dumps(summary, indent=2))
            return

        self.stdout.write(f"Total External Applicants: {total_ext}")
        self.stdout.write("Source Distribution:")
        for src, count in source_counts.items():
            self.stdout.write(f"  - '{src}': {count}")

        self.stdout.write("\nKey Classification Findings:")
        self.stdout.write(f"  - LinkedIn referrals masquerading as Portal: {linkedin_referrals}")
        self.stdout.write(f"  - Foundit external IDs with mismatched source: {foundit_mismatched}")
        self.stdout.write(f"  - Empty or null source records: {empty_source_count}")
        self.stdout.write(f"  - Unrecognized / Other source groups: {len(other_sources)}")
        self.stdout.write(f"  - Multi-source candidate applications: {multi_source_candidates}")
        self.stdout.write(f"  - Potential same-source duplicates: {same_source_duplicates}")
        self.stdout.write(self.style.SUCCESS("\nAudit complete (No database records were modified)."))
