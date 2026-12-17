from collections import defaultdict
import datetime
import html
import logging
import re
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from celery import shared_task
from django.conf import settings
from django.core.mail import send_mail
from django.utils import timezone

logger = logging.getLogger(__name__)

try:
    IST = ZoneInfo('Asia/Kolkata')
except ZoneInfoNotFoundError:
    IST = datetime.timezone(datetime.timedelta(hours=5, minutes=30), name='IST')

STATUS_NOTE_PREFIX = 'Status updated to '

# Ensure integration and AI tasks are discovered by Celery worker
import applications.integrations.foundit.tasks  # noqa: F401
import applications.ai.tasks  # noqa: F401

@shared_task
def auto_close_expired_jobs():
    """
    Daily Celery Beat task: Automatically close any job posting created before today,
    or whose Start Date has passed.
    Runs every day at midnight (00:05 server time).
    """
    from applications.models import Application

    today = timezone.now().date()
    closed_count = 0

    try:
        # Fetch active job postings (candidate_name='' denotes a Job Posting record)
        active_jobs = Application.objects.filter(
            candidate_name=''
        ).exclude(status='Closed')

        for job in active_jobs:
            remarks = job.remarks or ''
            should_close = False

            # Check 1: Created on a previous date
            if job.created_at and job.created_at.date() < today:
                should_close = True

            # Check 2: Start Date in remarks has passed
            match = re.search(
                r'Start Date:\s*(\d{4}-\d{2}-\d{2})',
                remarks,
                re.IGNORECASE
            )
            if match:
                try:
                    start_date = datetime.date.fromisoformat(match.group(1).strip())
                    if today > start_date:
                        should_close = True
                except ValueError:
                    pass

            if should_close:
                if re.search(r'Job Status:\s*Active', remarks, re.IGNORECASE):
                    new_remarks = re.sub(
                        r'(Job Status:\s*)Active',
                        r'\1Closed',
                        remarks,
                        flags=re.IGNORECASE
                    )
                    job.remarks = new_remarks
                
                job.status = 'Closed'
                job.save(update_fields=['remarks', 'status'])
                closed_count += 1
                logger.info(f"[AUTO-CLOSE] Closed job ID={job.id}, Position={job.position}")

        logger.info(f"[AUTO-CLOSE] Daily job auto-close complete. {closed_count} job(s) closed.")
    except Exception as e:
        logger.error(f"[AUTO-CLOSE] Error during daily job auto-close: {e}")

    return closed_count


def get_previous_three_working_days_ist(reference_time=None):
    """
    Return the sorted list of the previous three completed Mon-Fri working days
    in IST relative to reference_time (or now), excluding today and weekends.

    Example: On Wednesday 16 Dec 2026 at 10:00 IST, returns
    [2026-12-11, 2026-12-14, 2026-12-15] (excluding Sat 12 Dec, Sun 13 Dec, and today 16 Dec).
    """
    now_dt = reference_time or timezone.now()
    if timezone.is_naive(now_dt):
        now_dt = timezone.make_aware(now_dt, datetime.timezone.utc)
    today_ist = now_dt.astimezone(IST).date()

    working_days = []
    days_back = 1
    while len(working_days) < 3:
        candidate_day = today_ist - datetime.timedelta(days=days_back)
        if candidate_day.weekday() < 5:
            working_days.append(candidate_day)
        days_back += 1

    working_days.sort()
    return working_days


def format_ist_working_day_range(working_days):
    """
    Format a sorted sequence of working-day dates into a concise range label
    using an en dash, e.g. '11–15 Dec 2026' or '27 Nov–1 Dec 2026'.
    """
    start_date = working_days[0]
    end_date = working_days[-1]
    if start_date == end_date:
        return f"{start_date.day} {start_date.strftime('%b %Y')}"
    if start_date.year == end_date.year and start_date.month == end_date.month:
        return f"{start_date.day}\u2013{end_date.day} {end_date.strftime('%b %Y')}"
    if start_date.year == end_date.year:
        return f"{start_date.day} {start_date.strftime('%b')}\u2013{end_date.day} {end_date.strftime('%b %Y')}"
    return f"{start_date.day} {start_date.strftime('%b %Y')}\u2013{end_date.day} {end_date.strftime('%b %Y')}"


def _extract_status_from_note_content(content):
    """Extract normalized status name from a 'Status updated to <status>' note."""
    text = (content or '').strip()
    if not text.lower().startswith(STATUS_NOTE_PREFIX.lower()):
        return ''
    after_prefix = text[len(STATUS_NOTE_PREFIX):]
    return after_prefix.split('.', 1)[0].split('\n', 1)[0].strip().lower()


def get_latest_status_transition_timestamps(app_status_map):
    """
    Return {application_id: aware_datetime} for the most recent recorded
    'Status updated to <current status>' transition Note matching each
    application's current status.

    Records without a reliable recorded transition Note into their current
    status (missing note or null created_at) are omitted rather than falling back
    to Application.updated_at or Application.created_at, ensuring later edits
    cannot shift transition dates.
    """
    from applications.models import Note

    if not app_status_map:
        return {}

    latest_transitions = {}
    notes_qs = (
        Note.objects.filter(
            application_id__in=app_status_map.keys(),
            content__istartswith=STATUS_NOTE_PREFIX,
        )
        .values_list('application_id', 'content', 'created_at', 'id')
        .order_by('created_at', 'id')
    )
    for app_id, content, created_at, _note_id in notes_qs:
        if created_at is None:
            continue
        expected_status = (app_status_map.get(app_id) or '').strip().lower()
        if expected_status and _extract_status_from_note_content(content) == expected_status:
            ts = created_at
            if timezone.is_naive(ts):
                ts = timezone.make_aware(ts, datetime.timezone.utc)
            latest_transitions[app_id] = ts
    return latest_transitions


ALLOWED_REMINDER_LEAD_ROLES = ('TEAM_LEAD', 'SUB_LEAD')


def _is_eligible_reminder_lead(lead):
    """Return True only when lead is an active TEAM_LEAD or SUB_LEAD with a non-blank email."""
    if lead is None or not getattr(lead, 'is_active', False):
        return False
    email = (getattr(lead, 'email', '') or '').strip()
    if not email:
        return False
    return getattr(lead, 'role', None) in ALLOWED_REMINDER_LEAD_ROLES


def audit_reminder_recipients():
    """
    Read-only audit of configured Team -> lead mappings for the daily reminder.
    Returns counts and normalized recipient emails mapped to team names only.
    """
    from teams.models import Team

    valid_association_count = 0
    invalid_team_count = 0
    recipients = defaultdict(list)

    for team in Team.objects.select_related('team_lead').order_by('name', 'id'):
        lead = team.team_lead
        if _is_eligible_reminder_lead(lead):
            valid_association_count += 1
            recipients[lead.email.strip().lower()].append(team.name)
        else:
            invalid_team_count += 1

    sorted_recipients = {
        email: recipients[email]
        for email in sorted(recipients)
    }
    return {
        'valid_association_count': valid_association_count,
        'distinct_recipient_count': len(sorted_recipients),
        'invalid_team_count': invalid_team_count,
        'recipients': sorted_recipients,
    }


def build_team_lead_submitted_reminder_summaries(reference_time=None):
    """
    Compute per-lead non-zero (team, status) summary rows for internal ATS
    applications currently in any of the covered ApplicationStatus values whose
    latest recorded transition into that current status occurred on one of the
    previous three completed Mon-Fri working days in IST.
    """
    from applications.models import Application, ApplicationStatus
    from teams.models import Team

    working_days = get_previous_three_working_days_ist(reference_time=reference_time)
    working_days_set = set(working_days)
    date_range_label = format_ist_working_day_range(working_days)
    # Cover all canonical ApplicationStatus values in consistent display order,
    # including the eight screening and L1/L2 statuses.
    status_order = list(ApplicationStatus.values)

    teams = list(
        Team.objects.select_related('team_lead')
        .filter(
            team_lead__isnull=False,
            team_lead__is_active=True,
            team_lead__role__in=ALLOWED_REMINDER_LEAD_ROLES,
        )
        .exclude(team_lead__email='')
        .order_by('name', 'id')
    )
    teams = [team for team in teams if _is_eligible_reminder_lead(team.team_lead)]
    if not teams:
        return []

    team_ids = [team.id for team in teams]
    candidate_rows = []
    app_status_map = {}
    for app_id, candidate_name, app_status, team_id in (
        Application.objects.exclude(candidate_name='')
        .filter(
            status__in=status_order,
            assigned_employee__teams__in=team_ids,
        )
        .values_list('id', 'candidate_name', 'status', 'assigned_employee__teams__id')
        .distinct()
    ):
        if not (candidate_name or '').strip() or not app_status:
            continue
        candidate_rows.append((app_id, app_status, team_id))
        app_status_map[app_id] = app_status

    if not candidate_rows:
        return []

    latest_transitions = get_latest_status_transition_timestamps(app_status_map)
    qualifying_app_ids = {
        app_id
        for app_id, transitioned_at in latest_transitions.items()
        if transitioned_at.astimezone(IST).date() in working_days_set
    }
    if not qualifying_app_ids:
        return []

    team_status_app_ids = defaultdict(set)
    for app_id, app_status, team_id in candidate_rows:
        if app_id in qualifying_app_ids:
            team_status_app_ids[(team_id, app_status)].add(app_id)

    leads_by_key = {}
    for team in teams:
        lead = team.team_lead
        if not _is_eligible_reminder_lead(lead):
            continue

        team_status_rows = []
        for app_status in status_order:
            count = len(team_status_app_ids.get((team.id, app_status), ()))
            if count > 0:
                team_status_rows.append((team.name, app_status, count))
        if not team_status_rows:
            continue

        lead_key = lead.email.strip().lower()
        if lead_key not in leads_by_key:
            leads_by_key[lead_key] = {
                'lead': lead,
                'lead_email': lead_key,
                'date_range': date_range_label,
                'rows': [],
            }
        leads_by_key[lead_key]['rows'].extend(team_status_rows)

    return [leads_by_key[key] for key in sorted(leads_by_key)]


def format_team_lead_submitted_reminder_email(status_rows, date_range):
    """
    Format an Outlook-friendly four-column HTML table email and readable
    plain-text fallback containing team name, applicant status, count, and date range.
    """
    subject = 'Daily Reminder: Applicant Status Summary - People Prime ATS'

    plain_blocks = [
        '\n'.join([
            f'Team Name: {team_name}',
            f'Applicant Status: {app_status}',
            f'Number of Applicants: {count}',
            f'Date Range: {date_range}',
        ])
        for team_name, app_status, count in status_rows
    ]
    text_body = (
        'Applicants from the previous three completed working days (IST) still in their recorded status:\n\n'
        + '\n\n'.join(plain_blocks)
    )

    escaped_range = html.escape(date_range)
    table_rows = []
    for idx, (team_name, app_status, count) in enumerate(status_rows):
        row_bg = '#ffffff' if idx % 2 == 0 else '#f8fafc'
        escaped_team = html.escape(team_name)
        escaped_status = html.escape(app_status)
        table_rows.append(
            f'<tr bgcolor="{row_bg}" style="background-color: {row_bg};">'
            f'<td align="left" valign="middle" style="border: 1px solid #d1d5db; padding: 10px 12px; font-family: Arial, Helvetica, sans-serif; font-size: 14px; color: #111827; text-align: left;">{escaped_team}</td>'
            f'<td align="left" valign="middle" style="border: 1px solid #d1d5db; padding: 10px 12px; font-family: Arial, Helvetica, sans-serif; font-size: 14px; color: #111827; text-align: left;">{escaped_status}</td>'
            f'<td align="center" valign="middle" style="border: 1px solid #d1d5db; padding: 10px 12px; font-family: Arial, Helvetica, sans-serif; font-size: 14px; font-weight: 700; color: #111827; text-align: center;"><strong style="font-weight: 700;">{count}</strong></td>'
            f'<td align="left" valign="middle" style="border: 1px solid #d1d5db; padding: 10px 12px; font-family: Arial, Helvetica, sans-serif; font-size: 14px; color: #374151; text-align: left; white-space: nowrap;">{escaped_range}</td>'
            '</tr>'
        )

    html_body = (
        '<!DOCTYPE html>'
        '<html>'
        '<body style="margin: 0; padding: 0; background-color: #ffffff;">'
        '<table role="presentation" cellpadding="0" cellspacing="0" border="0" width="100%" bgcolor="#ffffff" style="background-color: #ffffff;">'
        '<tr>'
        '<td align="left" style="padding: 16px; font-family: Arial, Helvetica, sans-serif; font-size: 14px; line-height: 1.5; color: #1f2937;">'
        '<p style="margin: 0 0 14px 0; font-family: Arial, Helvetica, sans-serif; font-size: 14px; color: #1f2937;">'
        'Applicants from the previous three completed working days (IST) still in their recorded status:'
        '</p>'
        '<table cellpadding="0" cellspacing="0" border="1" bordercolor="#d1d5db" style="border-collapse: collapse; mso-table-lspace: 0pt; mso-table-rspace: 0pt; width: 100%; max-width: 720px; border: 1px solid #d1d5db;">'
        '<thead>'
        '<tr bgcolor="#0062AD" style="background-color: #0062AD; color: #ffffff;">'
        '<th align="left" valign="middle" bgcolor="#0062AD" style="border: 1px solid #d1d5db; padding: 10px 12px; font-family: Arial, Helvetica, sans-serif; font-size: 13px; font-weight: 700; color: #ffffff; background-color: #0062AD; text-align: left;">Team Name</th>'
        '<th align="left" valign="middle" bgcolor="#0062AD" style="border: 1px solid #d1d5db; padding: 10px 12px; font-family: Arial, Helvetica, sans-serif; font-size: 13px; font-weight: 700; color: #ffffff; background-color: #0062AD; text-align: left;">Applicant Status</th>'
        '<th align="center" valign="middle" bgcolor="#0062AD" style="border: 1px solid #d1d5db; padding: 10px 12px; font-family: Arial, Helvetica, sans-serif; font-size: 13px; font-weight: 700; color: #ffffff; background-color: #0062AD; text-align: center;">Number of Applicants</th>'
        '<th align="left" valign="middle" bgcolor="#0062AD" style="border: 1px solid #d1d5db; padding: 10px 12px; font-family: Arial, Helvetica, sans-serif; font-size: 13px; font-weight: 700; color: #ffffff; background-color: #0062AD; text-align: left;">Date Range</th>'
        '</tr>'
        '</thead>'
        '<tbody>'
        + ''.join(table_rows) +
        '</tbody>'
        '</table>'
        '</td>'
        '</tr>'
        '</table>'
        '</body>'
        '</html>'
    )
    return subject, text_body, html_body


@shared_task
def send_team_lead_submitted_reminder_task(reference_time=None):
    """
    Daily Celery Beat task (10:00 AM IST / 04:30 UTC): Email active Team Leads
    daily applicant status summary counts from the prior 3 IST working days.
    """
    summaries = build_team_lead_submitted_reminder_summaries(reference_time=reference_time)
    emails_sent = 0
    emails_failed = 0
    teams_reported = 0
    rows_reported = 0

    for summary in summaries:
        lead = summary.get('lead')
        recipient_email = (summary.get('lead_email') or '').strip().lower()
        if lead is None and recipient_email:
            from users.models import User

            lead = User.objects.filter(email__iexact=recipient_email).first()
        if not _is_eligible_reminder_lead(lead):
            logger.warning(
                f"[TEAM-LEAD-REMINDER] Skipping ineligible recipient: {recipient_email or '<blank>'}"
            )
            continue

        recipient_email = lead.email.strip().lower()
        rows = summary['rows']
        subject, text_body, html_body = format_team_lead_submitted_reminder_email(
            rows,
            summary['date_range'],
        )
        try:
            sent = send_mail(
                subject,
                text_body,
                settings.DEFAULT_FROM_EMAIL,
                [recipient_email],
                fail_silently=False,
                html_message=html_body,
            )
            if sent:
                emails_sent += 1
                teams_reported += len({team_name for team_name, _status, _count in rows})
                rows_reported += len(rows)
            else:
                emails_failed += 1
                logger.warning(f"[TEAM-LEAD-REMINDER] Email returned 0 sent for {recipient_email}")
        except Exception as exc:
            emails_failed += 1
            logger.warning(
                f"[TEAM-LEAD-REMINDER] Failed to send reminder to {recipient_email}: {exc.__class__.__name__}"
            )

    logger.info(
        f"[TEAM-LEAD-REMINDER] Complete. sent={emails_sent}, failed={emails_failed}, teams={teams_reported}, rows={rows_reported}"
    )
    return {
        'emails_sent': emails_sent,
        'emails_failed': emails_failed,
        'teams_reported': teams_reported,
        'rows_reported': rows_reported,
    }

