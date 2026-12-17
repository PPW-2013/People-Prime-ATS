import type { ApplicationStatus, UserRole } from '../types';

// Helper function to return visible applicant statuses based on the application's progression
export const getVisibleApplicantStatuses = (currentStatus?: string): ApplicationStatus[] => {
  const normCurrent = currentStatus?.trim() || '';

  // Initial statuses visible for all candidates
  const initialStatuses: ApplicationStatus[] = [
    'New',
    'Submitted',
    'Under Review',
    'Interview Scheduled',
    'Interview Completed',
    'On Hold',
    'Offer Sent',
    'Selected',
    'Rejected'
  ];

  // Final statuses unlocked only after reaching "Offer Sent" or if already in a final state
  const finalStatuses: ApplicationStatus[] = [
    'Offer Accepted',
    'Offer Rejected',
    'Closed',
    'Placed'
  ];

  const hasReachedOfferSent = 
    normCurrent === 'Offer Sent' ||
    normCurrent === 'Offer Accepted' ||
    normCurrent === 'Offer Rejected' ||
    normCurrent === 'Closed' ||
    normCurrent === 'Placed';

  if (hasReachedOfferSent) {
    return [...initialStatuses, ...finalStatuses];
  }

  // If the record currently possesses a final status (safety fallback), include it so it displays correctly
  if (finalStatuses.includes(normCurrent as ApplicationStatus) && !initialStatuses.includes(normCurrent as ApplicationStatus)) {
    return [...initialStatuses, normCurrent as ApplicationStatus];
  }

  return initialStatuses;
};

// Extra screening and L1/L2 stage statuses restricted to the Applicants page Change Status dropdown
export const APPLICANTS_ONLY_CHANGE_STATUS_OPTIONS: ApplicationStatus[] = [
  'Screen reject',
  'Candidate drop',
  'L1 scheduled',
  'L1 selected',
  'L1 rejected',
  'L2 scheduled',
  'L2 selected',
  'L2 rejected'
];

export const LEAD_ONLY_STATUS_ROLES: ReadonlyArray<UserRole> = ['TEAM_LEAD', 'SUB_LEAD'];

export const canAssignRestrictedApplicantStatuses = (userRole?: UserRole | string | null): boolean =>
  userRole === 'TEAM_LEAD' || userRole === 'SUB_LEAD';

// Page-specific options for Applicants.tsx Change Status dialog; restricted 8 options are exposed only to TEAM_LEAD and SUB_LEAD
export const getApplicantsChangeStatusOptions = (
  currentStatus?: string,
  userRole?: UserRole | string | null
): ApplicationStatus[] => {
  const baseStatuses = getVisibleApplicantStatuses(currentStatus);
  if (!canAssignRestrictedApplicantStatuses(userRole)) {
    return baseStatuses;
  }

  const seen = new Set<ApplicationStatus>(baseStatuses);
  const combined = [...baseStatuses];
  for (const statusOption of APPLICANTS_ONLY_CHANGE_STATUS_OPTIONS) {
    if (!seen.has(statusOption)) {
      seen.add(statusOption);
      combined.push(statusOption);
    }
  }
  return combined;
};

export const APPLICANTS_PAGE_STATUS_LABELS: Readonly<Record<string, string>> = {
  'Submitted': 'Submitted to Client',
  'Selected': 'Final Select',
};

// Display-only mapping for the Applicants page; stored status values and API payloads remain unchanged
export const getApplicantsPageStatusLabel = (status?: string | null): string => {
  if (!status) return '';
  return APPLICANTS_PAGE_STATUS_LABELS[status] ?? status;
};
