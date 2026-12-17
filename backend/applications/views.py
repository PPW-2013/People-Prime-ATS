import csv
import re
from collections import defaultdict
from datetime import datetime, date
from django.http import HttpResponse, StreamingHttpResponse
from rest_framework import viewsets, status, permissions
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.views import APIView
from django.db.models import Count, Q, Exists, OuterRef, Prefetch
from django.utils import timezone
from applications.models import Application, Note, CareerPortalApplicant, JobBoardPosting
from applications.serializers import (
    ApplicationSerializer, ApplicationCreateSerializer, NoteSerializer,
    CareerPortalApplicantSerializer, enforce_restricted_status_permission
)
from users.models import User, Role
from teams.models import Team


def check_and_send_assignment_email(application, request_user, is_new=False, old_assignee_email=None):
    if not application.candidate_name and application.assigned_employee:
        if is_new or old_assignee_email != application.assigned_employee.email:
            remarks = application.remarks or ''

            def extract_field(field_name):
                import re
                match = re.search(field_name + r':\s*(.*)', remarks)
                return match.group(1).strip() if match else 'N/A'

            job_code = extract_field('Job Code')
            if job_code == 'N/A' or not job_code or 'Auto Generated' in job_code:
                job_code = f"PPW - {application.id:04d}"

            start_date_str = extract_field('Start Date')
            end_date_str = extract_field('End Date')
            duration = "N/A"
            if start_date_str != 'N/A' and end_date_str != 'N/A':
                try:
                    import datetime
                    s_dt = datetime.datetime.strptime(start_date_str, '%Y-%m-%d').date()
                    e_dt = datetime.datetime.strptime(end_date_str, '%Y-%m-%d').date()
                    diff = e_dt - s_dt
                    days = diff.days
                    if days <= 0:
                        duration = "End of Day"
                    else:
                        months = days // 30
                        rem_days = days % 30
                        if months > 0:
                            duration = f"{months} month(s) {rem_days} day(s)"
                        else:
                            duration = f"{days} day(s)"
                except Exception:
                    duration = "N/A"

            job_details = {
                'job_code': job_code,
                'job_title': application.position or 'N/A',
                'client_job_id': extract_field('Client Job ID'),
                'location': extract_field('Location'),
                'duration': duration,
                'priority': extract_field('Priority') or 'N/A',
                'primary_skills': application.technology or 'N/A',
                'positions': extract_field('# Of Positions') or '1',
                'description': extract_field('Description')
            }

            # Gather ALL recruiters assigned to this same job (same job code, no candidate yet)
            sibling_apps = Application.objects.filter(
                candidate_name='',
                remarks__icontains=f'Job Code: {job_code}'
            ).exclude(assigned_employee=None).select_related('assigned_employee')

            recipients = []
            seen_emails = set()
            for app in sibling_apps:
                emp = app.assigned_employee
                if emp and emp.email not in seen_emails:
                    seen_emails.add(emp.email)
                    recipients.append({
                        'email': emp.email,
                        'name': emp.full_name or emp.email,
                    })

            # Fallback: at minimum include the current application's assignee
            if not recipients:
                recipients = [{
                    'email': application.assigned_employee.email,
                    'name': application.assigned_employee.full_name or application.assigned_employee.email,
                }]

            def _dispatch_email():
                try:
                    from users.tasks import send_job_assignment_email_task
                    send_job_assignment_email_task.delay(
                        associate_email=recipients[0]['email'],
                        associate_name=recipients[0]['name'],
                        lead_email=request_user.email,
                        lead_name=request_user.full_name or request_user.email,
                        job_details=job_details,
                        associate_emails=recipients
                    )
                except Exception as e:
                    import logging
                    logging.getLogger(__name__).warning(f"Failed to queue assignment email: {e}")

            import threading
            threading.Thread(target=_dispatch_email, daemon=True).start()


class Echo:
    """An object that implements just the write method of the file-like interface."""
    def write(self, value):
        """Write the value by returning it, instead of storing in a buffer."""
        return value


def _extract_remark_field_for_export(remarks, field_name):
    if not remarks:
        return 'N/A'
    if field_name == 'Variable Pay':
        m = re.search(r'^(Variable Pay|Gross Revenue):[ \t]*(.+)', remarks, re.IGNORECASE | re.MULTILINE)
        if m:
            val = m.group(2).strip()
            return val if val else 'N/A'
        return 'N/A'
    if field_name == 'Offer Value':
        m = re.search(r'^(Offer Value|Invoice Amount):[ \t]*(.+)', remarks, re.IGNORECASE | re.MULTILINE)
        if m:
            val = m.group(2).strip()
            return val if val else 'N/A'
        return 'N/A'
    m = re.search(rf'^{re.escape(field_name)}:[ \t]*(.+)', remarks, re.IGNORECASE | re.MULTILINE)
    if m:
        val = m.group(1).strip()
        clean_val = val if val else 'N/A'
        if field_name == 'Job Code' and clean_val != 'N/A':
            if not clean_val.upper().startswith('PPW'):
                return 'N/A'
        return clean_val
    return 'N/A'


def _format_date_ddmmyyyy(val):
    if not val or val in ('N/A', '—', 'None', 'undefined', 'null'):
        return 'N/A'
    if isinstance(val, (datetime, date)):
        return val.strftime('%d-%m-%Y')
    s = str(val).strip()
    if re.match(r'^\d{4}-\d{2}-\d{2}', s):
        parts = s.split('T')[0].split('-')
        if len(parts) == 3:
            return f"{parts[2]}-{parts[1]}-{parts[0]}"
    try:
        dt = datetime.fromisoformat(s)
        return dt.strftime('%d-%m-%Y')
    except Exception:
        pass
    return s


from rest_framework.pagination import PageNumberPagination

class StandardResultsSetPagination(PageNumberPagination):
    """
    Always-on pagination for ApplicationViewSet.
    Prevents full-table loads that caused OOM kills.
    Default page_size=50, max=100.
    all_records=true is only honored when bounded by date filters, status=Placed,
    or global search, and capped at MAX_UNPAGINATED_RECORDS (2000).
    """
    page_size = 50
    page_size_query_param = 'page_size'
    max_page_size = 100
    MAX_UNPAGINATED_RECORDS = 2000

    def paginate_queryset(self, queryset, request, view=None):
        if request.query_params.get('all_records') == 'true':
            has_date_filter = bool(request.query_params.get('start_date') and request.query_params.get('end_date'))
            has_status_placed = request.query_params.get('status') == 'Placed'
            has_search = bool(request.query_params.get('global_search'))

            # Unbounded all_records requests are strictly prohibited to prevent OOM
            if not (has_date_filter or has_status_placed or has_search):
                return super().paginate_queryset(queryset, request, view)

            # Enforce safety ceiling: if bounded query still returns too many rows, enforce pagination
            if queryset.count() > self.MAX_UNPAGINATED_RECORDS:
                return super().paginate_queryset(queryset, request, view)

            return None
        return super().paginate_queryset(queryset, request, view)

    def get_paginated_response(self, data):
        return Response({
            'count': self.page.paginator.count,
            'results': data
        })

from django.core.cache import cache
from django.db.models.signals import post_save, post_delete
from django.dispatch import receiver
import time

# Shared Redis cache is the sole cache for hierarchy stats.
# The in-process fallback cache was removed to eliminate duplicate response retention
# and unbounded memory growth in Gunicorn worker processes.
HIERARCHY_STATS_VERSION_CACHE_KEY = 'HIERARCHY_STATS_CACHE_VERSION'

_REDIS_AVAILABLE = None
_LAST_REDIS_CHECK = 0

def _check_redis_alive():
    global _REDIS_AVAILABLE, _LAST_REDIS_CHECK
    now = time.time()
    if _REDIS_AVAILABLE is False and (now - _LAST_REDIS_CHECK) < 30:
        return False
    _LAST_REDIS_CHECK = now
    try:
        cache.get('_ping')
        _REDIS_AVAILABLE = True
        return True
    except Exception:
        _REDIS_AVAILABLE = False
        return False

def get_hierarchy_stats_version():
    global _REDIS_AVAILABLE, _LAST_REDIS_CHECK
    if _check_redis_alive():
        try:
            ver = cache.get(HIERARCHY_STATS_VERSION_CACHE_KEY)
            if ver is None:
                # Atomic initialization using cache.add (SETNX) to avoid overwriting concurrent increments
                cache.add(HIERARCHY_STATS_VERSION_CACHE_KEY, 1, timeout=None)
                ver = cache.get(HIERARCHY_STATS_VERSION_CACHE_KEY)
            return int(ver) if ver is not None else 1
        except Exception:
            _REDIS_AVAILABLE = False
            _LAST_REDIS_CHECK = time.time()
    return 1

def invalidate_hierarchy_stats_cache(sender=None, **kwargs):
    global _REDIS_AVAILABLE, _LAST_REDIS_CHECK
    if _check_redis_alive():
        try:
            cache.incr(HIERARCHY_STATS_VERSION_CACHE_KEY)
        except ValueError:
            # Key not found in cache; initialize atomically
            try:
                added = cache.add(HIERARCHY_STATS_VERSION_CACHE_KEY, int(time.time()), timeout=None)
                if not added:
                    cache.incr(HIERARCHY_STATS_VERSION_CACHE_KEY)
            except Exception:
                _REDIS_AVAILABLE = False
                _LAST_REDIS_CHECK = time.time()
        except Exception:
            _REDIS_AVAILABLE = False
            _LAST_REDIS_CHECK = time.time()

def get_cached_hierarchy_stats(cache_key):
    global _REDIS_AVAILABLE, _LAST_REDIS_CHECK
    if _check_redis_alive():
        try:
            return cache.get(cache_key)
        except Exception:
            _REDIS_AVAILABLE = False
            _LAST_REDIS_CHECK = time.time()
    return None

def set_cached_hierarchy_stats(cache_key, data, timeout=900):
    global _REDIS_AVAILABLE, _LAST_REDIS_CHECK
    if _check_redis_alive():
        try:
            cache.set(cache_key, data, timeout=timeout)
        except Exception:
            _REDIS_AVAILABLE = False
            _LAST_REDIS_CHECK = time.time()

@receiver(post_save, sender=Application)
@receiver(post_delete, sender=Application)
@receiver(post_save, sender=Note)
@receiver(post_delete, sender=Note)
@receiver(post_save, sender=User)
@receiver(post_delete, sender=User)
def handle_hierarchy_cache_invalidation(sender, **kwargs):
    invalidate_hierarchy_stats_cache()

class ApplicationViewSet(viewsets.ModelViewSet):
    serializer_class = ApplicationSerializer
    permission_classes = [permissions.IsAuthenticated]
    pagination_class = StandardResultsSetPagination

    def destroy(self, request, *args, **kwargs):
        from rest_framework.exceptions import PermissionDenied
        if request.user.role != Role.ADMIN and not request.user.is_superuser:
            raise PermissionDenied("Only Administrators are allowed to delete records.")
        return super().destroy(request, *args, **kwargs)

    def create(self, request, *args, **kwargs):
        if 'status' in request.data:
            enforce_restricted_status_permission(
                request.user,
                request.data.get('status'),
                current_status=None,
            )
        return super().create(request, *args, **kwargs)

    def update(self, request, *args, **kwargs):
        from rest_framework.exceptions import PermissionDenied
        instance = self.get_object()
        if 'status' in request.data:
            enforce_restricted_status_permission(
                request.user,
                request.data.get('status'),
                current_status=instance.status,
            )
        if request.user.role not in [Role.ADMIN, Role.TEAM_LEAD, Role.SUB_LEAD] and not request.user.is_superuser:
            if instance.status != 'New':
                # Check if non-status fields are being modified
                for field in ['candidate_name', 'candidate_email', 'candidate_phone', 'technology', 'position', 'client_name', 'experience', 'remarks']:
                    if field in request.data and request.data[field] != getattr(instance, field, None):
                        raise PermissionDenied("Only Administrators and Team Leads are allowed to edit records.")
        return super().update(request, *args, **kwargs)

    def get_permissions(self):
        if self.request.method not in permissions.SAFE_METHODS and self.action != 'hierarchy_drilldown':
            class IsNotReportingTeam(permissions.BasePermission):
                def has_permission(self, request, view):
                    return request.user.role != Role.REPORTING_TEAM
            self.permission_classes = [permissions.IsAuthenticated, IsNotReportingTeam]
        return super().get_permissions()

    def get_queryset(self):
        user = self.request.user
        global_search = self.request.query_params.get('global_search')
        all_applicants = self.request.query_params.get('all_applicants') == 'true'

        # Base role-based visibility querysets
        if user.is_superuser or user.role in [Role.ADMIN, Role.CEO, Role.SENIOR_MANAGER, Role.REPORTING_TEAM]:
            qs = Application.objects.all()
        elif user.role == Role.JUNIOR_MANAGER:
            reporters = User.objects.filter(Q(reporting_to=user) | Q(reporting_to__reporting_to=user))
            qs = Application.objects.filter(
                Q(assigned_employee__in=reporters) |
                Q(assigned_employee=user) |
                Q(recruiter=user.full_name) |
                Q(recruiter=user.email)
            )
        elif user.role in [Role.TEAM_LEAD, Role.SUB_LEAD]:
            reporters = User.objects.filter(Q(reporting_to=user) | Q(reporting_to__reporting_to=user))
            qs = Application.objects.filter(
                Q(assigned_employee__in=reporters) |
                Q(assigned_employee=user) |
                Q(recruiter=user.full_name) |
                Q(recruiter=user.email)
            )
        elif user.role in [Role.ASSOCIATE_ANALYST, Role.SENIOR_ANALYST]:
            qs = Application.objects.filter(
                Q(assigned_employee=user) |
                Q(recruiter=user.full_name) |
                Q(recruiter=user.email)
            )
        else:
            qs = Application.objects.none()

        # Apply is_job_posting filtering if present
        is_job_posting = self.request.query_params.get('is_job_posting')
        if is_job_posting == 'true':
            qs = qs.filter(candidate_name='')
        elif is_job_posting == 'false':
            qs = qs.exclude(candidate_name='')

        # Apply team filter if present
        team_id = self.request.query_params.get('team_id')
        if team_id and team_id != 'ALL':
            qs = qs.filter(assigned_employee__teams__id=team_id)

        # Apply global search if present
        if global_search:
            search_query = Q(candidate_name__icontains=global_search) | \
                           Q(candidate_email__icontains=global_search) | \
                           Q(candidate_phone__icontains=global_search) | \
                           Q(client_name__icontains=global_search) | \
                           Q(position__icontains=global_search) | \
                           Q(technology__icontains=global_search) | \
                           Q(remarks__icontains=global_search)
            if global_search.isdigit():
                search_query |= Q(id=int(global_search))
            qs = qs.filter(search_query)

        # Apply status filter if present
        status_param = self.request.query_params.get('status')
        if status_param and status_param not in ['ALL', 'HAS_CANDIDATE', 'INTERVIEWS']:
            qs = qs.filter(status=status_param)
        elif status_param == 'INTERVIEWS':
            qs = qs.filter(status__in=['Interview Scheduled', 'Interview Completed'])
        elif status_param == 'HAS_CANDIDATE':
            qs = qs.exclude(candidate_name='')

        # Apply date range filtering if not in global search
        if not global_search:
            start_date = self.request.query_params.get('start_date')
            end_date = self.request.query_params.get('end_date')
            all_applicants = self.request.query_params.get('all_applicants')

            if start_date and end_date:
                if len(start_date) == 10 and start_date[2] == '-' and start_date[5] == '-':
                    d, m, y = start_date.split('-')
                    if len(y) == 4:
                        start_date = f'{y}-{m}-{d}'
                if len(end_date) == 10 and end_date[2] == '-' and end_date[5] == '-':
                    d, m, y = end_date.split('-')
                    if len(y) == 4:
                        end_date = f'{y}-{m}-{d}'

                # Dashboard / all applicants:
                # Count applications ONLY by their creation date.
                # A status change on an older application must NOT
                # move that application into today's dashboard count.
                if all_applicants == 'true':
                    qs = qs.filter(
                        created_at__date__gte=start_date,
                        created_at__date__lte=end_date
                    )

                # Normal Applicants page:
                # Preserve existing behavior where a status transition
                # during the selected date range can make an application
                # appear.
                else:
                    status_transition_subquery = Note.objects.filter(
                        application=OuterRef('pk'),
                        content__startswith="Status updated to ",
                        created_at__date__gte=start_date,
                        created_at__date__lte=end_date
                    )

                    qs = qs.filter(
                        Q(
                            created_at__date__gte=start_date,
                            created_at__date__lte=end_date
                        ) |
                        Exists(status_transition_subquery)
                    )

        if self.action == 'list':
            # Prefetch ONLY status-transition notes (not all 81k notes).
            # These are stored in the to_attr 'status_notes' so the serializer
            # can build transition_dates without hitting obj.notes.all().
            status_notes_prefetch = Prefetch(
                'notes',
                queryset=Note.objects.filter(
                    content__startswith='Status updated to '
                ).select_related('author').order_by('created_at'),
                to_attr='status_notes'
            )
            return qs.select_related('assigned_employee') \
                     .prefetch_related(status_notes_prefetch, 'job_board_postings') \
                     .defer('ai_job_embedding', 'ai_job_embedding_nemotron',
                            'ai_job_embedding_metadata', 'job_embedding') \
                     .order_by('-created_at')

        return qs.select_related('assigned_employee').prefetch_related('notes', 'notes__author', 'job_board_postings').order_by('-created_at')

    def get_serializer_class(self):
        if self.action == 'create':
            return ApplicationCreateSerializer
        return ApplicationSerializer

    @action(detail=False, methods=['get'], url_path='job-candidates')
    def job_candidates(self, request):
        """
        Return all candidate Application records associated with a specific job.
        Used by ViewCandidates page to avoid loading the entire application table.

        Required query param: job_id (the Application ID of the parent job posting)
        """
        job_id = request.query_params.get('job_id')
        if not job_id:
            return Response(
                {'error': 'job_id query parameter is required'},
                status=status.HTTP_400_BAD_REQUEST
            )

        # Fetch the parent job posting first (validates it exists and is accessible)
        try:
            parent_job = self.get_queryset().filter(candidate_name='', pk=job_id).first()
        except (ValueError, TypeError):
            return Response({'error': 'Invalid job_id'}, status=status.HTTP_400_BAD_REQUEST)

        if not parent_job:
            return Response({'error': 'Job not found'}, status=status.HTTP_404_NOT_FOUND)

        # Extract job code from remarks to find sibling candidate applications
        job_code_match = re.search(r'Job Code:\s*(PPW\s*-\s*\d+)', parent_job.remarks or '', re.IGNORECASE)
        job_code = job_code_match.group(1).strip() if job_code_match else None

        # Find candidates for this job by job code in remarks, or by position+client match
        base_qs = self.get_queryset().exclude(candidate_name='') \
            .select_related('assigned_employee') \
            .prefetch_related(
                Prefetch(
                    'notes',
                    queryset=Note.objects.filter(
                        content__startswith='Status updated to '
                    ).select_related('author').order_by('created_at'),
                    to_attr='status_notes'
                )
            ) \
            .defer('ai_job_embedding', 'ai_job_embedding_nemotron',
                   'ai_job_embedding_metadata', 'job_embedding') \
            .order_by('-created_at')

        if job_code and 'Auto Generated' not in job_code:
            clean_code = re.sub(r'\s+', '', job_code)
            candidates = base_qs.filter(
                Q(remarks__icontains=job_code) | Q(remarks__icontains=clean_code)
            )
        else:
            # Fall back to position + client match
            candidates = base_qs.filter(
                position__iexact=parent_job.position,
                client_name__iexact=parent_job.client_name
            )

        serializer = ApplicationSerializer(candidates, many=True, context={'request': request})
        return Response({
            'job': ApplicationSerializer(parent_job, context={'request': request}).data,
            'candidates': serializer.data,
            'count': len(serializer.data)
        })

    @action(detail=False, methods=['get'], url_path='job-postings')
    def job_postings(self, request):
        """
        Return paginated, grouped Job Postings for the Job Postings Pipeline page.
        Groups sibling job assignment records sharing the same Job Code or (position, client_name)
        and consolidates assigned recruiters into consolidated_analysts.
        """
        global_search = request.query_params.get('global_search')
        start_date = request.query_params.get('start_date')
        end_date = request.query_params.get('end_date')
        if start_date and len(start_date) == 10 and start_date[2] == '-' and start_date[5] == '-':
            d, m, y = start_date.split('-')
            if len(y) == 4:
                start_date = f'{y}-{m}-{d}'
        if end_date and len(end_date) == 10 and end_date[2] == '-' and end_date[5] == '-':
            d, m, y = end_date.split('-')
            if len(y) == 4:
                end_date = f'{y}-{m}-{d}'
        status_param = request.query_params.get('status', 'ALL')
        team_id = request.query_params.get('team_id')
        all_records = request.query_params.get('all_records') == 'true'

        try:
            page = max(1, int(request.query_params.get('page', 1)))
        except (ValueError, TypeError):
            page = 1
        try:
            page_size = min(100, max(1, int(request.query_params.get('page_size', 50))))
        except (ValueError, TypeError):
            page_size = 50

        qs = self.get_queryset().filter(candidate_name='')

        if team_id and team_id != 'ALL':
            qs = qs.filter(assigned_employee__teams__id=team_id)

        if global_search:
            term = global_search.strip()
            search_query = (
                Q(position__icontains=term) |
                Q(client_name__icontains=term) |
                Q(technology__icontains=term) |
                Q(remarks__icontains=term)
            )
            if term.isdigit():
                search_query |= Q(id=int(term))
            qs = qs.filter(search_query)
        elif start_date and end_date:
            qs = qs.filter(created_at__date__gte=start_date, created_at__date__lte=end_date)

        job_records = list(
            qs.select_related('assigned_employee')
              .defer('ai_job_embedding', 'ai_job_embedding_nemotron', 'ai_job_embedding_metadata', 'job_embedding')
              .order_by('-created_at')
        )

        groups = {}
        ordered_groups = []

        for job in job_records:
            m = re.search(r'Job Code:\s*(PPW\s*-\s*\d+)', job.remarks or '')
            code = m.group(1).strip() if m else f"PPW - {job.id:04d}"
            pos_key = f"{(job.position or '').lower().strip()}|{(job.client_name or '').lower().strip()}"
            group_key = code.upper().strip() if code else pos_key

            if group_key not in groups:
                grp = {
                    'primary_job': job,
                    'associated_ids': [job.id],
                    'recruiter_names': [job.assigned_employee.full_name or job.assigned_employee.email] if job.assigned_employee else ([job.recruiter] if job.recruiter else [])
                }
                groups[group_key] = grp
                ordered_groups.append(grp)
            else:
                grp = groups[group_key]
                grp['associated_ids'].append(job.id)
                if job.assigned_employee:
                    r_name = job.assigned_employee.full_name or job.assigned_employee.email
                    if r_name and r_name not in grp['recruiter_names']:
                        grp['recruiter_names'].append(r_name)

        if status_param and status_param != 'ALL':
            filtered = []
            for grp in ordered_groups:
                job = grp['primary_job']
                job_status_match = re.search(r'Job Status:\s*(.*)', job.remarks or '')
                job_status = job_status_match.group(1).strip() if job_status_match else 'Active'
                if status_param.lower() in [job.status.lower(), job_status.lower()]:
                    filtered.append(grp)
            ordered_groups = filtered

        total_count = len(ordered_groups)

        if all_records:
            page_groups = ordered_groups
        else:
            start_idx = (page - 1) * page_size
            end_idx = start_idx + page_size
            page_groups = ordered_groups[start_idx:end_idx]

        # Build candidate counts mapping from active candidates
        cand_tuples = list(self.get_queryset().exclude(candidate_name='').values_list('remarks', 'position', 'client_name'))
        cand_by_code = defaultdict(int)
        cand_by_pos_client = defaultdict(int)

        for rem, pos, client in cand_tuples:
            codes = set(re.findall(r'Job Code:\s*(PPW\s*-\s*\d+)', rem or '', re.IGNORECASE))
            if codes:
                for c in codes:
                    clean = re.sub(r'\s+', '', c).upper()
                    cand_by_code[clean] += 1
            else:
                p = (pos or '').lower().strip()
                c = (client or '').lower().strip()
                if p and c:
                    cand_by_pos_client[f"{p}|{c}"] += 1

        page_results = []
        for grp in page_groups:
            pj = grp['primary_job']
            data = ApplicationSerializer(pj, context={'request': request}).data
            data['associated_ids'] = grp['associated_ids']
            data['consolidated_analysts'] = ', '.join(grp['recruiter_names']) if grp['recruiter_names'] else 'Unassigned'

            m = re.search(r'Job Code:\s*(PPW\s*-\s*\d+)', pj.remarks or '', re.IGNORECASE)
            code = m.group(1).strip() if m else f"PPW - {pj.id:04d}"
            clean_code = re.sub(r'\s+', '', code).upper()

            cand_count = cand_by_code.get(clean_code)
            if cand_count is None:
                pos_key = f"{(pj.position or '').lower().strip()}|{(pj.client_name or '').lower().strip()}"
                cand_count = cand_by_pos_client.get(pos_key, 0)
            data['candidates_count'] = cand_count

            page_results.append(data)

        return Response({
            'count': total_count,
            'page': page,
            'page_size': page_size if not all_records else total_count,
            'results': page_results
        })

    @action(detail=False, methods=['get'], url_path='check-candidate')
    def check_candidate(self, request):
        email = request.query_params.get('email')
        phone = request.query_params.get('phone')
        if not email or not phone:
            return Response({'exists': False}, status=status.HTTP_200_OK)

        matching_apps = list(Application.objects.exclude(candidate_name='').filter(
            candidate_email__iexact=email.strip(),
            candidate_phone=phone.strip()
        ).defer('ai_job_embedding', 'ai_job_embedding_nemotron', 'ai_job_embedding_metadata', 'job_embedding'))

        if not matching_apps:
            return Response({'exists': False}, status=status.HTTP_200_OK)

        candidate = matching_apps[0]
        assigned_jobs = []
        for app in matching_apps:
            if app.position and app.client_name:
                assigned_jobs.append({
                    'position': app.position.lower().strip(),
                    'client_name': app.client_name.lower().strip(),
                })

        name_parts = (candidate.candidate_name or '').split(' ')
        first_name = name_parts[0] if len(name_parts) > 0 else ''
        last_name = ' '.join(name_parts[1:]) if len(name_parts) > 1 else ''

        def extract_field_from_remarks(remarks_str, field_name):
            import re
            match = re.search(field_name + r':\s*(.*)', remarks_str or '')
            return match.group(1).strip() if match else ''

        remarks = candidate.remarks or ''
        return Response({
            'exists': True,
            'id': candidate.id,
            'candidate_name': candidate.candidate_name,
            'first_name': first_name,
            'last_name': last_name,
            'city': candidate.city,
            'state': candidate.state,
            'pan_card': candidate.pan_card,
            'aadhaar': candidate.aadhaar,
            'alternate_mobile_number': candidate.alternate_mobile_number,
            'source': candidate.source,
            'interest_to_work_for_client': candidate.interest_to_work_for_client,
            'experience': str(candidate.experience),
            'technology': candidate.technology,
            'degree': extract_field_from_remarks(remarks, 'Degree'),
            'location': extract_field_from_remarks(remarks, 'Location'),
            'expected_salary': extract_field_from_remarks(remarks, 'Expected Salary'),
            'notice_period': extract_field_from_remarks(remarks, 'Notice Period'),
            'resume_link': extract_field_from_remarks(remarks, 'Resume Link'),
            'assigned_jobs': assigned_jobs
        }, status=status.HTTP_200_OK)

    def perform_create(self, serializer):
        recruiter_val = self.request.data.get('recruiter')
        if not recruiter_val:
            recruiter_val = self.request.user.email
        application = serializer.save(recruiter=recruiter_val)
        check_and_send_assignment_email(application, self.request.user, is_new=True)

    def perform_update(self, serializer):
        instance = self.get_object()
        # Block editing of Job Code, Start Date, or End Date in Job Postings by Team Leads / Sub Leads
        if not instance.candidate_name and not serializer.validated_data.get('candidate_name'):
            if self.request.user.role in [Role.TEAM_LEAD, Role.SUB_LEAD]:
                def extract_field(remarks_str, field_name):
                    import re
                    match = re.search(field_name + r':\s*(.*)', remarks_str or '')
                    return match.group(1).strip() if match else 'N/A'

                old_remarks = instance.remarks or ''
                new_remarks = serializer.validated_data.get('remarks') or ''

                if (extract_field(old_remarks, 'Job Code') != extract_field(new_remarks, 'Job Code') or
                    extract_field(old_remarks, 'Start Date') != extract_field(new_remarks, 'Start Date') or
                    extract_field(old_remarks, 'End Date') != extract_field(new_remarks, 'End Date')):
                    from rest_framework.exceptions import ValidationError
                    raise ValidationError("Team Leads are not allowed to change Job Code, Start Date, or End Date during edits.")

        old_assignee_email = instance.assigned_employee.email if instance.assigned_employee else None

        # Keep original recruiter value if it exists and a new one isn't provided in the request data
        recruiter_provided = 'recruiter' in self.request.data and self.request.data['recruiter']
        if instance.recruiter and not recruiter_provided:
            serializer.validated_data['recruiter'] = instance.recruiter

        user = self.request.user
        modified_by_val = user.full_name or user.email
        serializer.instance._modifying_user = user
        application = serializer.save(modified_by=modified_by_val)
        check_and_send_assignment_email(application, self.request.user, is_new=False, old_assignee_email=old_assignee_email)

    # Append a coordinator review note to the application
    @action(detail=True, methods=['post'], url_path='add-note')
    def add_note(self, request, pk=None):
        application = self.get_object()
        serializer = NoteSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        note = serializer.save(
            application=application,
            author=request.user
        )

        # Auto-update application timestamp on new note
        application.save()

        return Response(NoteSerializer(note).data, status=status.HTTP_201_CREATED)

    # Export filtered candidate listings to CSV (Full 27 columns, unlimited streaming)
    @action(detail=False, methods=['get'], url_path='export-csv')
    def export_csv(self, request):
        queryset = self.get_queryset()

        status_notes_prefetch = Prefetch(
            'notes',
            queryset=Note.objects.filter(
                content__startswith='Status updated to '
            ).order_by('created_at'),
            to_attr='status_notes'
        )
        queryset = queryset.select_related('assigned_employee') \
                           .prefetch_related(status_notes_prefetch) \
                           .defer('ai_job_embedding', 'ai_job_embedding_nemotron',
                                  'ai_job_embedding_metadata', 'job_embedding') \
                           .order_by('-created_at')

        # 1. Pre-fetch all parent job postings into memory once for parent job fallbacks
        parent_jobs = list(Application.objects.filter(candidate_name='').select_related('assigned_employee'))
        parent_by_code = {}
        parent_by_title_client = {}
        sibling_recruiters_by_code = {}

        for pj in parent_jobs:
            code = _extract_remark_field_for_export(pj.remarks, 'Job Code')
            if code and code != 'N/A':
                parent_by_code[code] = pj
                if code not in sibling_recruiters_by_code:
                    sibling_recruiters_by_code[code] = []
                if pj.assigned_employee and pj.assigned_employee.email:
                    sibling_recruiters_by_code[code].append(pj.assigned_employee.email)

            pos = (pj.position or '').lower().strip()
            client = (pj.client_name or '').lower().strip()
            if pos and client and (pos, client) not in parent_by_title_client:
                parent_by_title_client[(pos, client)] = pj

        # 2. Pre-fetch users for hierarchy resolution
        all_users = {u.email.lower(): u for u in User.objects.all().prefetch_related('reporting_to')}
        reporting_map = {
            u.email.lower(): [p.email.lower() for p in u.reporting_to.all()]
            for u in all_users.values()
        }

        def get_hierarchy_info(recruiter_emails):
            tls = set()
            managers = set()
            for email in recruiter_emails:
                curr_email = email.lower() if email else ''
                visited = set()
                while curr_email and curr_email not in visited:
                    visited.add(curr_email)
                    curr_user = all_users.get(curr_email)
                    if not curr_user:
                        break
                    if curr_user.role in [Role.TEAM_LEAD, Role.SUB_LEAD]:
                        tls.add(curr_user.full_name or curr_user.email)
                    if curr_user.role in [Role.JUNIOR_MANAGER, Role.SENIOR_MANAGER]:
                        managers.add(curr_user.full_name or curr_user.email)

                    parents = reporting_map.get(curr_email, [])
                    curr_email = parents[0] if parents else None

            return {
                'tl': ', '.join(sorted(tls)) if tls else 'N/A',
                'manager': ', '.join(sorted(managers)) if managers else 'N/A'
            }

        hierarchy_cache = {}
        def get_cached_hierarchy(recruiter_emails):
            key = tuple(sorted(recruiter_emails))
            if key not in hierarchy_cache:
                hierarchy_cache[key] = get_hierarchy_info(recruiter_emails)
            return hierarchy_cache[key]

        headers = [
            'Applicant ID',
            'Applicant Name',
            'Email',
            'Job Code',
            'City',
            'State',
            'Applicant Status',
            'Job Title',
            'Job Type',
            'Client Name',
            'Tentative Start Date',
            'Manager',
            'Team Lead',
            'Recruiter',
            'PAN Card',
            'Aadhaar',
            'Alt Mobile',
            'Source',
            'Interest to Work',
            'Modified By',
            'Pay Rate',
            'Variable Pay',
            'Offer Value',
            'Profit Amount',
            'Date of Join',
            'Created Date',
            'Status Changed Date'
        ]

        pseudo_buffer = Echo()
        writer = csv.writer(pseudo_buffer)

        def row_generator():
            yield writer.writerow(headers)
            for app in queryset.iterator(chunk_size=2000):
                # Job code resolution
                display_job_code = _extract_remark_field_for_export(app.remarks, 'Job Code')
                if display_job_code == 'N/A' or not display_job_code:
                    pos_key = ((app.position or '').lower().strip(), (app.client_name or '').lower().strip())
                    pj_by_title = parent_by_title_client.get(pos_key)
                    if pj_by_title:
                        p_code = _extract_remark_field_for_export(pj_by_title.remarks, 'Job Code')
                        display_job_code = p_code if (p_code and p_code != 'N/A') else f"PPW - {pj_by_title.id:04d}"
                if not display_job_code:
                    display_job_code = 'N/A'

                display_position = app.position if (app.position and app.position != 'N/A') else 'N/A'
                pj = parent_by_code.get(display_job_code)
                display_job_type = _extract_remark_field_for_export(pj.remarks, 'Job Type') if pj else 'N/A'
                display_client_name = app.client_name if (app.client_name and app.client_name != 'N/A') else (pj.client_name if pj and pj.client_name else 'N/A')
                display_start_date = _extract_remark_field_for_export(pj.remarks, 'Start Date') if pj else 'N/A'

                recruiter_emails = list(sibling_recruiters_by_code.get(display_job_code, []))
                if not recruiter_emails and app.assigned_employee and app.assigned_employee.email:
                    recruiter_emails.append(app.assigned_employee.email)

                hierarchy = get_cached_hierarchy(recruiter_emails)

                # Status changed date
                status_changed_date = None
                if hasattr(app, 'status_notes') and app.status_notes:
                    for note in app.status_notes:
                        if note.content and note.content.startswith("Status updated to "):
                            status_part = note.content[18:].split(".")[0].split("\n")[0].strip()
                            if status_part == app.status:
                                status_changed_date = note.created_at
                                break
                if not status_changed_date:
                    status_changed_date = app.updated_at

                row = [
                    app.id,
                    app.candidate_name or 'N/A',
                    app.candidate_email or 'N/A',
                    display_job_code,
                    app.city or 'N/A',
                    app.state or 'N/A',
                    app.status or 'N/A',
                    display_position,
                    display_job_type,
                    display_client_name,
                    _format_date_ddmmyyyy(display_start_date),
                    hierarchy['manager'],
                    hierarchy['tl'],
                    app.recruiter or (app.assigned_employee.full_name if app.assigned_employee else 'System'),
                    app.pan_card or 'N/A',
                    app.aadhaar or 'N/A',
                    app.alternate_mobile_number or 'N/A',
                    app.source or 'N/A',
                    app.interest_to_work_for_client or 'N/A',
                    app.modified_by or 'System',
                    _extract_remark_field_for_export(app.remarks, 'Pay Rate'),
                    _extract_remark_field_for_export(app.remarks, 'Variable Pay'),
                    _extract_remark_field_for_export(app.remarks, 'Offer Value'),
                    _extract_remark_field_for_export(app.remarks, 'Profit Amount'),
                    _format_date_ddmmyyyy(_extract_remark_field_for_export(app.remarks, 'Date of Join')),
                    _format_date_ddmmyyyy(app.created_at),
                    _format_date_ddmmyyyy(status_changed_date)
                ]
                yield writer.writerow(row)

        response = StreamingHttpResponse(row_generator(), content_type='text/csv; charset=utf-8')
        response['Content-Disposition'] = 'attachment; filename="ats_applications.csv"'
        return response

    # Generate a pre-signed S3 URL for secure resume access (valid 1 hour)
    @action(detail=False, methods=['post'], url_path='generate-resume-url')
    def generate_resume_url(self, request):
        import boto3
        from botocore.config import Config
        import os
        import re
        from urllib.parse import urlparse, unquote

        raw_url = request.data.get('url', '')
        if not raw_url:
            return Response({'error': 'No URL provided'}, status=status.HTTP_400_BAD_REQUEST)

        parsed = urlparse(raw_url)
        s3_key = unquote(unquote(os.path.basename(parsed.path)))

        bucket_name = os.getenv('AWS_STORAGE_BUCKET_NAME', 'ats-resumestorage')
        region = os.getenv('AWS_S3_REGION_NAME', 'ap-south-1')
        access_key = os.getenv('AWS_ACCESS_KEY_ID')
        secret_key = os.getenv('AWS_SECRET_ACCESS_KEY')

        try:
            s3_config = Config(
                connect_timeout=5,
                read_timeout=15,
                retries={'max_attempts': 2}
            )
            s3_client = boto3.client(
                's3',
                region_name=region,
                aws_access_key_id=access_key,
                aws_secret_access_key=secret_key,
                config=s3_config
            )

            # Check if key exists in S3
            found_key = None
            try:
                s3_client.head_object(Bucket=bucket_name, Key=s3_key)
                found_key = s3_key
            except Exception:
                # Try space/underscore variations
                candidates = [
                    s3_key,
                    s3_key.replace('.docx', ' .docx').replace('.pdf', ' .pdf').replace('.doc', ' .doc'),
                    s3_key.replace(' .docx', '.docx').replace(' .pdf', '.pdf').replace(' .doc', '.doc'),
                    s3_key.replace(' ', '_'),
                    s3_key.replace('_', ' ')
                ]
                for cand in candidates:
                    try:
                        s3_client.head_object(Bucket=bucket_name, Key=cand)
                        found_key = cand
                        break
                    except Exception:
                        pass

            if found_key:
                # File exists in S3 -> Generate S3 presigned URL
                params = {
                    'Bucket': bucket_name,
                    'Key': found_key,
                    'ResponseContentDisposition': 'inline'
                }
                if found_key.lower().endswith('.pdf'):
                    params['ResponseContentType'] = 'application/pdf'
                elif found_key.lower().endswith('.docx'):
                    params['ResponseContentType'] = 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'
                elif found_key.lower().endswith('.doc'):
                    params['ResponseContentType'] = 'application/msword'

                presigned_url = s3_client.generate_presigned_url(
                    'get_object',
                    Params=params,
                    ExpiresIn=3600
                )
                return Response({'url': presigned_url}, status=status.HTTP_200_OK)

            # Fallback for legacy Cloudinary links: Generate signed Cloudinary URL
            if 'cloudinary.com' in raw_url:
                import cloudinary, cloudinary.utils
                cloudinary.config(
                    cloud_name=os.getenv('CLOUDINARY_CLOUD_NAME', 'ggdlbhrf'),
                    api_key=os.getenv('CLOUDINARY_API_KEY', '154731121199677'),
                    api_secret=os.getenv('CLOUDINARY_API_SECRET', 'dquFbWva1EO_bTI__FbKiCieRrs')
                )
                archive_url = cloudinary.utils.download_archive_url(
                    public_ids=[s3_key],
                    resource_type='raw'
                )
                return Response({'url': archive_url}, status=status.HTTP_200_OK)

            return Response({'error': f'Resume file {s3_key} not found'}, status=status.HTTP_404_NOT_FOUND)
        except Exception as e:
            return Response({'error': str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

    # Upload resume directly to AWS S3
    @action(detail=False, methods=['post'], url_path='upload-resume')
    def upload_resume(self, request):
        file_obj = request.FILES.get('file')
        if not file_obj:
            return Response({'error': 'No file uploaded'}, status=status.HTTP_400_BAD_REQUEST)

        import os
        import boto3
        from botocore.config import Config

        bucket_name = os.getenv('AWS_STORAGE_BUCKET_NAME', 'ats-resumestorage')
        region = os.getenv('AWS_S3_REGION_NAME', 'ap-south-1')
        access_key = os.getenv('AWS_ACCESS_KEY_ID')
        secret_key = os.getenv('AWS_SECRET_ACCESS_KEY')

        try:
            s3_config = Config(
                connect_timeout=5,
                read_timeout=15,
                retries={'max_attempts': 2}
            )
            s3_client = boto3.client(
                's3',
                region_name=region,
                aws_access_key_id=access_key,
                aws_secret_access_key=secret_key,
                config=s3_config
            )
            filename = file_obj.name

            content_type = 'application/octet-stream'
            if filename.lower().endswith('.pdf'):
                content_type = 'application/pdf'
            elif filename.lower().endswith('.docx'):
                content_type = 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'
            elif filename.lower().endswith('.doc'):
                content_type = 'application/msword'

            s3_client.upload_fileobj(
                file_obj,
                bucket_name,
                filename,
                ExtraArgs={'ContentType': content_type}
            )

            s3_url = f"s3://{bucket_name}/{filename}"
            return Response({'url': s3_url}, status=status.HTTP_200_OK)
        except Exception as e:
            return Response({'error': str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

    @action(detail=False, methods=['post'], url_path='parse-resume')
    def parse_resume(self, request):
        file_obj = request.FILES.get('file')
        if not file_obj:
            return Response({'error': 'No file uploaded'}, status=status.HTTP_400_BAD_REQUEST)

        name = file_obj.name.lower()
        text = ""

        try:
            if name.endswith('.pdf'):
                import pypdf
                reader = pypdf.PdfReader(file_obj)
                pages_text = []
                for page in reader.pages:
                    t = page.extract_text()
                    if t:
                        pages_text.append(t)
                text = "\n".join(pages_text)
            elif name.endswith('.docx'):
                import docx2txt
                text = docx2txt.process(file_obj)
            elif name.endswith('.txt'):
                text = file_obj.read().decode('utf-8', errors='ignore')
            else:
                return Response({'error': 'Unsupported file format. Please upload PDF, DOCX or TXT'}, status=status.HTTP_400_BAD_REQUEST)
        except Exception as e:
            return Response({'error': f'Failed to read file contents: {str(e)}'}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

        # Regex heuristics to parse details from raw text
        import re

        # 1. Extract email
        email_pattern = r'[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}'
        emails = re.findall(email_pattern, text)
        email = emails[0] if emails else ""

        # 2. Extract phone
        phone_pattern = r'(?:\+?\d{1,3}[- ]?)?\(?\d{3}\)?[- ]?\d{3}[- ]?\d{4}'
        phones = re.findall(phone_pattern, text)
        phone = phones[0] if phones else ""

        # 3. Extract name (look at the first 8 non-empty lines that don't match email, phone, or standard headers)
        lines = [line.strip() for line in text.split('\n') if line.strip()]
        candidate_name = ""
        for line in lines[:8]:
            # Skip if contains email, phone, or starts with common resume headers
            if "@" in line or any(p in line.lower() for p in ["phone", "resume", "cv", "page", "profile"]) or re.search(r'\d{4,}', line):
                continue
            # Words count should be between 2 and 4 (standard name)
            words = line.split()
            if 2 <= len(words) <= 4:
                candidate_name = line
                break

        # Fallback to filename if name not found in text
        if not candidate_name:
            filename_clean = re.sub(r'[-_]', ' ', file_obj.name.split('.')[0])
            filename_words = [w for w in filename_clean.split() if w.lower() not in ['resume', 'cv', 'latest', 'updated']]
            if filename_words:
                candidate_name = " ".join(filename_words).title()
            else:
                candidate_name = "Candidate Profile"

        # 4. Extract experience (removed as requested, keeping field blank)
        experience = ""

        # 5. Extract degree (exact higher qualification line, prioritizing Education section)
        degree = ""
        degree_ranks = [
            (r'\b(?:ph\.?d|doctorate|doctor of philosophy)\b', 5, 'PhD'),
            (r'\b(?:master|m\.?s\b|m\.?tech|m\.?c\.?a|m\.?b\.?a|m\.?e|m\.?phil|post\s*graduate)\b', 4, 'Masters'),
            (r'\b(?:bachelor|b\.?s\b|b\.?tech|b\.?e\b|b\.?c\.?a|b\.?b\.?a|b\.?sc|undergraduate)\b', 3, 'Bachelors'),
            (r'\b(?:diploma|associate)\b', 2, 'Diploma')
        ]

        lines_list = [line.strip() for line in text.split('\n') if line.strip()]
        best_rank = 0
        best_val = ""
        in_education = False

        edu_headers = r'^(?:education|educational|academics?|academic background|qualifications?)\b'
        other_headers = r'^(?:experience|employment|work|history|professional|projects?|skills?|summary|profile|about|certifications?)\b'

        for line in lines_list:
            # Check for section boundaries
            if re.search(edu_headers, line, re.IGNORECASE):
                in_education = True
                continue
            elif re.search(other_headers, line, re.IGNORECASE):
                in_education = False

            for pattern, rank, label in degree_ranks:
                match = re.search(pattern, line, re.IGNORECASE)
                if match:
                    # Boost rank significantly if found inside the Education section
                    actual_rank = rank + 10 if in_education else rank
                    if actual_rank > best_rank:
                        best_rank = actual_rank
                        matched_text = match.group(0)

                        # Find the most specific degree phrase in that line
                        detailed_patterns = [
                            r'\b(?:master of science|master of technology|master of computer applications|master of business administration|master of engineering)\b',
                            r'\b(?:bachelor of technology|bachelor of science|bachelor of engineering|bachelor of computer applications|bachelor of business administration)\b',
                            r'\b(?:m\.?s\b|m\.?tech|m\.?c\.?a|m\.?b\.?a|b\.?s\b|b\.?tech|b\.?e\b|b\.?c\.?a|ph\.?d|diploma)\b',
                            r'\b(?:masters?|bachelors?|doctorate|diploma)\b'
                        ]
                        for dp in detailed_patterns:
                            m_det = re.search(dp, line, re.IGNORECASE)
                            if m_det:
                                matched_text = m_det.group(0)
                                break

                        # Normalize punctuation (e.g. M.Tech -> M.Tech)
                        normalized = matched_text.strip()
                        # Capitalize nicely
                        best_val = normalized.title() if len(normalized) > 4 else normalized.upper()

        degree = best_val if best_val else "Bachelors Degree"

        # 6. Extract skills
        common_skills = [
            "React", "Angular", "Vue", "JavaScript", "TypeScript", "Node", "Express",
            "Python", "Django", "Flask", "FastAPI", "Java", "Spring Boot", "Spring",
            "Hibernate", "C#", ".NET", "C++", "Golang", "PHP", "Laravel", "Ruby",
            "Rails", "SQL", "MySQL", "PostgreSQL", "MongoDB", "Redis", "Elasticsearch",
            "AWS", "Azure", "GCP", "Docker", "Kubernetes", "Terraform", "Jenkins",
            "Git", "HTML", "CSS", "Sass", "Redux", "GraphQL", "REST API", "Microservices"
        ]
        matched_skills = []
        for skill in common_skills:
            if re.search(r'\b' + re.escape(skill) + r'\b', text, re.IGNORECASE):
                matched_skills.append(skill)

        skills_str = ", ".join(matched_skills[:8]) if matched_skills else "React, TypeScript, JavaScript"

        # Split candidate_name into first/last name
        name_parts = candidate_name.split()
        first_name = name_parts[0] if name_parts else "Jane"
        last_name = " ".join(name_parts[1:]) if len(name_parts) > 1 else "Smith"

        return Response({
            'firstName': first_name,
            'lastName': last_name,
            'email': email,
            'phone': phone,
            'skills': skills_str,
            'experience': experience,
            'degree': degree,
            'fileName': file_obj.name
        }, status=status.HTTP_200_OK)

    @staticmethod
    def extract_job_code_fast(remarks):
        if not remarks:
            return 'N/A'

        search_start = 0

        while True:
            idx = remarks.find('Job Code:', search_start)

            if idx == -1:
                idx = remarks.lower().find('job code:', search_start)

            if idx == -1:
                return 'N/A'

            start = idx + 9
            end = len(remarks)
            for nl in ('\r', '\n'):
                pos = remarks.find(nl, start)
                if pos != -1 and pos < end:
                    end = pos
            val = remarks[start:end].strip()

            if val and val.upper().startswith('PPW'):
                return val

            search_start = start

    @staticmethod
    def _resolve_fallback_parent_job(candidates, cand_created_at):
        """
        Resolve a parent job via position/client fallback using only job postings
        created on or before the candidate application's creation timestamp.
        Never attaches a candidate record to a job created after the candidate.
        """
        if not candidates or cand_created_at is None:
            return None
        on_or_before = [
            c for c in candidates
            if c[10] is not None and c[10] <= cand_created_at
        ]
        if not on_or_before:
            return None
        on_or_before.sort(key=lambda x: x[10], reverse=True)
        return on_or_before[0]

    @action(detail=False, methods=['get'], url_path='hierarchy-stats')
    def hierarchy_stats(self, request):
        from collections import defaultdict
        start_date = request.query_params.get('start_date')
        end_date = request.query_params.get('end_date')
        if start_date and len(start_date) == 10 and start_date[2] == '-' and start_date[5] == '-':
            d, m, y = start_date.split('-')
            if len(y) == 4:
                start_date = f'{y}-{m}-{d}'
        if end_date and len(end_date) == 10 and end_date[2] == '-' and end_date[5] == '-':
            d, m, y = end_date.split('-')
            if len(y) == 4:
                end_date = f'{y}-{m}-{d}'

        version = get_hierarchy_stats_version()
        cache_key = f"hierarchy_stats_v{version}_{start_date or 'all'}_{end_date or 'all'}"
        cached_response = get_cached_hierarchy_stats(cache_key)
        if cached_response is not None:
            return Response(cached_response, status=status.HTTP_200_OK)

        TARGET_STATUS_PREFIXES = (
            ('submitted', 'status updated to submitted'),
            ('interview scheduled', 'status updated to interview scheduled'),
            ('interview completed', 'status updated to interview completed'),
            ('offer sent', 'status updated to offer sent'),
            ('offer accepted', 'status updated to offer accepted'),
            ('placed', 'status updated to placed'),
        )

        extract_job_code_fast = self.extract_job_code_fast

        apps_tuples = []
        app_job_codes = {}
        app_created_dates = {}
        candidate_groups = defaultdict(list)
        group_has_real_job = defaultdict(bool)

        for row in Application.objects.values_list(
            'id', 'candidate_name', 'candidate_email', 'position', 'client_name',
            'remarks', 'recruiter', 'assigned_employee__email', 'status', 'modified_by', 'created_at'
        ).iterator(chunk_size=4000):
            app_id, cand_name, cand_email, pos, client, remarks, rec, emp_email, app_status, mod_by, created_at = row
            code = extract_job_code_fast(remarks)
            app_job_codes[app_id] = code
            c_date = created_at.strftime('%Y-%m-%d') if created_at else ''
            app_created_dates[app_id] = c_date

            item = (app_id, cand_name, cand_email, pos, client, code, rec, emp_email, app_status, mod_by, created_at)
            apps_tuples.append(item)

            if cand_name:
                k = (cand_email or '').lower().strip() or cand_name.lower().strip()
                candidate_groups[k].append(item)
                if code != 'N/A':
                    group_has_real_job[k] = True

        notes_map = defaultdict(dict)
        for app_id, content, created_at in Note.objects.filter(
            content__istartswith='Status updated to '
        ).values_list('application_id', 'content', 'created_at').order_by('created_at').iterator(chunk_size=4000):
            c_lower = (content or '').strip().lower()
            for st_key, prefix in TARGET_STATUS_PREFIXES:
                if c_lower.startswith(prefix):
                    d_str = created_at.strftime('%Y-%m-%d') if created_at else ''
                    notes_map[app_id][st_key] = (d_str, created_at)
                    break

        submitted_app_ids = set()
        for app_id, status_map in notes_map.items():
            submitted_info = status_map.get('submitted')
            if not submitted_info:
                continue
            submitted_date = submitted_info[0]
            if submitted_date and (not start_date or not end_date or (start_date <= submitted_date <= end_date)):
                submitted_app_ids.add(app_id)

        users = list(User.objects.filter(is_active=True).exclude(role__in=['ADMIN', 'REPORTING_TEAM']).values_list('email', 'full_name'))

        deduplicated_apps = []
        for item in apps_tuples:
            app_id, cand_name, cand_email, pos, client, remarks, rec, emp_email, app_status, mod_by, created_at = item
            if not cand_name:
                deduplicated_apps.append(item)
                continue
            k = (cand_email or '').lower().strip() or cand_name.lower().strip()
            if group_has_real_job[k]:
                if app_job_codes[app_id] != 'N/A':
                    deduplicated_apps.append(item)
            else:
                group = candidate_groups[k]
                if app_id == group[0][0]:
                    deduplicated_apps.append(item)

        code_map = {}
        pos_client_map = defaultdict(list)
        for item in deduplicated_apps:
            app_id, cand_name, cand_email, pos, client, remarks, rec, emp_email, app_status, mod_by, created_at = item
            if cand_name:
                continue
            code = app_job_codes[app_id]
            if code != 'N/A':
                key = code.upper().strip()
                if key not in code_map:
                    code_map[key] = item
            norm_pos = (pos or '').lower().strip()
            norm_client = (client or '').lower().strip()
            if norm_pos and norm_client:
                pos_client_map[f'{norm_pos}|{norm_client}'].append(item)

        parent_job_by_app_id = {}
        for item in deduplicated_apps:
            app_id, cand_name, cand_email, pos, client, remarks, rec, emp_email, app_status, mod_by, created_at = item
            if not cand_name:
                parent_job_by_app_id[app_id] = item
                continue
            code = app_job_codes[app_id]
            if code != 'N/A':
                p = code_map.get(code.upper().strip())
                if p:
                    parent_job_by_app_id[app_id] = p
                    continue
            norm_pos = (pos or '').lower().strip()
            norm_client = (client or '').lower().strip()
            if not norm_pos or not norm_client:
                parent_job_by_app_id[app_id] = None
                continue
            candidates = pos_client_map.get(f'{norm_pos}|{norm_client}')
            parent_job_by_app_id[app_id] = self._resolve_fallback_parent_job(candidates, created_at)

        def get_trans_info(app_id, app_st, created_at, created_date_str, target_status_lower):
            app_n = notes_map.get(app_id)
            if app_n and target_status_lower in app_n:
                d_str, dt = app_n[target_status_lower]
                return (d_str, True, dt)
            if (app_st or '').lower() == target_status_lower:
                return (created_date_str, False, created_at)
            return ('', False, None)

        user_by_email = {u[0].lower().strip(): u[0].lower().strip() for u in users}
        name_to_emails = defaultdict(list)
        for u in users:
            if u[1]:
                name_to_emails[u[1].lower().strip()].append(u[0].lower().strip())

        user_apps_map = defaultdict(list)

        for item in deduplicated_apps:

            app_id, cand_name, cand_email, pos, client, remarks, rec, emp_email, app_status, mod_by, created_at = item

            matched_emails = set()

            e_email = (emp_email or '').lower().strip()

            if e_email and e_email in user_by_email:

                matched_emails.add(e_email)

            if rec:

                rec_lower = rec.lower().strip()

                if rec_lower in user_by_email:

                    matched_emails.add(rec_lower)

                if rec_lower in name_to_emails:

                    for target in name_to_emails[rec_lower]:

                        matched_emails.add(target)

            for e in matched_emails:

                user_apps_map[e].append(item)

        # Submission attribution must use all applications with a qualifying

        # Submitted transition, not the globally deduplicated application set.

        user_subs_map = defaultdict(list)

        for item in apps_tuples:

            if item[0] not in submitted_app_ids:

                continue

            app_id, cand_name, cand_email, pos, client, remarks, rec, emp_email, app_status, mod_by, created_at = item

            if not cand_name:

                continue

            matched_emails = set()

            e_email = (emp_email or '').lower().strip()

            if e_email and e_email in user_by_email:

                matched_emails.add(e_email)

            if rec:

                rec_lower = rec.lower().strip()

                if rec_lower in user_by_email:

                    matched_emails.add(rec_lower)

                if rec_lower in name_to_emails:

                    for target in name_to_emails[rec_lower]:

                        matched_emails.add(target)

            for e in matched_emails:

                user_subs_map[e].append(item)

        placed_apps_for_hierarchy = []
        for k, group in candidate_groups.items():
            if group_has_real_job[k]:
                for item in group:
                    if app_job_codes[item[0]] != 'N/A':
                        d, _, _ = get_trans_info(item[0], item[8], item[10], app_created_dates[item[0]], 'placed')
                        mod_by = item[9]
                        if d and (not start_date or not end_date or (d >= start_date and d <= end_date)) and (mod_by and mod_by.lower() != 'system'):
                            placed_apps_for_hierarchy.append(item)
            else:
                qualifying = []
                for item in group:
                    date_str, has_note, dt = get_trans_info(item[0], item[8], item[10], app_created_dates[item[0]], 'placed')
                    mod_by = item[9]
                    if date_str and (not start_date or not end_date or (date_str >= start_date and date_str <= end_date)) and (mod_by and mod_by.lower() != 'system'):
                        qualifying.append((item, has_note, dt))
                if qualifying:
                    qualifying.sort(key=lambda x: (1 if x[1] else 0, x[2] or x[0][10], x[0][0]))
                    placed_apps_for_hierarchy.append(qualifying[-1][0])

        user_onboard_map = defaultdict(list)
        for item in placed_apps_for_hierarchy:
            matched_emails = set()
            emp_email = (item[7] or '').lower().strip()
            if emp_email and emp_email in user_by_email:
                matched_emails.add(emp_email)
            rec = item[6]
            if rec:
                rec_lower = rec.lower().strip()
                if rec_lower in user_by_email:
                    matched_emails.add(rec_lower)
                if rec_lower in name_to_emails:
                    for target in name_to_emails[rec_lower]:
                        matched_emails.add(target)
            for e in matched_emails:
                user_onboard_map[e].append(item)

        app_sub_match = {}
        app_int_match = {}
        app_off_match = {}
        app_acc_match = {}
        app_parent_job_code_date = {}

        for item in deduplicated_apps:
            aid = item[0]
            # Jobs Count must be based solely on actual job-posting records (candidate_name == ''),
            # never synthesized or inflated from historical candidate applications.
            if item[1]:
                app_parent_job_code_date[aid] = None
            else:
                p_date = app_created_dates[aid]
                if not start_date or not end_date or (p_date >= start_date and p_date <= end_date):
                    code = app_job_codes[aid]
                    if not code or code == 'N/A':
                        code = f'PPW-{str(aid).zfill(4)}'
                    app_parent_job_code_date[aid] = code.upper().strip()
                else:
                    app_parent_job_code_date[aid] = None

            if item[1]:
                d_sub, _, _ = get_trans_info(aid, item[8], item[10], app_created_dates[aid], 'submitted')
                app_sub_match[aid] = bool(d_sub and (not start_date or not end_date or (d_sub >= start_date and d_sub <= end_date)))
            else:
                app_sub_match[aid] = False

            d_s, _, _ = get_trans_info(aid, item[8], item[10], app_created_dates[aid], 'interview scheduled')
            d_c, _, _ = get_trans_info(aid, item[8], item[10], app_created_dates[aid], 'interview completed')
            match_s = bool(d_s and (not start_date or not end_date or (d_s >= start_date and d_s <= end_date)))
            match_c = bool(d_c and (not start_date or not end_date or (d_c >= start_date and d_c <= end_date)))
            app_int_match[aid] = match_s or match_c

            d_off, _, _ = get_trans_info(aid, item[8], item[10], app_created_dates[aid], 'offer sent')
            app_off_match[aid] = bool(d_off and (not start_date or not end_date or (d_off >= start_date and d_off <= end_date)))

            d_acc, _, _ = get_trans_info(aid, item[8], item[10], app_created_dates[aid], 'offer accepted')
            app_acc_match[aid] = bool(d_acc and (not start_date or not end_date or (d_acc >= start_date and d_acc <= end_date)))

        user_metrics = {}
        for u in users:
            email = u[0].lower()
            user_apps = user_apps_map.get(email, [])

            seen_jobs = set()
            int_count = 0
            off_count = 0
            off_acc = 0
            for a in user_apps:
                aid = a[0]
                jcode = app_parent_job_code_date[aid]
                if jcode:
                    seen_jobs.add(jcode)
                if app_int_match[aid]:
                    int_count += 1
                if app_off_match[aid]:
                    off_count += 1
                if app_acc_match[aid]:
                    off_acc += 1

            sub_count = 0
            submission_ids = []
            for a in user_subs_map.get(email, []):
                if a[0] in submitted_app_ids:
                    sub_count += 1
                    submission_ids.append(a[0])
            onboard = len(user_onboard_map.get(email, []))

            user_metrics[email] = {
                'jobsCount': len(seen_jobs),
                'submissions': sub_count,
                'submissionIds': submission_ids,
                'interviews': int_count,
                'offers': off_count,
                'offerAccepted': off_acc,
                'onboard': onboard,
                'jobCodes': list(seen_jobs)
            }

        response_data = {
            'user_metrics': user_metrics,
            'start_date': start_date,
            'end_date': end_date
        }
        set_cached_hierarchy_stats(cache_key, response_data, timeout=900)

        return Response(response_data, status=status.HTTP_200_OK)

    @action(detail=False, methods=['get', 'post'], url_path='hierarchy-drilldown')
    def hierarchy_drilldown(self, request):
        import hashlib
        import json
        import re
        from collections import defaultdict
        start_date = request.query_params.get('start_date') or request.data.get('start_date')
        end_date = request.query_params.get('end_date') or request.data.get('end_date')
        if start_date and len(start_date) == 10 and start_date[2] == '-' and start_date[5] == '-':
            d, m, y = start_date.split('-')
            if len(y) == 4:
                start_date = f'{y}-{m}-{d}'
        if end_date and len(end_date) == 10 and end_date[2] == '-' and end_date[5] == '-':
            d, m, y = end_date.split('-')
            if len(y) == 4:
                end_date = f'{y}-{m}-{d}'
        metric_type = request.query_params.get('metric_type') or request.data.get('metric_type')
        emails_param = request.query_params.get('emails') or request.data.get('emails')

        if isinstance(emails_param, list):
            target_emails = [e.strip().lower() for e in emails_param if e and isinstance(e, str) and e.strip()]
        elif isinstance(emails_param, str):
            target_emails = [e.strip().lower() for e in emails_param.split(',') if e.strip()]
        else:
            target_emails = []

        version = get_hierarchy_stats_version()
        user_scope = str(getattr(request.user, 'pk', getattr(request.user, 'email', 'anonymous'))) if (request.user and request.user.is_authenticated) else 'anonymous'
        user_role = getattr(request.user, 'role', '') if (request.user and request.user.is_authenticated) else ''
        key_dict = {
            'version': version,
            'metric_type': metric_type or '',
            'start_date': start_date or '',
            'end_date': end_date or '',
            'target_emails': sorted(target_emails),
            'user_scope': user_scope,
            'user_role': user_role,
        }
        key_hash = hashlib.sha256(json.dumps(key_dict, sort_keys=True).encode('utf-8')).hexdigest()
        cache_key = f"hierarchy_drilldown_{key_hash}"
        cached_response = get_cached_hierarchy_stats(cache_key)
        if cached_response is not None:
            return Response(cached_response, status=status.HTTP_200_OK)

        users = list(User.objects.filter(is_active=True).exclude(role__in=['ADMIN', 'REPORTING_TEAM']))
        target_names = [u.full_name.lower().strip() for u in users if u.email.lower().strip() in target_emails and u.full_name]

        extract_job_code_fast = self.extract_job_code_fast

        apps_tuples = []
        candidate_groups = defaultdict(list)
        for row in Application.objects.values_list(
            'id', 'candidate_name', 'candidate_email', 'position', 'client_name',
            'remarks', 'recruiter', 'assigned_employee__email', 'status', 'modified_by', 'created_at'
        ).iterator(chunk_size=4000):
            app_id, cand_name, cand_email, pos, client, remarks, rec, emp_email, app_status, mod_by, created_at = row
            code = extract_job_code_fast(remarks)
            item = (app_id, cand_name, cand_email, pos, client, code, rec, emp_email, app_status, mod_by, created_at)
            apps_tuples.append(item)
            if cand_name:
                k = (cand_email or '').lower().strip() or cand_name.lower().strip()
                candidate_groups[k].append(item)

        DRILLDOWN_STATUS_PREFIXES = (
            ('submitted', 'status updated to submitted'),
            ('interview scheduled', 'status updated to interview scheduled'),
            ('interview completed', 'status updated to interview completed'),
            ('offer sent', 'status updated to offer sent'),
            ('offer accepted', 'status updated to offer accepted'),
            ('placed', 'status updated to placed'),
            ('rejected', 'status updated to rejected'),
        )

        notes_map = defaultdict(dict)
        for app_id, content, created_at in Note.objects.filter(
            content__istartswith='Status updated to '
        ).values_list('application_id', 'content', 'created_at').order_by('created_at').iterator(chunk_size=4000):
            c_lower = (content or '').strip().lower()
            for st_key, prefix in DRILLDOWN_STATUS_PREFIXES:
                if c_lower.startswith(prefix):
                    d_str = created_at.strftime('%Y-%m-%d') if created_at else ''
                    notes_map[app_id][st_key] = (d_str, created_at)
                    break

        def get_remark_field(remarks_or_code, field_name):
            if field_name == 'Job Code':
                if remarks_or_code and str(remarks_or_code) != 'N/A' and str(remarks_or_code).upper().startswith('PPW'):
                    return str(remarks_or_code)
                return 'N/A'
            return 'N/A'

        deduplicated_apps = []
        for a in apps_tuples:
            if not a[1]:
                deduplicated_apps.append(a)
                continue
            k = (a[2] or '').lower().strip() or (a[1] or '').lower().strip()
            group = candidate_groups[k]
            has_real_job = any(get_remark_field(x[5], 'Job Code') != 'N/A' for x in group)
            if has_real_job:
                if get_remark_field(a[5], 'Job Code') != 'N/A':
                    deduplicated_apps.append(a)
            else:
                if a[0] == group[0][0]:
                    deduplicated_apps.append(a)

        code_map = {}
        pos_client_map = defaultdict(list)
        for a in deduplicated_apps:
            if a[1]:
                continue
            code = get_remark_field(a[5], 'Job Code')
            if code and code != 'N/A':
                key = code.upper().strip()
                if key not in code_map:
                    code_map[key] = a
            norm_pos = (a[3] or '').lower().strip()
            norm_client = (a[4] or '').lower().strip()
            if norm_pos and norm_client:
                pos_client_map[f'{norm_pos}|{norm_client}'].append(a)

        def find_parent_job(app_tuple):
            if not app_tuple:
                return None
            if not app_tuple[1]:
                return app_tuple
            direct_code = get_remark_field(app_tuple[5], 'Job Code')
            if direct_code and direct_code != 'N/A':
                p = code_map.get(direct_code.upper().strip())
                if p:
                    return p
            norm_pos = (app_tuple[3] or '').lower().strip()
            norm_client = (app_tuple[4] or '').lower().strip()
            if not norm_pos or not norm_client:
                return None
            candidates = pos_client_map.get(f'{norm_pos}|{norm_client}')
            return self._resolve_fallback_parent_job(candidates, app_tuple[10])

        def get_status_transition_info(app_tuple, target_status):
            app_n = notes_map.get(app_tuple[0])
            target_lower = target_status.lower()
            if app_n and target_lower in app_n:
                d_str, dt = app_n[target_lower]
                return (d_str, True, dt)
            if (app_tuple[8] or '').lower() == target_lower:
                return (app_tuple[10].strftime('%Y-%m-%d') if app_tuple[10] else '', False, app_tuple[10])
            return ('', False, None)

        def get_status_transition_date(app_tuple, target_status):
            date_str, _, _ = get_status_transition_info(app_tuple, target_status)
            return date_str

        user_apps = []
        user_subs = []
        for a in deduplicated_apps:
            emp_email = a[7].lower().strip() if a[7] else None
            rec_lower = a[6].lower().strip() if a[6] else None
            is_match = False
            if not target_emails or (emp_email and emp_email in target_emails):
                is_match = True
            if not target_emails or (rec_lower and (rec_lower in target_emails or rec_lower in target_names)):
                is_match = True
            if is_match:
                user_apps.append(a)
                if a[1]:
                    user_subs.append(a)

        status_notes_prefetch = Prefetch(
            'notes',
            queryset=Note.objects.filter(
                content__startswith='Status updated to '
            ).select_related('author').order_by('created_at'),
            to_attr='status_notes'
        )

        if metric_type == 'JOBS':
            date_filtered = []
            for a in user_apps:
                # Jobs drilldown must match hierarchy_stats Jobs Count by counting
                # only actual job-posting records (candidate_name == '').
                if a[1]:
                    continue
                d = (a[10].strftime('%Y-%m-%d') if a[10] else '')
                if not start_date or not end_date or (d >= start_date and d <= end_date):
                    date_filtered.append(a)

            groups_by_code = defaultdict(list)
            ordered_group_keys = []
            parent_by_key = {}
            all_needed_ids = set()

            for item in date_filtered:
                code = get_remark_field(item[5], 'Job Code')
                if not code or code == 'N/A':
                    code = f'PPW-{str(item[0]).zfill(4)}'
                key = code.upper().strip()
                if key not in groups_by_code:
                    ordered_group_keys.append(key)
                    parent_by_key[key] = item
                groups_by_code[key].append(item)
                all_needed_ids.add(item[0])

            needed_instances = {
                app.id: app for app in Application.objects.filter(id__in=all_needed_ids)
                .annotate(publish_to_foundit_annotated=Exists(JobBoardPosting.objects.filter(job=OuterRef('pk'), job_board='Foundit')))
                .select_related('assigned_employee')
                .prefetch_related(status_notes_prefetch)
                .defer('ai_job_embedding', 'ai_job_embedding_nemotron', 'ai_job_embedding_metadata', 'job_embedding')
            }

            job_results = []
            for key in ordered_group_keys:
                group = groups_by_code[key]
                parent = parent_by_key[key]
                rep_tuple = parent or next((x for x in group if not x[1]), group[0])
                rep_obj = needed_instances.get(rep_tuple[0])
                if not rep_obj:
                    continue

                group_objs = [needed_instances[x[0]] for x in group if x[0] in needed_instances]
                rep_data = ApplicationSerializer(rep_obj, context={'request': request}).data
                rep_data['associatedApps'] = ApplicationSerializer(group_objs, many=True, context={'request': request}).data
                job_results.append(rep_data)

            response_data = {
                'results': job_results,
                'count': len(job_results)
            }
            set_cached_hierarchy_stats(cache_key, response_data, timeout=900)
            return Response(response_data, status=status.HTTP_200_OK)

        elif metric_type == 'SUBMISSIONS':
            matched = [a for a in user_subs if (lambda d: bool(d and (not start_date or not end_date or (d >= start_date and d <= end_date))))(get_status_transition_date(a, 'Submitted'))]
        elif metric_type == 'INTERVIEWS':
            matched = [a for a in user_apps if (lambda ds, dc: (ds and (not start_date or not end_date or (ds >= start_date and ds <= end_date))) or (dc and (not start_date or not end_date or (dc >= start_date and dc <= end_date))))(get_status_transition_date(a, 'Interview Scheduled'), get_status_transition_date(a, 'Interview Completed'))]
        elif metric_type == 'OFFERS':
            matched = [a for a in user_apps if (lambda d: bool(d and (not start_date or not end_date or (d >= start_date and d <= end_date))))(get_status_transition_date(a, 'Offer Sent'))]
        elif metric_type == 'OFFER_ACCEPTED':
            matched = [a for a in user_apps if (lambda d: bool(d and (not start_date or not end_date or (d >= start_date and d <= end_date))))(get_status_transition_date(a, 'Offer Accepted'))]
        elif metric_type == 'ONBOARD':
            placed_apps_for_hierarchy = []
            for k, group in candidate_groups.items():
                has_real_job = any(get_remark_field(x[5], 'Job Code') != 'N/A' for x in group)
                if has_real_job:
                    for a in group:
                        if get_remark_field(a[5], 'Job Code') != 'N/A':
                            d = get_status_transition_date(a, 'Placed')
                            if d and (not start_date or not end_date or (d >= start_date and d <= end_date)) and (a[9] and a[9].lower() != 'system'):
                                placed_apps_for_hierarchy.append(a)
                else:
                    qualifying = []
                    for a in group:
                        date_str, has_note, dt = get_status_transition_info(a, 'Placed')
                        if date_str and (not start_date or not end_date or (date_str >= start_date and date_str <= end_date)) and (a[9] and a[9].lower() != 'system'):
                            qualifying.append((a, has_note, dt))
                    if qualifying:
                        qualifying.sort(key=lambda item: (1 if item[1] else 0, item[2] or item[0][10], item[0][0]))
                        placed_apps_for_hierarchy.append(qualifying[-1][0])

            matched = []
            for a in placed_apps_for_hierarchy:
                emp_email = a[7].lower() if a[7] else None
                rec_lower = a[6].lower() if a[6] else None
                is_match = False
                if not target_emails or (emp_email and emp_email in target_emails):
                    is_match = True
                if not target_emails or (rec_lower and (rec_lower in target_emails or rec_lower in target_names)):
                    is_match = True
                if is_match:
                    matched.append(a)
        elif metric_type == 'REJECTIONS':
            matched = [a for a in user_apps if (lambda d: bool(d and (not start_date or not end_date or (d >= start_date and d <= end_date))))(get_status_transition_date(a, 'Rejected'))]
        else:
            matched = []

        matched_ids = [a[0] for a in matched]
        needed_instances = {
            app.id: app for app in Application.objects.filter(id__in=matched_ids)
            .annotate(publish_to_foundit_annotated=Exists(JobBoardPosting.objects.filter(job=OuterRef('pk'), job_board='Foundit')))
            .select_related('assigned_employee')
            .prefetch_related(status_notes_prefetch)
            .defer('ai_job_embedding', 'ai_job_embedding_nemotron', 'ai_job_embedding_metadata', 'job_embedding')
        }
        ordered_instances = [needed_instances[aid] for aid in matched_ids if aid in needed_instances]
        serialized = ApplicationSerializer(ordered_instances, many=True, context={'request': request}).data
        response_data = {
            'results': serialized,
            'count': len(serialized)
        }
        set_cached_hierarchy_stats(cache_key, response_data, timeout=900)
        return Response(response_data, status=status.HTTP_200_OK)

    # Dynamic metrics loader for role dashboards
    @action(detail=False, methods=['get'], url_path='dashboard-stats')
    def dashboard_stats(self, request):
        user = request.user

        # A. ADMIN / CEO STATS
        if user.is_superuser or user.role in [Role.ADMIN, Role.CEO]:
            total_staff = User.objects.count()
            active_staff = User.objects.filter(is_active=True).count()
            inactive_staff = total_staff - active_staff

            # Role breakups
            role_breakups = User.objects.values('role').annotate(count=Count('role'))
            role_data = {item['role']: item['count'] for item in role_breakups}

            # Team breakups
            team_breakups = User.objects.values('team__name').annotate(count=Count('email'))
            team_data = {item['team__name'] or 'Unassigned': item['count'] for item in team_breakups}

            return Response({
                'dashboard_type': 'ADMIN',
                'total_employees': total_staff,
                'active_employees': active_staff,
                'inactive_employees': inactive_staff,
                'role_distribution': role_data,
                'team_distribution': team_data
            }, status=status.HTTP_200_OK)

        # B. MANAGER / LEADER STATS
        elif user.role in [Role.SENIOR_MANAGER, Role.JUNIOR_MANAGER, Role.TEAM_LEAD, Role.SUB_LEAD]:
            # Get all teams the user leads or belongs to
            user_teams = list(user.teams.all())
            first_team = user_teams[0] if user_teams else None
            team_name = first_team.name if first_team else 'General'

            # Resolve team roster
            if user.role == Role.SENIOR_MANAGER:
                team_members = User.objects.filter(role=Role.ASSOCIATE_ANALYST)
            elif user_teams:
                team_members = User.objects.filter(teams__in=user_teams, role=Role.ASSOCIATE_ANALYST).distinct()
            else:
                team_members = User.objects.none()

            team_applications = Application.objects.filter(assigned_employee__in=team_members)

            open_reqs = team_applications.filter(status='New').count()
            active_pipes = team_applications.exclude(status__in=['New', 'Selected', 'Rejected', 'Closed']).count()
            total_hires = team_applications.filter(status='Selected').count()

            return Response({
                'dashboard_type': 'LEAD',
                'team_name': team_name,
                'team_associates_count': team_members.count(),
                'open_requirements': open_reqs,
                'active_pipeline': active_pipes,
                'total_hires': total_hires,
                'selection_rate': round((total_hires / team_applications.count() * 100), 1) if team_applications.exists() else 0.0
            }, status=status.HTTP_200_OK)

        # C. ASSOCIATE ANALYST STATS
        elif user.role == Role.ASSOCIATE_ANALYST:
            my_apps = Application.objects.filter(assigned_employee=user)

            my_new = my_apps.filter(status='New').count()
            my_active = my_apps.exclude(status__in=['New', 'Selected', 'Rejected', 'Closed']).count()
            my_hires = my_apps.filter(status='Selected').count()

            return Response({
                'dashboard_type': 'ASSOCIATE',
                'my_total_positions': my_apps.count(),
                'pending_sourcing': my_new,
                'active_pipeline': my_active,
                'placed_candidates': my_hires,
                'sourced_rate': round(((my_apps.count() - my_new) / my_apps.count() * 100), 1) if my_apps.exists() else 0.0
            }, status=status.HTTP_200_OK)

        return Response({"error": "Stats not resolved for role."}, status=status.HTTP_400_BAD_REQUEST)

    @action(detail=True, methods=['get', 'post'], url_path='validate-foundit')
    def validate_foundit(self, request, pk=None):
        from users.models import Role
        if request.user.role not in [Role.ADMIN, Role.TEAM_LEAD] and not request.user.is_superuser:
            from rest_framework.exceptions import PermissionDenied
            raise PermissionDenied("Only Administrators and Team Leads are authorized to validate jobs for Foundit.")

        job = self.get_object()
        if job.candidate_name:
            return Response(
                {"success": False, "valid": False, "error": "Foundit publishing is only valid for job requirements (candidate_name must be empty)."},
                status=status.HTTP_400_BAD_REQUEST
            )
        from applications.integrations.foundit.mappers import FounditJobMapper
        from applications.integrations.foundit.client import FounditValidationError
        try:
            FounditJobMapper.map_ats_job_to_foundit_payload(job)
            return Response({
                "success": True,
                "valid": True,
                "message": "Job posting passed all Foundit validation checks and is ready for publication.",
                "job_id": job.id,
                "title": job.position
            }, status=status.HTTP_200_OK)
        except FounditValidationError as e:
            return Response({
                "success": False,
                "valid": False,
                "error": str(e),
                "job_id": job.id
            }, status=status.HTTP_400_BAD_REQUEST)
        except Exception as e:
            return Response({
                "success": False,
                "valid": False,
                "error": f"Validation failed: {str(e)}",
                "job_id": job.id
            }, status=status.HTTP_400_BAD_REQUEST)

    @action(detail=True, methods=['post'], url_path='publish-foundit')
    def publish_foundit(self, request, pk=None):
        from users.models import Role
        if request.user.role not in [Role.ADMIN, Role.TEAM_LEAD] and not request.user.is_superuser:
            from rest_framework.exceptions import PermissionDenied
            raise PermissionDenied("Only Administrators and Team Leads are authorized to publish jobs to external boards.")

        job = self.get_object()
        if job.candidate_name:
            return Response(
                {"success": False, "error": "Only job postings can be published to Foundit."},
                status=status.HTTP_400_BAD_REQUEST
            )

        # 1. Parse and validate dry_run parameter strictly (Fix 1)
        # Default to True when omitted (safe by default)
        if 'dry_run' in request.data:
            raw_dry_run = request.data['dry_run']
            if type(raw_dry_run) is not bool:
                return Response(
                    {"success": False, "error": "Invalid dry_run parameter. Must be an explicit JSON boolean (true or false)."},
                    status=status.HTTP_400_BAD_REQUEST
                )
            dry_run = raw_dry_run
        else:
            dry_run = True

        # 2. Strict authorization requirements for live publishing (Fix 1)
        if dry_run is False:
            if 'confirm_live' not in request.data:
                return Response(
                    {"success": False, "error": "Live publication requires explicit 'confirm_live': true parameter."},
                    status=status.HTTP_400_BAD_REQUEST
                )
            raw_confirm = request.data['confirm_live']
            if type(raw_confirm) is not bool or raw_confirm is not True:
                return Response(
                    {"success": False, "error": "Invalid confirm_live parameter. Must be boolean true to authorize live publication."},
                    status=status.HTTP_400_BAD_REQUEST
                )

        from applications.integrations.foundit.mappers import FounditJobMapper
        from applications.integrations.foundit.client import FounditValidationError
        from applications.integrations.foundit.job_posting import FounditJobPostingService

        # Validate first
        try:
            FounditJobMapper.map_ats_job_to_foundit_payload(job)
        except FounditValidationError as e:
            return Response({
                "success": False,
                "status": "FAILED",
                "error": str(e)
            }, status=status.HTTP_400_BAD_REQUEST)

        if dry_run:
            return Response({
                "success": True,
                "dry_run": True,
                "status": "VALIDATED",
                "message": f"Job {job.id} passed validation for Foundit publication. Dry run completed without live API calls."
            }, status=status.HTTP_200_OK)

        posting = FounditJobPostingService.publish_job(job)
        if posting.status == 'PUBLISHED':
            return Response({
                "success": True,
                "status": posting.status,
                "folder_id": posting.external_job_id,
                "message": f"Job {job.id} successfully published to Foundit (folderId: {posting.external_job_id})."
            }, status=status.HTTP_200_OK)
        else:
            return Response({
                "success": False,
                "status": posting.status,
                "error": posting.error_message or "Failed to publish job to Foundit."
            }, status=status.HTTP_400_BAD_REQUEST)

    @action(detail=True, methods=['post'], url_path='sync-foundit')
    def sync_foundit(self, request, pk=None):
        from users.models import Role
        if request.user.role not in [Role.ADMIN, Role.TEAM_LEAD] and not request.user.is_superuser:
            from rest_framework.exceptions import PermissionDenied
            raise PermissionDenied("Only Administrators and Team Leads are authorized to synchronize job board applications.")

        job = self.get_object()
        if job.candidate_name:
            return Response(
                {"success": False, "error": "Only job postings can be synchronized with Foundit."},
                status=status.HTTP_400_BAD_REQUEST
            )

        posting = JobBoardPosting.objects.filter(
            job=job,
            job_board='Foundit',
            status='PUBLISHED'
        ).exclude(external_job_id='').first()

        if not posting:
            return Response(
                {
                    "success": False,
                    "error": f"Job {job.id} does not have an active published Foundit posting with an external folder ID."
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        # Check if live application synchronization is enabled in environment configuration
        from applications.integrations.foundit.constants import is_foundit_live_applications_enabled
        if not is_foundit_live_applications_enabled():
            return Response(
                {
                    "success": False,
                    "error": (
                        "Foundit live application retrieval is currently disabled in system configuration "
                        "(FOUNDIT_LIVE_APPLICATIONS_ENABLED=False). Enable live synchronization before "
                        "requesting on-demand retrieval."
                    ),
                    "code": "LIVE_SYNC_DISABLED",
                    "folder_id": posting.external_job_id,
                    "job_id": job.id,
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        # Check if synchronization for this folder is currently in progress
        from django.core.cache import cache
        from applications.integrations.foundit.candidate_ingestion import FounditApplicationSyncService
        folder_lock_key = FounditApplicationSyncService.get_folder_lock_key(posting.external_job_id)
        if cache.get(folder_lock_key):
            return Response(
                {
                    "success": False,
                    "error": f"Synchronization for folder {posting.external_job_id} is already in progress.",
                    "code": "FOLDER_SYNC_BUSY",
                    "folder_id": posting.external_job_id,
                    "job_id": job.id,
                },
                status=status.HTTP_409_CONFLICT
            )

        # Operator recovery support: allow explicit reset of checkpoint and consecutive failure counter
        reset_checkpoint = (
            request.data.get("reset_checkpoint") is True
            or str(request.query_params.get("reset_checkpoint", "")).lower() in ("true", "1")
        )

        app_since = None
        if reset_checkpoint:
            posting.last_synced_at = None
            posting.error_message = ""
            posting.save(update_fields=["last_synced_at", "error_message"])
            from django.core.cache import cache
            cache.delete(f"foundit_folder_consecutive_errors_{posting.external_job_id}")
        else:
            if posting.last_synced_at:
                import datetime
                from applications.integrations.foundit.candidate_ingestion import FounditApplicationSyncService
                overlap_time = posting.last_synced_at - datetime.timedelta(minutes=FounditApplicationSyncService.OVERLAP_WINDOW_MINUTES)
                app_since = FounditApplicationSyncService.format_applications_since(overlap_time)

        # Queue background task to fetch applications asynchronously
        from applications.integrations.foundit.tasks import sync_foundit_applications_task
        if app_since is not None:
            task = sync_foundit_applications_task.delay(posting.external_job_id, applications_since=app_since)
        else:
            task = sync_foundit_applications_task.delay(posting.external_job_id)
        task_id_str = getattr(task, 'id', None) or str(task)

        return Response(
            {
                "success": True,
                "status": "QUEUED",
                "task_id": task_id_str,
                "folder_id": posting.external_job_id,
                "job_id": job.id,
                "reset_checkpoint": reset_checkpoint,
                "message": (
                    f"Foundit full resync queued for job {job.id} (folderId: {posting.external_job_id})."
                    if reset_checkpoint else
                    f"Foundit application synchronization queued for job {job.id} (folderId: {posting.external_job_id})."
                )
            },
            status=status.HTTP_202_ACCEPTED
        )


class CareerPortalApplicantPagination(PageNumberPagination):
    """Pagination for career portal applicants — prevents unbounded list responses."""
    page_size = 100
    page_size_query_param = 'page_size'
    max_page_size = 200

    def get_paginated_response(self, data):
        return Response({
            'count': self.page.paginator.count,
            'results': data
        })

class CareerPortalApplicantViewSet(viewsets.ModelViewSet):
    serializer_class = CareerPortalApplicantSerializer
    permission_classes = [permissions.IsAuthenticated]
    pagination_class = CareerPortalApplicantPagination

    def get_queryset(self):
        from django.db.models import Q
        # Defer resume_embedding (VectorField 2048 floats = ~16 KB per row) — not needed in list responses.
        # Also defer job-level embedding fields to avoid loading large vectors unnecessarily.
        qs = CareerPortalApplicant.objects.select_related('job') \
        .defer(
            'resume_embedding',
            'job__ai_job_embedding', 'job__ai_job_embedding_nemotron',
            'job__ai_job_embedding_metadata', 'job__job_embedding'
        ) \
        .all().order_by('-created_at')

        job_ids_param = self.request.query_params.get('job_ids')
        job_id_param = self.request.query_params.get('job_id')
        if job_ids_param:
            clean_ids = [int(x.strip()) for x in job_ids_param.split(',') if x.strip().isdigit()]
            if clean_ids:
                qs = qs.filter(job_id__in=clean_ids)
        elif job_id_param:
            clean_ids = [int(x.strip()) for x in job_id_param.split(',') if x.strip().isdigit()]
            if len(clean_ids) == 1:
                qs = qs.filter(job_id=clean_ids[0])
            elif len(clean_ids) > 1:
                qs = qs.filter(job_id__in=clean_ids)

        source_param = self.request.query_params.get('source', '').strip().lower()
        q_career_portal = (
            Q(source__iexact='Company Career Portal') |
            Q(source__iexact='Career Portal') |
            Q(source__iexact='Portal')
        )

        if source_param == 'linkedin':
            qs = qs.filter(
                Q(source__iexact='LinkedIn') |
                Q(raw_profile_data__referral_source__iexact='LinkedIn')
            )
        elif source_param in ('portal', 'career_portal', 'company career portal'):
            qs = qs.filter(
                q_career_portal &
                ~Q(source='') &
                Q(source__isnull=False) &
                (Q(raw_profile_data__isnull=True) | ~Q(raw_profile_data__referral_source__iexact='LinkedIn')) &
                ~Q(source__iexact='LinkedIn') &
                ~Q(source__iexact='Foundit') &
                Q(foundit_application_id='')
            )
        elif source_param == 'foundit':
            qs = qs.filter(
                Q(source__iexact='Foundit') |
                ~Q(foundit_application_id='')
            )
        elif source_param == 'other':
            qs = qs.filter(
                ~q_career_portal &
                ~Q(source__iexact='LinkedIn') &
                ~Q(source__iexact='Foundit') &
                ~Q(source__iexact='Unknown') &
                ~Q(source='') &
                Q(source__isnull=False) &
                Q(foundit_application_id='') &
                (Q(raw_profile_data__isnull=True) | ~Q(raw_profile_data__referral_source__iexact='LinkedIn'))
            )
        elif source_param == 'unknown':
            qs = qs.filter(
                (Q(source='') | Q(source__isnull=True) | Q(source__iexact='Unknown')) &
                ~Q(source__iexact='LinkedIn') &
                ~Q(source__iexact='Foundit') &
                Q(foundit_application_id='') &
                (Q(raw_profile_data__isnull=True) | ~Q(raw_profile_data__referral_source__iexact='LinkedIn'))
            )
        elif source_param:
            qs = qs.filter(source__iexact=self.request.query_params.get('source').strip())

        search = self.request.query_params.get('search')
        if search:
            qs = qs.filter(
                Q(first_name__icontains=search) |
                Q(last_name__icontains=search) |
                Q(email__icontains=search) |
                Q(mobile_number__icontains=search)
            )
        return qs

    def create(self, request, *args, **kwargs):
        if 'status' in request.data:
            enforce_restricted_status_permission(
                request.user,
                request.data.get('status'),
                current_status=None,
            )
        return super().create(request, *args, **kwargs)

    def partial_update(self, request, *args, **kwargs):
        instance = self.get_object()
        status_val = request.data.get('status')
        if status_val:
            enforce_restricted_status_permission(
                request.user,
                status_val,
                current_status=instance.status,
            )
            instance.status = status_val
            user_display = getattr(request.user, 'full_name', None) or getattr(request.user, 'email', None) or 'System'
            instance.modified_by = user_display
            instance.save()
        return super().partial_update(request, *args, **kwargs)

    def update(self, request, *args, **kwargs):
        instance = self.get_object()
        status_val = request.data.get('status')
        if status_val:
            enforce_restricted_status_permission(
                request.user,
                status_val,
                current_status=instance.status,
            )
            instance.status = status_val
            user_display = getattr(request.user, 'full_name', None) or getattr(request.user, 'email', None) or 'System'
            instance.modified_by = user_display
            instance.save()
        return super().update(request, *args, **kwargs)

    def destroy(self, request, *args, **kwargs):
        from users.models import Role
        if not (request.user.role == Role.ADMIN or request.user.is_superuser):
            from rest_framework.exceptions import PermissionDenied
            raise PermissionDenied("Only administrators can delete career portal applicants.")
        return super().destroy(request, *args, **kwargs)

    @action(detail=True, methods=['post', 'patch'], url_path='update-status')
    def update_status(self, request, pk=None):
        applicant = self.get_object()
        new_status = request.data.get('status')
        if not new_status:
            return Response({'error': 'Status is required'}, status=status.HTTP_400_BAD_REQUEST)
        enforce_restricted_status_permission(
            request.user,
            new_status,
            current_status=applicant.status,
        )
        applicant.status = new_status
        user_display = getattr(request.user, 'full_name', None) or getattr(request.user, 'email', None) or 'System'
        applicant.modified_by = user_display
        applicant.save()
        return Response(self.get_serializer(applicant).data)

    @action(detail=True, methods=['post'], url_path='import')
    def import_applicant(self, request, pk=None):
        applicant = self.get_object()

        if applicant.is_imported:
            return Response(
                {"error": "Candidate already imported into ATS."},
                status=status.HTTP_400_BAD_REQUEST
            )

        job = applicant.job
        full_name = f"{applicant.first_name} {applicant.last_name}".strip()

        # Extract parent job details from remarks
        def extract_remark(field_name):
            import re
            match = re.search(field_name + r':\s*(.*)', job.remarks or '')
            return match.group(1).strip() if match else ''

        job_code = extract_remark('Job Code')
        if not job_code or 'Auto Generated' in job_code:
            job_code = f"PPW - {job.id:04d}"

        # Resume filename
        resume_url = applicant.resume or ''
        filename = resume_url.split('/')[-1] if '/' in resume_url else (resume_url or 'Resume.pdf')

        formatted_remarks = f"""[Job Details]
Job Code: {job_code}
Client Bill Rate: {extract_remark('Client Bill Rate')}
Pay Rate: {extract_remark('Pay Rate')}
Start Date: {extract_remark('Start Date')}
End Date: {extract_remark('End Date')}
Location: {extract_remark('Location') or f"{job.city}, {job.state}"}
Job Status: Active
Job Type: {extract_remark('Job Type')}
Client Job ID: {extract_remark('Client Job ID')}
Required Documents: {extract_remark('Required Documents')}
Address: {extract_remark('Address')}
Work Mode: {extract_remark('Work Mode')}
Employee Type: {extract_remark('Employee Type')}
Zip Code: {extract_remark('Zip Code')}

[Skills & Candidate Info]
Qualification: {applicant.qualification}
Years of Experience: {applicant.years_of_experience}
Expected Pay: {applicant.expected_pay}
Primary Skills: {applicant.primary_skills}
Current CTC: {applicant.current_ctc}
Current Company: {applicant.current_company}
Accepted Terms: True

[Document Attachment]
Source Option: Career Portal
FileName: {filename}
Resume Link: {resume_url}"""

        recruiter_name = job.recruiter or (job.assigned_employee.full_name if job.assigned_employee else '')

        # Preserve original source on imported ATS application
        ats_source = applicant.source or 'Company Career Portal'
        if applicant.raw_profile_data and isinstance(applicant.raw_profile_data, dict):
            ref = str(applicant.raw_profile_data.get('referral_source') or '').strip()
            if ref.lower() == 'linkedin':
                ats_source = 'LinkedIn'

        # Reuse existing ATS Application creation logic
        ats_app = Application.objects.create(
            candidate_name=full_name,
            candidate_email=applicant.email,
            candidate_phone=applicant.mobile_number,
            alternate_mobile_number=applicant.alternate_mobile_number,
            city=applicant.city,
            state=applicant.state,
            client_name=job.client_name,
            position=job.position,
            technology=job.technology,
            experience=applicant.years_of_experience,
            assigned_employee=job.assigned_employee,
            recruiter=recruiter_name,
            status='New',
            source=ats_source,
            remarks=formatted_remarks
        )

        # Mark CareerPortalApplicant as imported
        applicant.is_imported = True
        applicant.imported_at = timezone.now()
        applicant.imported_by = getattr(request.user, 'full_name', '') or getattr(request.user, 'email', '')
        applicant.imported_application = ats_app
        applicant.save()

        return Response({
            "success": True,
            "message": "Candidate imported into ATS successfully.",
            "application_id": ats_app.id
        }, status=status.HTTP_200_OK)

    @action(detail=False, methods=['get'], url_path='counts')
    def applicant_counts(self, request):
        """
        Return aggregated candidate counts across all sources for given job_ids.
        Used by JobPostings row badges to show accurate source and total counts.
        """
        from django.db.models import Count, Q
        job_ids_param = request.query_params.get('job_ids') or request.query_params.get('job_id')
        if not job_ids_param:
            return Response({'error': 'job_ids or job_id query parameter is required'}, status=status.HTTP_400_BAD_REQUEST)

        clean_ids = [int(x.strip()) for x in job_ids_param.split(',') if x.strip().isdigit()]
        if not clean_ids:
            return Response({'error': 'Invalid job IDs'}, status=status.HTTP_400_BAD_REQUEST)

        # 1. External applicants (CareerPortalApplicant)
        base_ext = CareerPortalApplicant.objects.filter(job_id__in=clean_ids)

        linkedin_count = base_ext.filter(
            Q(source__iexact='LinkedIn') |
            Q(raw_profile_data__referral_source__iexact='LinkedIn')
        ).count()

        foundit_count = base_ext.filter(
            Q(source__iexact='Foundit') |
            ~Q(foundit_application_id='')
        ).count()

        portal_count = base_ext.filter(
            (Q(source__iexact='Company Career Portal') | Q(source='')) &
            (Q(raw_profile_data__isnull=True) | ~Q(raw_profile_data__referral_source__iexact='LinkedIn')) &
            ~Q(source__iexact='LinkedIn') &
            ~Q(source__iexact='Foundit') &
            Q(foundit_application_id='')
        ).count()

        other_count = base_ext.filter(
            ~Q(source__iexact='Company Career Portal') &
            ~Q(source__iexact='LinkedIn') &
            ~Q(source__iexact='Foundit') &
            Q(foundit_application_id='') &
            (Q(raw_profile_data__isnull=True) | ~Q(raw_profile_data__referral_source__iexact='LinkedIn'))
        ).count()

        return Response({
            'career_portal_count': portal_count,
            'linkedin_count': linkedin_count,
            'foundit_count': foundit_count,
            'other_count': other_count,
            'total_external_count': portal_count + linkedin_count + foundit_count + other_count
        })



extract_job_code_fast = ApplicationViewSet.extract_job_code_fast

