import React, { useState, useEffect } from 'react';
import { formatDateDDMMYYYY } from '../utils/formatters';
import { useLocation, useNavigate } from 'react-router-dom';
import { useTheme } from '@mui/material/styles';
import {
  Box,
  Card,
  Typography,
  Button,
  TextField,
  Grid,
  FormControl,
  InputLabel,
  Select,
  MenuItem,
  Chip,
  IconButton,
  Drawer,
  Divider,
  Paper,
  Avatar,
  Alert,
  CircularProgress,
  Dialog,
  DialogTitle,
  DialogContent,
  DialogContentText,
  DialogActions,
  TablePagination
} from '@mui/material';
import {
  Search,
  Download,
  X,
  BookOpen,
  Check,
  MessageSquare,
  Building,
  RefreshCw,
  Trash2
} from 'lucide-react';
import { useAppDispatch, useAppSelector } from '../redux/store';
import { changeApplicationStatus, addApplicationNote, addApplication, updateApplication, setApplications, deleteApplication } from '../redux/applicationsSlice';
import { api } from '../services/api';
import { DashboardCalendar, todayStr } from './dashboards/DashboardCalendar';
import { Application, ApplicationStatus, CareerPortalApplicant } from '../types';
import { getVisibleApplicantStatuses } from '../utils/statusVisibility';
import { ExpandableSkills } from '../components/ExpandableSkills';

const getRemarkField = (remarks: string | undefined | null, fieldName: string): string => {
  if (!remarks) return 'N/A';
  // Use [ \t]* instead of \s* to prevent matching across newlines when value is missing
  const match = remarks.match(new RegExp(`^${fieldName}:[ \\t]*(.+)`, 'm'));
  const value = match ? match[1].trim() : 'N/A';
  const cleanVal = value && value !== '' ? value : 'N/A';
  if (fieldName === 'Job Code' && cleanVal !== 'N/A') {
    if (!cleanVal.toUpperCase().startsWith('PPW')) {
      return 'N/A';
    }
  }
  return cleanVal;
};

export const isLinkedInApplicant = (pa: CareerPortalApplicant): boolean => {
  const canon = (pa.canonical_source || '').trim().toLowerCase();
  if (canon === 'linkedin') return true;
  const src = (pa.source || '').trim().toLowerCase();
  const ref = (pa.referral_source || '').trim().toLowerCase();
  return src === 'linkedin' || ref === 'linkedin';
};

export const isFounditApplicant = (pa: CareerPortalApplicant): boolean => {
  const canon = (pa.canonical_source || '').trim().toLowerCase();
  if (canon === 'foundit') return true;
  return (pa.source || '').trim().toLowerCase() === 'foundit' || Boolean(pa.foundit_application_id);
};

export const isCareerPortalApplicant = (pa: CareerPortalApplicant): boolean => {
  const canon = (pa.canonical_source || '').trim().toLowerCase();
  if (canon === 'company career portal') return true;
  if (isFounditApplicant(pa) || isLinkedInApplicant(pa)) return false;
  const src = (pa.source || '').trim().toLowerCase();
  return src === 'company career portal' || src === 'career portal' || src === 'portal' || src === '';
};

export const isOtherApplicant = (pa: CareerPortalApplicant): boolean => {
  return !isFounditApplicant(pa) && !isLinkedInApplicant(pa) && !isCareerPortalApplicant(pa);
};

export const JobPostings: React.FC = () => {
  const dispatch = useAppDispatch();
  const theme = useTheme();
  const location = useLocation();
  const navigate = useNavigate();

  const { user: currentUser } = useAppSelector(state => state.auth);
  const { applications, notes } = useAppSelector(state => state.applications);
  const { users } = useAppSelector(state => state.users);

  const [loading, setLoading] = useState(true);

  // Filter & Search states
  const [searchTerm, setSearchTerm] = useState('');
  const [debouncedSearchTerm, setDebouncedSearchTerm] = useState('');

  useEffect(() => {
    const handler = setTimeout(() => {
      setDebouncedSearchTerm(searchTerm);
    }, 300);
    return () => clearTimeout(handler);
  }, [searchTerm]);

  const [statusFilter, setStatusFilter] = useState<string>('ALL');
  const [selectedTeamId, setSelectedTeamId] = useState('ALL');
  const [startDate, setStartDate] = useState(() => localStorage.getItem(`job_postings_start_date_${currentUser?.email}`) || todayStr());
  const [endDate, setEndDate] = useState(() => localStorage.getItem(`job_postings_end_date_${currentUser?.email}`) || todayStr());

  // Career Portal Applicants states
  const [portalApplicants, setPortalApplicants] = useState<CareerPortalApplicant[]>([]);
  const [portalApplicantsPage, setPortalApplicantsPage] = useState<number>(1);
  const [portalApplicantsPageSize] = useState<number>(100);
  const [applicantTypeFilter, setApplicantTypeFilter] = useState<'ALL' | 'ATS' | 'PORTAL'>('ALL');
  const [portalSearchTerms, setPortalSearchTerms] = useState<Record<number, string>>({});
  const [expandedPortalSections, setExpandedPortalSections] = useState<Record<number, boolean>>({});
  const [linkedinSearchTerms, setLinkedinSearchTerms] = useState<Record<number, string>>({});
  const [expandedLinkedInSections, setExpandedLinkedInSections] = useState<Record<number, boolean>>({});
  const [founditSearchTerms, setFounditSearchTerms] = useState<Record<number, string>>({});
  const [expandedFounditSections, setExpandedFounditSections] = useState<Record<number, boolean>>({});
  const [founditApplicantsByJobId, setFounditApplicantsByJobId] = useState<Record<number, CareerPortalApplicant[]>>({});
  const [founditLoadingByJobKey, setFounditLoadingByJobKey] = useState<Record<string, boolean>>({});
  const [founditErrorsByJobKey, setFounditErrorsByJobKey] = useState<Record<string, string>>({});
  const [founditLoadedJobKeys, setFounditLoadedJobKeys] = useState<Record<string, boolean>>({});

  // Per-job Career Portal & LinkedIn applicants states
  const [careerPortalApplicantsByJobKey, setCareerPortalApplicantsByJobKey] = useState<Record<string, CareerPortalApplicant[]>>({});
  const [careerPortalCountByJobKey, setCareerPortalCountByJobKey] = useState<Record<string, number>>({});
  const [careerPortalPageByJobKey, setCareerPortalPageByJobKey] = useState<Record<string, number>>({});
  const [careerPortalPageSizeByJobKey, setCareerPortalPageSizeByJobKey] = useState<Record<string, number>>({});
  const [careerPortalLoadingByJobKey, setCareerPortalLoadingByJobKey] = useState<Record<string, boolean>>({});
  const [careerPortalErrorsByJobKey, setCareerPortalErrorsByJobKey] = useState<Record<string, string>>({});
  const [careerPortalLoadedJobKeys, setCareerPortalLoadedJobKeys] = useState<Record<string, boolean>>({});

  const [linkedinApplicantsByJobKey, setLinkedinApplicantsByJobKey] = useState<Record<string, CareerPortalApplicant[]>>({});
  const [linkedinCountByJobKey, setLinkedinCountByJobKey] = useState<Record<string, number>>({});
  const [linkedinPageByJobKey, setLinkedinPageByJobKey] = useState<Record<string, number>>({});
  const [linkedinPageSizeByJobKey, setLinkedinPageSizeByJobKey] = useState<Record<string, number>>({});
  const [linkedinLoadingByJobKey, setLinkedinLoadingByJobKey] = useState<Record<string, boolean>>({});
  const [linkedinErrorsByJobKey, setLinkedinErrorsByJobKey] = useState<Record<string, string>>({});
  const [linkedinLoadedJobKeys, setLinkedinLoadedJobKeys] = useState<Record<string, boolean>>({});

  const fetchCareerPortalApplicantsForJobs = async (
    jobIds: number[],
    jobKey: string,
    page: number = 1,
    pageSize: number = 50
  ) => {
    const uniqueJobIds = [...new Set(jobIds.map(Number).filter(Number.isFinite))];
    if (uniqueJobIds.length === 0) return;
    setCareerPortalLoadingByJobKey(prev => ({ ...prev, [jobKey]: true }));
    setCareerPortalErrorsByJobKey(prev => ({ ...prev, [jobKey]: '' }));
    try {
      const res = await api.get(
        `applications/career-portal-applicants/?job_ids=${uniqueJobIds.join(',')}&source=career_portal&page=${page}&page_size=${pageSize}`
      );
      const pageData = res.data?.results ?? res.data ?? [];
      const count = Number(res.data?.count ?? (Array.isArray(pageData) ? pageData.length : 0));
      setCareerPortalApplicantsByJobKey(prev => ({
        ...prev,
        [jobKey]: Array.isArray(pageData) ? pageData : []
      }));
      setCareerPortalCountByJobKey(prev => ({ ...prev, [jobKey]: count }));
      setCareerPortalPageByJobKey(prev => ({ ...prev, [jobKey]: page }));
      setCareerPortalPageSizeByJobKey(prev => ({ ...prev, [jobKey]: pageSize }));
      setCareerPortalLoadedJobKeys(prev => ({ ...prev, [jobKey]: true }));
    } catch (err: any) {
      console.error('Failed to fetch Career Portal applicants', err);
      setCareerPortalErrorsByJobKey(prev => ({
        ...prev,
        [jobKey]: err?.response?.data?.detail || err?.message || 'Failed to load Career Portal applicants.'
      }));
    } finally {
      setCareerPortalLoadingByJobKey(prev => ({ ...prev, [jobKey]: false }));
    }
  };

  const fetchLinkedInApplicantsForJobs = async (
    jobIds: number[],
    jobKey: string,
    page: number = 1,
    pageSize: number = 50
  ) => {
    const uniqueJobIds = [...new Set(jobIds.map(Number).filter(Number.isFinite))];
    if (uniqueJobIds.length === 0) return;
    setLinkedinLoadingByJobKey(prev => ({ ...prev, [jobKey]: true }));
    setLinkedinErrorsByJobKey(prev => ({ ...prev, [jobKey]: '' }));
    try {
      const res = await api.get(
        `applications/career-portal-applicants/?job_ids=${uniqueJobIds.join(',')}&source=linkedin&page=${page}&page_size=${pageSize}`
      );
      const pageData = res.data?.results ?? res.data ?? [];
      const count = Number(res.data?.count ?? (Array.isArray(pageData) ? pageData.length : 0));
      setLinkedinApplicantsByJobKey(prev => ({
        ...prev,
        [jobKey]: Array.isArray(pageData) ? pageData : []
      }));
      setLinkedinCountByJobKey(prev => ({ ...prev, [jobKey]: count }));
      setLinkedinPageByJobKey(prev => ({ ...prev, [jobKey]: page }));
      setLinkedinPageSizeByJobKey(prev => ({ ...prev, [jobKey]: pageSize }));
      setLinkedinLoadedJobKeys(prev => ({ ...prev, [jobKey]: true }));
    } catch (err: any) {
      console.error('Failed to fetch LinkedIn applicants', err);
      setLinkedinErrorsByJobKey(prev => ({
        ...prev,
        [jobKey]: err?.response?.data?.detail || err?.message || 'Failed to load LinkedIn applicants.'
      }));
    } finally {
      setLinkedinLoadingByJobKey(prev => ({ ...prev, [jobKey]: false }));
    }
  };

  const fetchFounditApplicantsForJobs = async (jobIds: number[], jobKey: string) => {
    const uniqueJobIds = [...new Set(jobIds.map(Number).filter(Number.isFinite))];
    setFounditLoadingByJobKey(prev => ({ ...prev, [jobKey]: true }));
    setFounditErrorsByJobKey(prev => ({ ...prev, [jobKey]: '' }));

    try {
      const results = await Promise.all(uniqueJobIds.map(async (jobId) => {
        const first = await api.get(
          `applications/career-portal-applicants/?job_id=${jobId}&source=foundit&page=1&page_size=200`
        );
        const firstPage = first.data?.results ?? first.data ?? [];
        const applicants: CareerPortalApplicant[] = Array.isArray(firstPage) ? firstPage : [];
        const count = Number(first.data?.count ?? applicants.length);
        const totalPages = Math.max(1, Math.ceil(count / 200));

        for (let page = 2; page <= totalPages; page++) {
          const res = await api.get(
            `applications/career-portal-applicants/?job_id=${jobId}&source=foundit&page=${page}&page_size=200`
          );
          const pageData = res.data?.results ?? res.data ?? [];
          if (Array.isArray(pageData)) applicants.push(...pageData);
        }

        return [jobId, applicants.filter(isFounditApplicant)] as const;
      }));

      setFounditApplicantsByJobId(prev => {
        const next = { ...prev };
        for (const [jobId, applicants] of results) next[jobId] = applicants;
        return next;
      });
      setFounditLoadedJobKeys(prev => ({ ...prev, [jobKey]: true }));
    } catch (err: any) {
      console.error('Failed to fetch Foundit applicants', err);
      setFounditErrorsByJobKey(prev => ({
        ...prev,
        [jobKey]: err?.response?.data?.detail || err?.message || 'Failed to load Foundit applicants.'
      }));
    } finally {
      setFounditLoadingByJobKey(prev => ({ ...prev, [jobKey]: false }));
    }
  };

  const fetchPortalApplicants = async (pageToFetch = portalApplicantsPage, pageSize = portalApplicantsPageSize) => {
    try {
      const res = await api.get(`applications/career-portal-applicants/?page=${pageToFetch}&page_size=${pageSize}`);
      const pageData = res.data?.results ?? res.data ?? [];
      setPortalApplicants(Array.isArray(pageData) ? pageData : []);
    } catch (err) {
      console.error("Failed to fetch career portal applicants", err);
    }
  };

  useEffect(() => {
    fetchPortalApplicants(portalApplicantsPage, portalApplicantsPageSize);
  }, [portalApplicantsPage, portalApplicantsPageSize]);

  // @ts-ignore
  const _handleImportPortalApplicant = async (portalApplicantId: number) => {
    try {
      await api.post(`applications/career-portal-applicants/${portalApplicantId}/import/`);
      const appsRes = await api.get(`applications/?all_records=true&start_date=${startDate}&end_date=${endDate}`);
      const list = appsRes.data?.results ?? appsRes.data ?? [];
      setLocalApplications(list);
      dispatch(setApplications(list));
      // Refresh career portal applicants (current page only)
      await fetchPortalApplicants(portalApplicantsPage, portalApplicantsPageSize);
      alert("Candidate imported into ATS successfully!");
    } catch (err: any) {
      alert(err?.response?.data?.error || "Failed to import candidate into ATS.");
    }
  };

  const handleUpdatePortalApplicantStatus = async (portalApplicantId: number, newStatus: string) => {
    try {
      const res = await api.patch(`applications/career-portal-applicants/${portalApplicantId}/`, { status: newStatus });
      const updated = res.data;
      setPortalApplicants(prev => prev.map(p => p.id === portalApplicantId ? updated : p));
      setLinkedinApplicantsByJobKey(prev => {
        const next = { ...prev };
        for (const k of Object.keys(next)) {
          next[k] = next[k].map(p => p.id === portalApplicantId ? updated : p);
        }
        return next;
      });
      setCareerPortalApplicantsByJobKey(prev => {
        const next = { ...prev };
        for (const k of Object.keys(next)) {
          next[k] = next[k].map(p => p.id === portalApplicantId ? updated : p);
        }
        return next;
      });
    } catch (err: any) {
      alert(err?.response?.data?.error || "Failed to update status.");
    }
  };

  const handleDeletePortalApplicant = async (portalApplicantId: number, name: string) => {
    if (window.confirm(`Are you sure you want to delete the applicant submission for "${name}"?`)) {
      try {
        await api.delete(`applications/career-portal-applicants/${portalApplicantId}/`);
        if (portalApplicants.length === 1 && portalApplicantsPage > 1) {
          setPortalApplicantsPage(prev => prev - 1);
        } else {
          fetchPortalApplicants(portalApplicantsPage, portalApplicantsPageSize);
        }
        setLinkedinApplicantsByJobKey(prev => {
          const next = { ...prev };
          for (const k of Object.keys(next)) {
            next[k] = next[k].filter(p => p.id !== portalApplicantId);
          }
          return next;
        });
        setLinkedinCountByJobKey(prev => {
          const next = { ...prev };
          for (const k of Object.keys(next)) {
            if (next[k] > 0) next[k] = next[k] - 1;
          }
          return next;
        });
        setCareerPortalApplicantsByJobKey(prev => {
          const next = { ...prev };
          for (const k of Object.keys(next)) {
            next[k] = next[k].filter(p => p.id !== portalApplicantId);
          }
          return next;
        });
        setCareerPortalCountByJobKey(prev => {
          const next = { ...prev };
          for (const k of Object.keys(next)) {
            if (next[k] > 0) next[k] = next[k] - 1;
          }
          return next;
        });
        alert("Applicant deleted successfully.");
      } catch (err: any) {
        alert(err?.response?.data?.error || "Failed to delete applicant.");
      }
    }
  };

  useEffect(() => {
    if (currentUser?.email) {
      localStorage.setItem(`job_postings_start_date_${currentUser.email}`, startDate);
      localStorage.setItem(`job_postings_end_date_${currentUser.email}`, endDate);
    }
  }, [startDate, endDate, currentUser]);



  const teamsList = React.useMemo(() => {
    const unique = new Map();
    users.flatMap(u => u.teams || []).filter(t => t && t.id).forEach(t => {
      unique.set(String(t.id), t);
    });
    return Array.from(unique.values());
  }, [users]);



  // Drawer detail states
  const [selectedApp, setSelectedApp] = useState<Application | null>(null);
  const [newNoteText, setNewNoteText] = useState('');

  // Deletion confirmation state
  const [deleteAppConfirm, setDeleteAppConfirm] = useState<Application | null>(null);

  // Status update modal state
  const [statusUpdateApp, setStatusUpdateApp] = useState<Application | null>(null);
  const [statusUpdateValue, setStatusUpdateValue] = useState<ApplicationStatus>('New');
  const [statusUpdateComment, setStatusUpdateComment] = useState('');
  const [payRateInput, setPayRateInput] = useState('');
  const [variablePayInput, setVariablePayInput] = useState('');
  const [offerValueInput, setOfferValueInput] = useState('');
  const [profitAmountInput, setProfitAmountInput] = useState('');
  const [dateOfJoinInput, setDateOfJoinInput] = useState('');

  const [jobStatusUpdateApp, setJobStatusUpdateApp] = useState<any | null>(null);
  const [jobStatusUpdateValue, setJobStatusUpdateValue] = useState<string>('Active');
  const [expandedJobs, setExpandedJobs] = useState<Record<string, boolean>>({});

  const handleUpdateStatusSubmit = async () => {
    if (!statusUpdateApp) return;
    if (statusUpdateValue === 'Offer Sent' || statusUpdateValue === 'Placed') {
      if (!payRateInput.trim() || !offerValueInput.trim() || !profitAmountInput.trim() || !dateOfJoinInput.trim()) {
        alert("Please fill in all required financial details (Pay Rate, Offer Value, Profit Amount, Date of Join).");
        return;
      }
    }
    try {
      let updatedRemarks = statusUpdateApp.remarks || '';
      if (statusUpdateValue === 'Offer Sent' || statusUpdateValue === 'Placed') {
        const fieldsToUpdate: Record<string, string> = {
          'Pay Rate': payRateInput.trim(),
          'Variable Pay': variablePayInput.trim(),
          'Offer Value': offerValueInput.trim(),
          'Profit Amount': profitAmountInput.trim(),
          'Date of Join': dateOfJoinInput.trim()
        };

        Object.entries(fieldsToUpdate).forEach(([key, val]) => {
          if (!val) return;
          const regex = new RegExp(`^${key}:.*$`, 'im');
          if (regex.test(updatedRemarks)) {
            updatedRemarks = updatedRemarks.replace(regex, `${key}: ${val}`);
          } else {
            updatedRemarks = updatedRemarks ? `${updatedRemarks}\n${key}: ${val}` : `${key}: ${val}`;
          }
        });
      }

      const patchPayload: any = { status: statusUpdateValue };
      if (statusUpdateValue === 'Offer Sent' || statusUpdateValue === 'Placed') {
        patchPayload.remarks = updatedRemarks;
      }

      await api.patch(`applications/${statusUpdateApp.id}/`, patchPayload);

      const commentMsg = statusUpdateComment ? `\nComment: ${statusUpdateComment}` : '';
      await api.post(`applications/${statusUpdateApp.id}/add-note/`, {
        content: `Status updated to ${statusUpdateValue}.${commentMsg}`
      });

      dispatch(changeApplicationStatus({ id: statusUpdateApp.id, status: statusUpdateValue }));

      dispatch(addApplicationNote({
        id: `note_status_${Date.now()}`,
        application_id: statusUpdateApp.id,
        author: {
          id: currentUser?.id || 'sys',
          full_name: currentUser?.full_name || 'System',
          role: activeRole
        },
        content: `Status updated to ${statusUpdateValue}.${commentMsg}`,
        created_at: new Date().toISOString()
      }));

      setStatusUpdateApp(null);
    } catch (err) {
      alert("Failed to update status.");
    }
  };



  const handleConfirmDelete = async () => {
    if (!deleteAppConfirm) return;
    try {
      const idsToDelete = (deleteAppConfirm as any).associatedIds || [String(deleteAppConfirm.id)];
      for (const id of idsToDelete) {
        await api.delete(`applications/${id}/`);
        dispatch(deleteApplication(String(id)));
      }
      setDeleteAppConfirm(null);
    } catch (err) {
      alert("Failed to delete application requirement.");
    }
  };



  // Editing state and form
  const [isEditing, setIsEditing] = useState(false);
  const [editForm, setEditForm] = useState({
    candidateName: '',
    candidateEmail: '',
    candidatePhone: '',
    technology: '',
    experience: '',
    description: ''
  });

  const extractDescription = (remarks: string) => {
    const match = (remarks || '').match(/(?:^|\r?\n)Description:[ \t]*([\s\S]*?)(?=(?:\r?\n[ \t]*\[)|$)/);
    return match ? match[1].trim() : '';
  };

  const updateRemarksDescription = (oldRemarks: string, newDesc: string) => {
    if (!oldRemarks) return `Description: ${newDesc}`;
    const regex = /(?:^|\r?\n)Description:[ \t]*[\s\S]*?(?=(?:\r?\n[ \t]*\[)|$)/;
    if (regex.test(oldRemarks)) {
      return oldRemarks.replace(regex, (match) => {
        const prefix = match.startsWith('\r\n') ? '\r\n' : (match.startsWith('\n') ? '\n' : '');
        return `${prefix}Description: ${newDesc}`;
      });
    } else {
      return oldRemarks + `\nDescription: ${newDesc}`;
    }
  };

  const handleStartEdit = () => {
    if (!selectedApp) return;
    setEditForm({
      candidateName: selectedApp.candidate_name || '',
      candidateEmail: selectedApp.candidate_email || '',
      candidatePhone: selectedApp.candidate_phone || '',
      technology: selectedApp.technology || '',
      experience: String(selectedApp.experience) || '',
      description: extractDescription(selectedApp.remarks || '')
    });
    setIsEditing(true);
  };

  const handleSaveEdit = async () => {
    if (!selectedApp) return;

    try {
      const idsToUpdate = (selectedApp as any).associatedIds || [String(selectedApp.id)];
      let lastUpdatedApp = null;
      for (const id of idsToUpdate) {
        const targetApp = (selectedApp as any).associatedApps?.find((a: any) => String(a.id) === String(id)) || selectedApp;
        const payload = {
          ...targetApp,
          candidate_name: editForm.candidateName,
          candidate_email: editForm.candidateEmail,
          candidate_phone: editForm.candidatePhone,
          technology: editForm.technology,
          experience: parseFloat(editForm.experience) || targetApp.experience,
          remarks: updateRemarksDescription(targetApp.remarks || '', editForm.description)
        };
        const res = await api.put(`applications/${id}/`, payload);
        dispatch(updateApplication(res.data));
        if (String(id) === String(selectedApp.id)) {
          lastUpdatedApp = res.data;
        }
      }

      setSelectedApp(lastUpdatedApp || selectedApp);
      setIsEditing(false);
    } catch (err) {
      alert("Failed to update candidate and job details.");
    }
  };

  // Sourcing form state (for analyst updating a New requirement - Ciepal fields)
  const [candidateForm, setCandidateForm] = useState({
    firstName: '',
    lastName: '',
    email: '',
    phone: '',
    location: '',
    workAuth: 'US Citizen',
    expectedSalary: '',
    noticePeriod: 'Immediate',
    resumeLink: '',
    skills: '',
    experience: '',
    recruiter: '',
    remarks: ''
  });

  const activeRole = currentUser?.role || 'ASSOCIATE_ANALYST';
  const shouldHideAction = activeRole !== 'ADMIN' && activeRole !== 'CEO';
  const showActionColumn = activeRole === 'ADMIN' || activeRole === 'CEO' || activeRole === 'TEAM_LEAD' || activeRole === 'SUB_LEAD';
  const [clickedTextValue, setClickedTextValue] = useState<string | null>(null);

  const renderCellText = (text: string | null | undefined, _maxWidth?: number, customOnClick?: () => void) => {
    const val = text || 'N/A';
    if (val !== 'N/A' && val.length > 10) {
      const truncated = val.substring(0, 10) + '...';
      return (
        <Box
          component="span"
          onClick={(e) => {
            e.stopPropagation();
            if (customOnClick) {
              customOnClick();
            } else {
              setClickedTextValue(val);
            }
          }}
          sx={{
            cursor: 'pointer',
            fontSize: '0.75rem',
            fontWeight: 500,
            userSelect: 'none',
            display: 'inline-block',
            '&:hover': {
              color: 'primary.main',
              textDecoration: 'underline'
            }
          }}
          title={customOnClick ? "Click to view details" : "Click to view full text"}
        >
          {truncated}
        </Box>
      );
    }
    return val;
  };



  const getHierarchyInfo = (recruiterEmails: string[]) => {
    const tls = new Set<string>();
    const managers = new Set<string>();

    recruiterEmails.forEach(email => {
      const u = users.find(x => x.email?.toLowerCase() === email.toLowerCase());
      if (!u) return;

      let current = u;
      let visited = new Set<string>();
      let foundTL = false;
      let foundMgr = false;

      while (current && !visited.has(current.email)) {
        visited.add(current.email);

        if (!foundTL && (current.role === 'TEAM_LEAD' || current.role === 'SUB_LEAD')) {
          tls.add(current.full_name || current.email);
          foundTL = true;
        }

        if (!foundMgr && (current.role === 'JUNIOR_MANAGER' || current.role === 'SENIOR_MANAGER')) {
          managers.add(current.full_name || current.email);
          foundMgr = true;
        }

        const parentEmail = current.reporting_to?.email || (current.reporting_to_list && current.reporting_to_list[0]?.email);
        if (parentEmail) {
          const parentUser = users.find(x => x.email?.toLowerCase() === parentEmail.toLowerCase());
          if (parentUser) {
            current = parentUser;
          } else {
            break;
          }
        } else {
          break;
        }
      }
    });

    return {
      tl: Array.from(tls).join(', ') || '—',
      manager: Array.from(managers).join(', ') || '—'
    };
  };

  const getSalaryInfo = (remarks: string) => {
    const payRateStr = getRemarkField(remarks, 'Pay Rate');
    const salaryStr = getRemarkField(remarks, 'Salary');
    const rate = payRateStr !== 'N/A' ? payRateStr : (salaryStr !== 'N/A' ? salaryStr : '');

    if (!rate) {
      return { min: '—', max: '—', avg: '—' };
    }

    const matches = rate.match(/[\d,.]+/g);
    if (matches && matches.length >= 2) {
      const minVal = parseFloat(matches[0].replace(/,/g, ''));
      const maxVal = parseFloat(matches[1].replace(/,/g, ''));
      const avgVal = (minVal + maxVal) / 2;

      const prefix = rate.trim().startsWith('$') ? '$' : '';
      const suffix = rate.toLowerCase().includes('lpa') ? ' LPA' : '';

      return {
        min: `${prefix}${minVal}${suffix}`,
        max: `${prefix}${maxVal}${suffix}`,
        avg: `${prefix}${avgVal}${suffix}`
      };
    } else if (matches && matches.length === 1) {
      const val = parseFloat(matches[0].replace(/,/g, ''));
      const prefix = rate.trim().startsWith('$') ? '$' : '';
      const suffix = rate.toLowerCase().includes('lpa') ? ' LPA' : '';

      return {
        min: `${prefix}${val}${suffix}`,
        max: `${prefix}${val}${suffix}`,
        avg: `${prefix}${val}${suffix}`
      };
    }

    return { min: rate, max: rate, avg: rate };
  };

  const [localApplications, setLocalApplications] = useState<any[]>([]);
  const [totalCount, setTotalCount] = useState<number>(0);
  const [page, setPage] = useState(0);
  const [rowsPerPage, setRowsPerPage] = useState(50);
  const [candidatesByJobId, setCandidatesByJobId] = useState<Record<string, any[]>>({});
  const [loadingCandidates, setLoadingCandidates] = useState<Record<string, boolean>>({});

  // Reset page when search, date, status, or team filters change
  useEffect(() => {
    setPage(0);
  }, [searchTerm, startDate, endDate, statusFilter, selectedTeamId]);

  useEffect(() => {
    setLoading(true);
    let url = 'applications/job-postings/?';
    if (debouncedSearchTerm.trim()) {
      url += `global_search=${encodeURIComponent(debouncedSearchTerm.trim())}&`;
    } else {
      url += `start_date=${startDate}&end_date=${endDate}&`;
    }
    if (statusFilter !== 'ALL') {
      url += `status=${encodeURIComponent(statusFilter)}&`;
    }
    if (selectedTeamId !== 'ALL') {
      url += `team_id=${encodeURIComponent(selectedTeamId)}&`;
    }
    url += `page=${page + 1}&page_size=${rowsPerPage}`;

    api.get(url).then((res) => {
      const list = res.data?.results ?? [];
      const count = res.data?.count ?? list.length;
      setLocalApplications(list);
      setTotalCount(count);
      dispatch(setApplications(list));
    }).catch((err) => {
      console.error("Error loading job postings", err);
    }).finally(() => {
      setLoading(false);
    });
  }, [startDate, endDate, debouncedSearchTerm, statusFilter, selectedTeamId, page, rowsPerPage]);

  const handleToggleExpandJob = async (jobCodeKey: string, appOrId: any) => {
    const isCurrentlyExpanded = !!expandedJobs[jobCodeKey];
    const willExpand = !isCurrentlyExpanded;
    setExpandedJobs(prev => ({ ...prev, [jobCodeKey]: willExpand }));

    const appId = typeof appOrId === 'object' && appOrId !== null ? appOrId.id : appOrId;
    const appObj = typeof appOrId === 'object' && appOrId !== null
      ? appOrId
      : applications.find(a => String(a.id) === String(appId));

    if (willExpand) {
      if (!candidatesByJobId[jobCodeKey]) {
        setLoadingCandidates(prev => ({ ...prev, [jobCodeKey]: true }));
        try {
          const res = await api.get(`applications/job-candidates/?job_id=${appId}`);
          const cands = res.data?.candidates ?? [];
          setCandidatesByJobId(prev => ({ ...prev, [jobCodeKey]: cands }));
        } catch (err) {
          console.error("Failed to load candidates for job", err);
        } finally {
          setLoadingCandidates(prev => ({ ...prev, [jobCodeKey]: false }));
        }
      }

      if (appObj) {
        const reqIds = (appObj.associated_ids || (appObj.associatedApps || [appObj]).map((a: any) => a.id))
          .map(Number)
          .filter((id: number) => Number.isFinite(id));
        const jobKey = [...reqIds].sort((a: number, b: number) => a - b).join(',');

        if (!linkedinLoadedJobKeys[jobKey] && !linkedinLoadingByJobKey[jobKey]) {
          void fetchLinkedInApplicantsForJobs(reqIds, jobKey, 1, 50);
        }
        if (!careerPortalLoadedJobKeys[jobKey] && !careerPortalLoadingByJobKey[jobKey]) {
          void fetchCareerPortalApplicantsForJobs(reqIds, jobKey, 1, 50);
        }
        if (!founditLoadedJobKeys[jobKey] && !founditLoadingByJobKey[jobKey]) {
          void fetchFounditApplicantsForJobs(reqIds, jobKey);
        }
      }
    }
  };

  // Auto-open drawer if appId is in search params
  useEffect(() => {
    if (!loading && applications.length > 0) {
      const params = new URLSearchParams(location.search);
      const appId = params.get('appId');
      if (appId) {
        const app = applications.find(a => String(a.id) === String(appId));
        if (app) {
          setSelectedApp(app);
        }
      }
    }
  }, [location.search, applications, loading]);

  // Read search and status from URL query parameters
  useEffect(() => {
    const params = new URLSearchParams(location.search);
    const search = params.get('search');
    const status = params.get('status');
    if (search !== null) setSearchTerm(search);
    if (status !== null) setStatusFilter(status);
  }, [location.search]);

  const paginatedApps = localApplications;

  // Handle redirection to edit candidate/requirement details
  const handleAppSelect = (app: Application) => {
    navigate(`/applications/create/${app.id}`);
  };

  // Submit candidate for job requirement (Associate Analyst sourcing flow)
  const handleSourceCandidateSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedApp) return;

    if (candidateForm.expectedSalary.replace(/\D/g, '').length <= 4) {
      alert('Expected Salary / Rate must be more than 4 digits.');
      return;
    }

    const fullName = `${candidateForm.firstName} ${candidateForm.lastName}`.trim();

    // Preserve the original job code so the candidate stays grouped under its parent job
    const originalJobCode = getRemarkField(selectedApp.remarks, 'Job Code');

    const formattedRemarks = `[Ciepal Candidate Details]
Job Code: ${originalJobCode !== 'N/A' ? originalJobCode : ''}
Location: ${candidateForm.location}
Work Auth: ${candidateForm.workAuth}
Expected Salary: ${candidateForm.expectedSalary}
Notice Period: ${candidateForm.noticePeriod}
Resume Link: ${candidateForm.resumeLink}
Skills: ${candidateForm.skills}
--------------------------
Remarks: ${candidateForm.remarks}`;

    const assignedEmployeeEmail = selectedApp.assigned_employee?.email || currentUser?.email || null;

    const payload = {
      candidate_name: fullName,
      candidate_email: candidateForm.email,
      candidate_phone: candidateForm.phone,
      experience: parseFloat(candidateForm.experience) || selectedApp.experience,
      technology: candidateForm.skills || selectedApp.technology,
      recruiter: candidateForm.recruiter || currentUser?.full_name || '',
      remarks: formattedRemarks,
      status: 'Submitted',
      assigned_employee_id: assignedEmployeeEmail
    };

    try {
      let res;
      if (!selectedApp.candidate_name) {
        // If this is a blank requirement, post a new candidate submission record so parent requirement stays open and assigned
        res = await api.post('applications/', payload);
        dispatch(addApplication(res.data));
      } else {
        res = await api.put(`applications/${selectedApp.id}/`, payload);
        dispatch(updateApplication(res.data));
      }
      api.post(`applications/${res.data.id}/add-note/`, {
        content: `Candidate Sourced: Sourced ${fullName} and submitted application for review.`
      }).catch(err => console.warn('Failed to add candidate sourcing note:', err));

      setSelectedApp(res.data);

      dispatch(addApplicationNote({
        id: `note_log_${Date.now()}`,
        application_id: selectedApp.id,
        author: {
          id: currentUser?.id || 'sys',
          full_name: currentUser?.full_name || 'System',
          role: activeRole
        },
        content: `Candidate Sourced: Sourced ${fullName} and submitted application for review.`,
        created_at: new Date().toISOString()
      }));
    } catch (err) {
      alert("Failed to submit candidate to the database.");
    }
  };

  // Add a standard note or review comment
  const handleAddNote = async () => {
    if (!selectedApp || !newNoteText.trim()) return;

    try {
      const res = await api.post(`applications/${selectedApp.id}/add-note/`, {
        content: newNoteText
      });

      const newNote = {
        id: String(res.data.id),
        application_id: selectedApp.id,
        author: {
          id: res.data.author?.email || currentUser?.id || 'sys',
          full_name: res.data.author?.full_name || currentUser?.full_name || 'System',
          role: (res.data.author?.role || activeRole) as any
        },
        content: res.data.content,
        created_at: res.data.created_at
      };

      dispatch(addApplicationNote(newNote));
    } catch (err) {
      alert("Failed to add note.");
    }

    setNewNoteText('');
  };

  // Update applicant recruitment pipeline status
  const handleStatusChange = async (status: ApplicationStatus) => {
    if (!selectedApp) return;

    try {
      const res = await api.patch(`applications/${selectedApp.id}/`, { status });
      await api.post(`applications/${selectedApp.id}/add-note/`, {
        content: `Status updated to ${status}.`
      });

      dispatch(changeApplicationStatus({ id: selectedApp.id, status }));
      setSelectedApp(res.data);

      dispatch(addApplicationNote({
        id: `note_status_${Date.now()}`,
        application_id: selectedApp.id,
        author: {
          id: currentUser?.id || 'sys',
          full_name: currentUser?.full_name || 'System',
          role: activeRole
        },
        content: `Status updated to ${status}.`,
        created_at: new Date().toISOString()
      }));
    } catch (err) {
      alert("Failed to update status.");
    }
  };

  // CSV Export matching exact page display & filters
  const handleExportCSV = async () => {
    try {
      let url = 'applications/job-postings/?all_records=true&';
      if (debouncedSearchTerm.trim()) {
        url += `global_search=${encodeURIComponent(debouncedSearchTerm.trim())}&`;
      } else {
        url += `start_date=${startDate}&end_date=${endDate}&`;
      }
      if (statusFilter !== 'ALL') {
        url += `status=${encodeURIComponent(statusFilter)}&`;
      }
      if (selectedTeamId !== 'ALL') {
        url += `team_id=${encodeURIComponent(selectedTeamId)}&`;
      }

      const res = await api.get(url);
      const exportList: any[] = res.data?.results ?? res.data ?? [];

      const headers = [
        'Job Code',
        'Job Title',
        'Client',
        'Location',
        'Job Status',
        'Client Bill Rate / Salary',
        'Pay Rate / Salary',
        'Manager',
        'TL',
        'Recruiter',
        'Created Date',
        'Min Sal',
        'Max Sal',
        'Avg Sal',
        'Modified By'
      ];

      const rows = exportList.map(app => {
        const jobCodeVal = getRemarkField(app.remarks, 'Job Code');
        const loc = getRemarkField(app.remarks, 'Location');
        const locationVal = loc !== 'N/A' ? loc : [app.city, app.state].filter(Boolean).join(', ') || '—';
        const jobStatusVal = getRemarkField(app.remarks, 'Job Status') !== 'N/A' ? getRemarkField(app.remarks, 'Job Status') : 'Active';
        const billRate = getRemarkField(app.remarks, 'Client Bill Rate');
        const salary = getRemarkField(app.remarks, 'Salary');
        const billRateVal = billRate !== 'N/A' ? billRate : (salary !== 'N/A' ? salary : '—');
        const payRate = getRemarkField(app.remarks, 'Pay Rate');
        const payRateVal = payRate !== 'N/A' ? payRate : '—';

        const recruiterEmails = app.assigned_employee?.email ? [app.assigned_employee.email.toLowerCase()] : [];
        const recruitersText = app.consolidated_analysts || app.assigned_employee?.full_name || app.recruiter || 'Unassigned';
        const hierarchyInfo = getHierarchyInfo(recruiterEmails);
        const creationDateText = app.created_at ? new Date(app.created_at).toLocaleString('en-US', { hour12: true }) : '—';
        const salaryInfo = getSalaryInfo(app.remarks || '');

        return [
          jobCodeVal !== 'N/A' ? jobCodeVal : (app.id ? `PPW - ${String(app.id).padStart(4, '0')}` : '—'),
          app.position || '—',
          app.client_name || '—',
          locationVal,
          jobStatusVal,
          billRateVal,
          payRateVal,
          hierarchyInfo.manager,
          hierarchyInfo.tl,
          recruitersText,
          creationDateText,
          salaryInfo.min,
          salaryInfo.max,
          salaryInfo.avg,
          app.modified_by || 'System'
        ];
      });

      const escapeCell = (val: any): string => {
        if (val === null || val === undefined) return '""';
        const str = String(val).replace(/"/g, '""');
        return `"${str}"`;
      };

      const csvContent = [
        headers.map(escapeCell).join(','),
        ...rows.map(row => row.map(escapeCell).join(','))
      ].join('\r\n');

      const blob = new Blob([csvContent], { type: 'text/csv;charset=utf-8;' });
      const blobUrl = URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.setAttribute('href', blobUrl);
      link.setAttribute('download', `job_postings_export_${Date.now()}.csv`);
      document.body.appendChild(link);
      link.click();
      document.body.removeChild(link);
      URL.revokeObjectURL(blobUrl);
    } catch (err) {
      alert("Failed to export Job Postings CSV.");
    }
  };

  const getStatusChipColor = (status: string) => {
    const statusColors: Record<string, 'default' | 'primary' | 'secondary' | 'warning' | 'success' | 'error' | 'info'> = {
      'New': 'info',
      'Submitted': 'primary',
      'Under Review': 'warning',
      'Interview Scheduled': 'secondary',
      'Interview Completed': 'secondary',
      'Offer Sent': 'warning',
      'Offer Accepted': 'success',
      'Offer Rejected': 'error',
      'Selected': 'success',
      'Rejected': 'error',
      'On Hold': 'default',
      'Closed': 'default'
    };
    return statusColors[status] || 'default';
  };

  if (loading && applications.length === 0) {
    return (
      <Box sx={{ display: 'flex', justifyContent: 'center', alignItems: 'center', minHeight: '60vh' }}>
        <CircularProgress />
      </Box>
    );
  }

  return (
    <Box sx={{ pb: 5 }}>
      {/* Title */}
      <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', mb: 4, flexWrap: 'wrap', gap: 2 }}>
        <Box>
          <Typography variant="h5" sx={{ fontWeight: 800, color: 'text.primary', mb: 0.5 }}>
            Job Postings Pipeline
          </Typography>
          <Typography variant="body2" sx={{ color: 'text.secondary' }}>
            Manage and track all job postings and requirements created by your team.
          </Typography>
        </Box>
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 2 }}>
          <DashboardCalendar
            startDate={startDate}
            endDate={endDate}
            onChange={(start, end) => {
              setStartDate(start);
              setEndDate(end);
            }}
          />
          <Button
            variant="outlined"
            startIcon={<Download size={18} />}
            onClick={handleExportCSV}
            sx={{ borderRadius: '8px', borderWeight: 2 }}
          >
            Export CSV Pipeline
          </Button>
        </Box>
      </Box>

      {/* Filter panel */}
      <Card sx={{ p: 2, mb: 4 }}>
        <Grid container spacing={2} alignItems="center">
          <Grid item xs={12} md={(currentUser?.role === 'ADMIN' || currentUser?.role === 'CEO') ? 6 : 9}>
            <TextField
              fullWidth
              size="small"
              placeholder="Search by position, client, candidate name or technology stack..."
              value={searchTerm}
              onChange={(e) => setSearchTerm(e.target.value)}
              InputProps={{
                startAdornment: <Search size={16} style={{ marginRight: 8, color: '#94a3b8' }} />
              }}
            />
          </Grid>
          <Grid item xs={12} sm={6} md={3}>
            <FormControl fullWidth size="small">
              <InputLabel>Pipeline Status</InputLabel>
              <Select
                value={statusFilter}
                label="Pipeline Status"
                onChange={(e) => setStatusFilter(e.target.value)}
              >
                <MenuItem value="ALL">All Statuses</MenuItem>
                <MenuItem value="New">New / Unassigned</MenuItem>
                <MenuItem value="Submitted">Submitted</MenuItem>
                <MenuItem value="Under Review">Under Review</MenuItem>
                <MenuItem value="Interview Scheduled">Interview Scheduled</MenuItem>
                <MenuItem value="Interview Completed">Interview Completed</MenuItem>
                <MenuItem value="Selected">Selected / Offered</MenuItem>
                <MenuItem value="Rejected">Rejected</MenuItem>
                <MenuItem value="On Hold">On Hold</MenuItem>
                <MenuItem value="Closed">Closed</MenuItem>
              </Select>
            </FormControl>
          </Grid>
          {(currentUser?.role === 'ADMIN' || currentUser?.role === 'CEO' || currentUser?.role === 'REPORTING_TEAM') && (
            <Grid item xs={12} sm={6} md={3}>
              <FormControl fullWidth size="small">
                <InputLabel>Filter by Team</InputLabel>
                <Select
                  value={selectedTeamId}
                  label="Filter by Team"
                  onChange={(e) => setSelectedTeamId(e.target.value)}
                >
                  <MenuItem value="ALL">All Teams</MenuItem>
                  {teamsList.map(team => (
                    <MenuItem key={team.id} value={String(team.id)}>{team.name}</MenuItem>
                  ))}
                </Select>
              </FormControl>
            </Grid>
          )}
          <Grid item xs={12} sm={6} md={3}>
            <FormControl fullWidth size="small">
              <InputLabel>Applicant Source</InputLabel>
              <Select
                value={applicantTypeFilter}
                label="Applicant Source"
                onChange={(e) => setApplicantTypeFilter(e.target.value as any)}
              >
                <MenuItem value="ALL">All Applicants (ATS + Career Portal)</MenuItem>
                <MenuItem value="ATS">ATS Applicants Only</MenuItem>
                <MenuItem value="PORTAL">Career Portal Applicants Only</MenuItem>
              </Select>
            </FormControl>
          </Grid>

        </Grid>
      </Card>

      <Card>
        <Box sx={{ overflowX: 'auto', overflowY: 'auto', maxHeight: '550px' }}>
          <table style={{ width: '100%', borderCollapse: 'collapse', textAlign: 'left' }}>
            <thead>
              <tr style={{ borderBottom: `2px solid ${theme.palette.divider}`, backgroundColor: theme.palette.mode === 'light' ? '#f8fafc' : '#101726' }}>
                <th style={{ width: '50px', padding: '6px 8px', whiteSpace: 'nowrap' }}></th>
                <th style={{ padding: '6px 8px', fontSize: '0.7rem', fontWeight: 700, textTransform: 'uppercase', color: theme.palette.text.secondary, whiteSpace: 'nowrap' }}>Job Code</th>
                <th style={{ padding: '6px 8px', fontSize: '0.7rem', fontWeight: 700, textTransform: 'uppercase', color: theme.palette.text.secondary, whiteSpace: 'nowrap' }}>Job Title</th>
                <th style={{ padding: '6px 8px', fontSize: '0.7rem', fontWeight: 700, textTransform: 'uppercase', color: theme.palette.text.secondary, whiteSpace: 'nowrap' }}>Client</th>
                <th style={{ padding: '6px 8px', fontSize: '0.7rem', fontWeight: 700, textTransform: 'uppercase', color: theme.palette.text.secondary, whiteSpace: 'nowrap' }}>Location</th>
                <th style={{ padding: '6px 8px', fontSize: '0.7rem', fontWeight: 700, textTransform: 'uppercase', color: theme.palette.text.secondary, whiteSpace: 'nowrap' }}>Job Status</th>
                <th style={{ padding: '6px 8px', fontSize: '0.7rem', fontWeight: 700, textTransform: 'uppercase', color: theme.palette.text.secondary, whiteSpace: 'nowrap' }}>Client Bill Rate / Salary</th>
                <th style={{ padding: '4px 8px', fontSize: '0.7rem', fontWeight: 700, textTransform: 'uppercase', color: theme.palette.text.secondary, whiteSpace: 'nowrap' }}>Pay Rate / Salary</th>
                <th style={{ padding: '4px 8px', fontSize: '0.7rem', fontWeight: 700, textTransform: 'uppercase', color: theme.palette.text.secondary, whiteSpace: 'nowrap' }}>Manager</th>
                <th style={{ padding: '4px 8px', fontSize: '0.7rem', fontWeight: 700, textTransform: 'uppercase', color: theme.palette.text.secondary, whiteSpace: 'nowrap' }}>TL</th>
                <th style={{ padding: '4px 8px', fontSize: '0.7rem', fontWeight: 700, textTransform: 'uppercase', color: theme.palette.text.secondary, whiteSpace: 'nowrap' }}>Recruiter</th>
                <th style={{ padding: '4px 8px', fontSize: '0.7rem', fontWeight: 700, textTransform: 'uppercase', color: theme.palette.text.secondary, whiteSpace: 'nowrap' }}>Created Date</th>
                <th style={{ padding: '4px 8px', fontSize: '0.7rem', fontWeight: 700, textTransform: 'uppercase', color: theme.palette.text.secondary, whiteSpace: 'nowrap' }}>Min Sal</th>
                <th style={{ padding: '4px 8px', fontSize: '0.7rem', fontWeight: 700, textTransform: 'uppercase', color: theme.palette.text.secondary, whiteSpace: 'nowrap' }}>Max Sal</th>
                <th style={{ padding: '4px 8px', fontSize: '0.7rem', fontWeight: 700, textTransform: 'uppercase', color: theme.palette.text.secondary, whiteSpace: 'nowrap' }}>Avg Sal</th>
                <th style={{ padding: '4px 8px', fontSize: '0.7rem', fontWeight: 700, textTransform: 'uppercase', color: theme.palette.text.secondary, whiteSpace: 'nowrap' }}>Modified By</th>
                {showActionColumn && (
                  <th style={{ padding: '4px 8px', fontSize: '0.7rem', fontWeight: 700, textTransform: 'uppercase', color: theme.palette.text.secondary, textAlign: 'center', whiteSpace: 'nowrap' }}>Action</th>
                )}
              </tr>
            </thead>
            <tbody>
              {paginatedApps.map((app) => {
                const jobCodeVal = getRemarkField(app.remarks, 'Job Code');
                const jobCodeKey = jobCodeVal && jobCodeVal !== 'N/A'
                  ? jobCodeVal.toUpperCase().trim()
                  : `${app.position?.toLowerCase().trim()}|${app.client_name?.toLowerCase().trim()}`;

                // Use the exact candidate group matching this Job Code loaded on-demand
                const jobApplicants = candidatesByJobId[jobCodeKey] || (app.associatedApps || []).filter((a: any) => a.candidate_name);
                const isLoadingApplicants = loadingCandidates[jobCodeKey];
                const displayCandidateCount = candidatesByJobId[jobCodeKey]
                  ? candidatesByJobId[jobCodeKey].length
                  : (app.candidates_count ?? jobApplicants.length ?? 0);

                const recruiterEmails = (app.assigned_employee?.email ? [app.assigned_employee.email.toLowerCase()] : []);
                const recruitersText = app.consolidated_analysts ||
                  (app.associatedApps ? Array.from(new Set(app.associatedApps.map((a: any) => a.assigned_employee?.full_name || a.recruiter).filter(Boolean))).join(', ') : (app.assigned_employee?.full_name || app.recruiter || 'Unassigned'));
                const hierarchyInfo = getHierarchyInfo(recruiterEmails);
                const creationDateText = app.created_at ? new Date(app.created_at).toLocaleString('en-US', { hour12: true }) : '—';
                const salaryInfo = getSalaryInfo(app.remarks || '');
                const isExpanded = !!expandedJobs[jobCodeKey];

                return (
                  <React.Fragment key={app.id}>
                    <tr
                      style={{ borderBottom: isExpanded ? 'none' : `1px solid ${theme.palette.divider}`, transition: 'background-color 0.2s', whiteSpace: 'nowrap' }}
                      onMouseEnter={(e) => {
                        e.currentTarget.style.backgroundColor = theme.palette.mode === 'light' ? '#f1f5f9' : '#1e293b';
                      }}
                      onMouseLeave={(e) => {
                        e.currentTarget.style.backgroundColor = 'transparent';
                      }}
                    >
                      <td style={{ padding: '4px 8px', textAlign: 'center', whiteSpace: 'nowrap' }}>
                        <Box
                          onClick={(e) => {
                            e.stopPropagation();
                            handleToggleExpandJob(jobCodeKey, app);
                          }}
                          sx={{
                            display: 'inline-flex',
                            alignItems: 'center',
                            cursor: 'pointer',
                            gap: 0.5,
                            userSelect: 'none'
                          }}
                        >
                          <Typography
                            variant="body2"
                            sx={{
                              fontWeight: 900,
                              color: 'primary.main',
                              fontSize: '1rem',
                              lineHeight: 1
                            }}
                          >
                            {isExpanded ? '−' : '+'}
                          </Typography>
                          <Box
                            sx={{
                              bgcolor: 'primary.main',
                              color: '#fff',
                              fontSize: '0.65rem',
                              fontWeight: 700,
                              px: 0.5,
                              py: 0.1,
                              borderRadius: '3px',
                              display: 'flex',
                              alignItems: 'center',
                              justifyContent: 'center',
                              minWidth: 15,
                              height: 15
                            }}
                          >
                            {isLoadingApplicants ? (
                              <CircularProgress size={8} sx={{ color: '#fff' }} />
                            ) : (
                              displayCandidateCount
                            )}
                          </Box>
                        </Box>
                      </td>
                      <td style={{ padding: '4px 8px', whiteSpace: 'nowrap' }}>
                        {(() => {
                          const displayHeaderCode = (() => {
                            if (jobCodeVal !== 'N/A' && jobCodeVal !== '') return jobCodeVal;
                            const parentJob = applications.find(a =>
                              !a.candidate_name &&
                              a.position?.toLowerCase().trim() === app.position?.toLowerCase().trim() &&
                              a.client_name?.toLowerCase().trim() === app.client_name?.toLowerCase().trim()
                            );
                            if (parentJob) {
                              const pCode = getRemarkField(parentJob.remarks, 'Job Code');
                              return (pCode && pCode !== 'N/A') ? pCode : `PPW - ${String(parentJob.id).padStart(4, '0')}`;
                            }
                            return `PPW - ${String(app.id).padStart(4, '0')}`;
                          })();
                          return (
                            <Typography variant="subtitle2" sx={{ fontSize: '0.75rem', color: 'inherit' }}>
                              {renderCellText(displayHeaderCode, 95)}
                            </Typography>
                          );
                        })()}
                      </td>
                      <td style={{ padding: '4px 8px', whiteSpace: 'nowrap' }}>
                        <Typography
                          variant="body2"
                          sx={{
                            fontSize: '0.75rem',
                            fontWeight: 700,
                            color: 'primary.main',
                            cursor: 'pointer',
                            '&:hover': { textDecoration: 'underline' }
                          }}
                          onClick={() => {
                            navigate(`/jobs/${app.id}/details`);
                          }}
                        >
                          {renderCellText(app.position, 140, () => navigate(`/jobs/${app.id}/details`))}
                        </Typography>
                      </td>
                      <td style={{ padding: '4px 8px', whiteSpace: 'nowrap' }}>
                        <Typography variant="body2" sx={{ display: 'inline-flex', alignItems: 'center', gap: 0.5, fontSize: '0.75rem' }}>
                          <Building size={14} /> {renderCellText(app.client_name, 120)}
                        </Typography>
                      </td>
                      <td style={{ padding: '4px 8px', whiteSpace: 'nowrap' }}>
                        <Typography variant="body2" sx={{ fontSize: '0.75rem' }}>
                          {(() => {
                            const loc = getRemarkField(app.remarks, 'Location');
                            const val = loc !== 'N/A' ? loc : [app.city, app.state].filter(Boolean).join(', ') || '—';
                            return renderCellText(val, 120);
                          })()}
                        </Typography>
                      </td>
                      <td style={{ padding: '4px 8px', whiteSpace: 'nowrap' }}>
                        {currentUser?.role === 'ASSOCIATE_ANALYST' || currentUser?.role === 'SENIOR_ANALYST' ? (
                          <Typography variant="body2" sx={{ fontSize: '0.75rem' }}>
                            {getRemarkField(app.remarks, 'Job Status')}
                          </Typography>
                        ) : (
                          <Typography
                            variant="body2"
                            sx={{
                              fontSize: '0.75rem',
                              color: getRemarkField(app.remarks, 'Job Status') === 'Active' ? 'success.main' : 'text.secondary',
                              cursor: 'pointer',
                              '&:hover': { textDecoration: 'underline' }
                            }}
                            onClick={(e) => {
                              e.stopPropagation();
                              setJobStatusUpdateApp(app);
                              setJobStatusUpdateValue(getRemarkField(app.remarks, 'Job Status') || 'Active');
                            }}
                          >
                            {getRemarkField(app.remarks, 'Job Status')}
                          </Typography>
                        )}
                      </td>
                      <td style={{ padding: '4px 8px', whiteSpace: 'nowrap' }}>
                        <Typography variant="body2" sx={{ fontSize: '0.75rem' }}>
                          {(() => {
                            const billRate = getRemarkField(app.remarks, 'Client Bill Rate');
                            if (billRate !== 'N/A') return renderCellText(billRate, 100);
                            const salary = getRemarkField(app.remarks, 'Salary');
                            if (salary !== 'N/A') return renderCellText(salary, 100);
                            return '—';
                          })()}
                        </Typography>
                      </td>
                      <td style={{ padding: '4px 8px', whiteSpace: 'nowrap' }}>
                        <Typography variant="body2" sx={{ fontSize: '0.75rem' }}>
                          {(() => {
                            const payRate = getRemarkField(app.remarks, 'Pay Rate');
                            if (payRate !== 'N/A') return renderCellText(payRate, 100);
                            return '—';
                          })()}
                        </Typography>
                      </td>
                      <td style={{ padding: '4px 8px', whiteSpace: 'nowrap' }}>
                        <Typography variant="body2" sx={{ fontSize: '0.75rem' }}>
                          {renderCellText(hierarchyInfo.manager, 110)}
                        </Typography>
                      </td>
                      <td style={{ padding: '4px 8px', whiteSpace: 'nowrap' }}>
                        <Typography variant="body2" sx={{ fontSize: '0.75rem' }}>
                          {renderCellText(hierarchyInfo.tl, 110)}
                        </Typography>
                      </td>
                      <td style={{ padding: '4px 8px', whiteSpace: 'nowrap' }}>
                        <Typography variant="body2" sx={{ fontSize: '0.75rem' }}>
                          {renderCellText(recruitersText, 120)}
                        </Typography>
                      </td>
                      <td style={{ padding: '4px 8px', whiteSpace: 'nowrap' }}>
                        <Typography variant="body2" sx={{ fontSize: '0.75rem' }}>
                          {renderCellText(creationDateText, 140)}
                        </Typography>
                      </td>
                      <td style={{ padding: '4px 8px', whiteSpace: 'nowrap' }}>
                        <Typography variant="body2" sx={{ fontSize: '0.75rem' }}>
                          {renderCellText(salaryInfo.min, 100)}
                        </Typography>
                      </td>
                      <td style={{ padding: '4px 8px', whiteSpace: 'nowrap' }}>
                        <Typography variant="body2" sx={{ fontSize: '0.75rem' }}>
                          {renderCellText(salaryInfo.max, 100)}
                        </Typography>
                      </td>
                      <td style={{ padding: '4px 8px', whiteSpace: 'nowrap' }}>
                        <Typography variant="body2" sx={{ fontSize: '0.75rem', fontWeight: 600 }}>
                          {renderCellText(salaryInfo.avg, 100)}
                        </Typography>
                      </td>
                      <td style={{ padding: '4px 8px', whiteSpace: 'nowrap' }}>
                        <Typography variant="body2" sx={{ fontSize: '0.75rem' }}>
                          {renderCellText(app.modified_by || 'N/A', 110)}
                        </Typography>
                      </td>
                      {showActionColumn && (
                        <td style={{ padding: '4px 8px', textAlign: 'center', whiteSpace: 'nowrap' }}>
                          <Box sx={{ display: 'flex', justifyContent: 'center', alignItems: 'center', gap: 2 }}>
                            <Typography
                              variant="body2"
                              sx={{ color: 'primary.main', cursor: 'pointer', '&:hover': { textDecoration: 'underline' }, fontSize: '0.75rem', fontWeight: 700 }}
                              onClick={(e) => {
                                e.stopPropagation();
                                handleAppSelect(app);
                              }}
                            >
                              Edit
                            </Typography>
                            {!shouldHideAction && (
                              <Typography
                                variant="body2"
                                sx={{ color: 'error.main', cursor: 'pointer', '&:hover': { textDecoration: 'underline' }, fontSize: '0.75rem', fontWeight: 700 }}
                                onClick={async (e) => {
                                  e.stopPropagation();
                                  const groupIds = app.associated_ids || (app.associatedApps || []).map((a: any) => a.id) || [app.id];
                                  if (window.confirm(`Are you sure you want to delete the job requirement "${app.position}" and all of its associated records?`)) {
                                    try {
                                      for (const subId of groupIds) {
                                        await api.delete(`applications/${subId}/`);
                                        dispatch(deleteApplication(String(subId)));
                                      }
                                      setLocalApplications(prev => prev.filter(a => !groupIds.includes(a.id)));
                                      setTotalCount(prev => Math.max(0, prev - 1));
                                    } catch (err) {
                                      alert("Failed to delete some records.");
                                    }
                                  }
                                }}
                              >
                                Delete
                              </Typography>
                            )}
                          </Box>
                        </td>
                      )}
                    </tr>
                    {isExpanded && (
                      <tr style={{ backgroundColor: theme.palette.mode === 'light' ? '#f8fafc' : '#0f172a' }}>
                        <td colSpan={shouldHideAction ? 16 : 17} style={{ padding: '12px 16px' }}>
                          {applicantTypeFilter !== 'PORTAL' && (
                            <>
                              <Typography variant="subtitle2" sx={{ fontWeight: 800, mb: 1, color: 'text.secondary', fontSize: '0.72rem' }}>
                                APPLICANTS ({jobApplicants.length})
                              </Typography>
                              {jobApplicants.length === 0 ? (
                                <Typography variant="body2" sx={{ fontSize: '0.7rem', color: 'text.secondary', py: 1 }}>
                                  No applicants have been sourced for this job requirement.
                                </Typography>
                              ) : (
                                <table style={{ width: '100%', borderCollapse: 'collapse', textAlign: 'left', backgroundColor: theme.palette.background.paper, border: `1px solid ${theme.palette.divider}`, borderRadius: '6px', overflow: 'hidden' }}>
                                  <thead>
                                    <tr style={{ borderBottom: `1px solid ${theme.palette.divider}`, backgroundColor: theme.palette.mode === 'light' ? '#f1f5f9' : '#1e293b' }}>
                                      <th style={{ padding: '4px 8px', fontSize: '0.68rem', fontWeight: 700, color: theme.palette.text.secondary, whiteSpace: 'nowrap' }}>Applicant ID</th>
                                      <th style={{ padding: '4px 8px', fontSize: '0.68rem', fontWeight: 700, color: theme.palette.text.secondary, whiteSpace: 'nowrap' }}>Applicant Name</th>
                                      <th style={{ padding: '4px 8px', fontSize: '0.68rem', fontWeight: 700, color: theme.palette.text.secondary, whiteSpace: 'nowrap' }}>Email</th>
                                      <th style={{ padding: '4px 8px', fontSize: '0.68rem', fontWeight: 700, color: theme.palette.text.secondary, whiteSpace: 'nowrap' }}>Job Code</th>
                                      <th style={{ padding: '4px 8px', fontSize: '0.68rem', fontWeight: 700, color: theme.palette.text.secondary, whiteSpace: 'nowrap' }}>City</th>
                                      <th style={{ padding: '4px 8px', fontSize: '0.68rem', fontWeight: 700, color: theme.palette.text.secondary, whiteSpace: 'nowrap' }}>State</th>
                                      <th style={{ padding: '4px 8px', fontSize: '0.68rem', fontWeight: 700, color: theme.palette.text.secondary, whiteSpace: 'nowrap' }}>Applicant Status</th>
                                      <th style={{ padding: '4px 8px', fontSize: '0.68rem', fontWeight: 700, color: theme.palette.text.secondary, whiteSpace: 'nowrap' }}>Job Title</th>
                                      <th style={{ padding: '4px 8px', fontSize: '0.68rem', fontWeight: 700, color: theme.palette.text.secondary, whiteSpace: 'nowrap' }}>Recruiter</th>
                                      <th style={{ padding: '4px 8px', fontSize: '0.68rem', fontWeight: 700, color: theme.palette.text.secondary, whiteSpace: 'nowrap' }}>PAN Card</th>
                                      <th style={{ padding: '4px 8px', fontSize: '0.68rem', fontWeight: 700, color: theme.palette.text.secondary, whiteSpace: 'nowrap' }}>Aadhaar</th>
                                      <th style={{ padding: '4px 8px', fontSize: '0.68rem', fontWeight: 700, color: theme.palette.text.secondary, whiteSpace: 'nowrap' }}>Alt Mobile</th>
                                      <th style={{ padding: '4px 8px', fontSize: '0.68rem', fontWeight: 700, color: theme.palette.text.secondary, whiteSpace: 'nowrap' }}>Source</th>
                                      <th style={{ padding: '4px 8px', fontSize: '0.68rem', fontWeight: 700, color: theme.palette.text.secondary, whiteSpace: 'nowrap' }}>Interest to Work</th>
                                      <th style={{ padding: '4px 8px', fontSize: '0.68rem', fontWeight: 700, color: theme.palette.text.secondary, whiteSpace: 'nowrap' }}>Modified By</th>
                                      <th style={{ padding: '4px 8px', fontSize: '0.68rem', fontWeight: 700, color: theme.palette.text.secondary, whiteSpace: 'nowrap' }}>Created Date</th>
                                      <th style={{ padding: '4px 8px', fontSize: '0.68rem', fontWeight: 700, color: theme.palette.text.secondary, whiteSpace: 'nowrap' }}>Status Changed Date</th>
                                      {showActionColumn && <th style={{ padding: '4px 8px', fontSize: '0.68rem', fontWeight: 700, color: theme.palette.text.secondary, textAlign: 'center', whiteSpace: 'nowrap' }}>Actions</th>}
                                    </tr>
                                  </thead>
                                  <tbody>
                                    {jobApplicants.map((applicant: any) => (
                                      <tr key={applicant.id} style={{ borderBottom: `1px solid ${theme.palette.divider}`, whiteSpace: 'nowrap' }}>
                                        <td style={{ padding: activeRole === 'CEO' ? '2px 4px' : '4px 8px', fontSize: '0.7rem', whiteSpace: 'nowrap' }}>{applicant.id}</td>
                                        {activeRole === 'ADMIN' || activeRole === 'CEO' || activeRole === 'REPORTING_TEAM' ? (
                                          <td style={{ padding: activeRole === 'CEO' ? '2px 4px' : '4px 8px', fontSize: '0.7rem', fontWeight: 700, color: theme.palette.text.primary, whiteSpace: 'nowrap' }}>
                                            {renderCellText(applicant.candidate_name, 120)}
                                          </td>
                                        ) : (
                                          <td
                                            style={{ padding: '4px 8px', fontSize: '0.7rem', fontWeight: 700, color: theme.palette.primary.main, whiteSpace: 'nowrap', cursor: 'pointer' }}
                                            onClick={() => navigate(`/candidates/${applicant.id}/details`)}
                                          >
                                            {renderCellText(applicant.candidate_name, 120, () => navigate(`/candidates/${applicant.id}/details`))}
                                          </td>
                                        )}
                                        <td style={{ padding: activeRole === 'CEO' ? '2px 4px' : '4px 8px', fontSize: '0.7rem', whiteSpace: 'nowrap' }}>{renderCellText(applicant.candidate_email, 130)}</td>
                                        <td style={{ padding: activeRole === 'CEO' ? '2px 4px' : '4px 8px', fontSize: '0.7rem', whiteSpace: 'nowrap' }}>
                                           {(() => {
                                             const rawCode = getRemarkField(applicant.remarks, 'Job Code');
                                             const fallbackCode = getRemarkField(app.remarks, 'Job Code');
                                             const finalCode = (rawCode && rawCode !== 'N/A') ? rawCode : (fallbackCode && fallbackCode !== 'N/A' ? fallbackCode : '—');
                                             return renderCellText(finalCode, 90);
                                           })()}
                                         </td>
                                        <td style={{ padding: activeRole === 'CEO' ? '2px 4px' : '4px 8px', fontSize: '0.7rem', whiteSpace: 'nowrap' }}>{renderCellText(applicant.city, 90)}</td>
                                        <td style={{ padding: activeRole === 'CEO' ? '2px 4px' : '4px 8px', fontSize: '0.7rem', whiteSpace: 'nowrap' }}>{renderCellText(applicant.state, 90)}</td>
                                        <td style={{ padding: activeRole === 'CEO' ? '2px 4px' : '4px 8px', fontSize: '0.7rem', whiteSpace: 'nowrap' }}>
                                          <Typography
                                            variant="body2"
                                            sx={{ fontSize: '0.7rem', fontWeight: 700, color: 'primary.main', cursor: 'pointer', '&:hover': { textDecoration: 'underline' } }}
                                            onClick={(e) => {
                                              e.stopPropagation();
                                              setStatusUpdateApp(applicant);
                                              setStatusUpdateValue(applicant.status as ApplicationStatus);
                                              setPayRateInput(getRemarkField(applicant.remarks, 'Pay Rate') !== 'N/A' ? getRemarkField(applicant.remarks, 'Pay Rate') : '');
                                              setVariablePayInput(getRemarkField(applicant.remarks, 'Variable Pay') !== 'N/A' ? getRemarkField(applicant.remarks, 'Variable Pay') : '');
                                              setOfferValueInput(getRemarkField(applicant.remarks, 'Offer Value') !== 'N/A' ? getRemarkField(applicant.remarks, 'Offer Value') : '');
                                              setProfitAmountInput(getRemarkField(applicant.remarks, 'Profit Amount') !== 'N/A' ? getRemarkField(applicant.remarks, 'Profit Amount') : '');
                                              setDateOfJoinInput(getRemarkField(applicant.remarks, 'Date of Join') !== 'N/A' ? getRemarkField(applicant.remarks, 'Date of Join') : '');
                                            }}
                                          >
                                            {applicant.status}
                                          </Typography>
                                        </td>
                                        <td style={{ padding: activeRole === 'CEO' ? '2px 4px' : '4px 8px', fontSize: '0.7rem', whiteSpace: 'nowrap' }}>{renderCellText(applicant.position, 140)}</td>
                                        <td style={{ padding: activeRole === 'CEO' ? '2px 4px' : '4px 8px', fontSize: '0.7rem', whiteSpace: 'nowrap' }}>{renderCellText(applicant.recruiter || applicant.assigned_employee?.full_name || 'System', 110)}</td>
                                        <td style={{ padding: activeRole === 'CEO' ? '2px 4px' : '4px 8px', fontSize: '0.7rem', whiteSpace: 'nowrap' }}>{renderCellText(applicant.pan_card, 110)}</td>
                                        <td style={{ padding: activeRole === 'CEO' ? '2px 4px' : '4px 8px', fontSize: '0.7rem', whiteSpace: 'nowrap' }}>{renderCellText(applicant.aadhaar, 110)}</td>
                                        <td style={{ padding: activeRole === 'CEO' ? '2px 4px' : '4px 8px', fontSize: '0.7rem', whiteSpace: 'nowrap' }}>{renderCellText(applicant.alternate_mobile_number, 110)}</td>
                                        <td style={{ padding: activeRole === 'CEO' ? '2px 4px' : '4px 8px', fontSize: '0.7rem', whiteSpace: 'nowrap' }}>{renderCellText(applicant.source, 110)}</td>
                                        <td style={{ padding: activeRole === 'CEO' ? '2px 4px' : '4px 8px', fontSize: '0.7rem', whiteSpace: 'nowrap' }}>{renderCellText(applicant.interest_to_work_for_client, 110)}</td>
                                        <td style={{ padding: activeRole === 'CEO' ? '2px 4px' : '4px 8px', fontSize: '0.7rem', whiteSpace: 'nowrap' }}>{renderCellText(applicant.modified_by || 'N/A', 110)}</td>
                                        <td style={{ padding: activeRole === 'CEO' ? '2px 4px' : '4px 8px', fontSize: '0.7rem', whiteSpace: 'nowrap' }}>{formatDateDDMMYYYY(applicant.created_at)}</td>
                                        <td style={{ padding: activeRole === 'CEO' ? '2px 4px' : '4px 8px', fontSize: '0.7rem', whiteSpace: 'nowrap' }}>{formatDateDDMMYYYY(applicant.transition_dates?.[applicant.status] || applicant.updated_at)}</td>
                                        {showActionColumn && (
                                          <td style={{ padding: '4px 8px', fontSize: '0.7rem', textAlign: 'center', whiteSpace: 'nowrap' }}>
                                            <Box sx={{ display: 'flex', gap: 1.5, justifyContent: 'center' }}>
                                              <Typography
                                                variant="body2"
                                                sx={{ fontSize: '0.7rem', fontWeight: 700, color: 'primary.main', cursor: 'pointer', '&:hover': { textDecoration: 'underline' } }}
                                                onClick={(e) => {
                                                  e.stopPropagation();
                                                  navigate(`/candidates/create/${applicant.id}`);
                                                }}
                                              >
                                                Edit
                                              </Typography>
                                              {!shouldHideAction && (
                                                <Typography
                                                  variant="body2"
                                                  sx={{ fontSize: '0.7rem', fontWeight: 700, color: 'error.main', cursor: 'pointer', '&:hover': { textDecoration: 'underline' } }}
                                                  onClick={async (e) => {
                                                    e.stopPropagation();
                                                    if (window.confirm(`Are you sure you want to delete this applicant submission?`)) {
                                                      try {
                                                        await api.delete(`applications/${applicant.id}/`);
                                                        dispatch(deleteApplication(String(applicant.id)));
                                                      } catch (err) {
                                                        alert("Failed to delete application.");
                                                      }
                                                    }
                                                  }}
                                                >
                                                  Delete
                                                </Typography>
                                              )}
                                            </Box>
                                          </td>
                                        )}
                                      </tr>
                                    ))}
                                  </tbody>
                                </table>
                              )}
                            </>
                          )}

                          {/* Career Portal & LinkedIn Applicants Expandable Sections */}
                          {(() => {
                            const reqId = Number(app.id);
                            // Match portal applicants against ALL job IDs in the same group
                            // (handles duplicate job postings sharing the same Job Code)
                            const reqIds = new Set<number>(
                              (app.associated_ids || (app.associatedApps || [app]).map((a: any) => a.id))
                                .map(Number)
                                .filter((id: number) => Number.isFinite(id))
                            );
                            const jobKey = [...reqIds].sort((a, b) => a - b).join(',');

                            // Foundit applicants are loaded independently by associated job ID.
                            const founditJobKey = jobKey;
                            const founditApps = [...reqIds].flatMap(jobId => founditApplicantsByJobId[jobId] || []);
                            const uniqueFounditApps = Array.from(new Map(founditApps.map(pa => [pa.id, pa])).values());
                            const founditLoading = !!founditLoadingByJobKey[founditJobKey];
                            const founditError = founditErrorsByJobKey[founditJobKey];
                            const founditHasLoaded = !!founditLoadedJobKeys[founditJobKey];

                            // Career Portal applicants loaded per-job with database pagination
                            const careerPortalLoading = !!careerPortalLoadingByJobKey[jobKey];
                            const careerPortalError = careerPortalErrorsByJobKey[jobKey];
                            const careerPortalHasLoaded = !!careerPortalLoadedJobKeys[jobKey];
                            const careerPortalTotalCount = careerPortalCountByJobKey[jobKey] ?? 0;
                            const careerPortalPage = careerPortalPageByJobKey[jobKey] ?? 1;
                            const careerPortalPageSize = careerPortalPageSizeByJobKey[jobKey] ?? 50;
                            const careerPortalTotalPages = Math.max(1, Math.ceil(careerPortalTotalCount / careerPortalPageSize));
                            const careerPortalApps = careerPortalApplicantsByJobKey[jobKey] || [];

                            // LinkedIn applicants loaded per-job with database pagination
                            const linkedinLoading = !!linkedinLoadingByJobKey[jobKey];
                            const linkedinError = linkedinErrorsByJobKey[jobKey];
                            const linkedinHasLoaded = !!linkedinLoadedJobKeys[jobKey];
                            const linkedinTotalCount = linkedinCountByJobKey[jobKey] ?? 0;
                            const linkedinPage = linkedinPageByJobKey[jobKey] ?? 1;
                            const linkedinPageSize = linkedinPageSizeByJobKey[jobKey] ?? 50;
                            const linkedinTotalPages = Math.max(1, Math.ceil(linkedinTotalCount / linkedinPageSize));
                            const linkedinApps = linkedinApplicantsByJobKey[jobKey] || [];

                            const portalSearch = portalSearchTerms[reqId] || '';
                            const filteredPortalApps = careerPortalApps.filter(pa => {
                              if (!portalSearch.trim()) return true;
                              const q = portalSearch.toLowerCase();
                              const fullName = `${pa.first_name || ''} ${pa.last_name || ''}`.toLowerCase();
                              return (
                                fullName.includes(q) ||
                                (pa.email || '').toLowerCase().includes(q) ||
                                (pa.mobile_number || '').includes(q)
                              );
                            });

                            const linkedinSearch = linkedinSearchTerms[reqId] || '';
                            const filteredLinkedInApps = linkedinApps.filter(pa => {
                              if (!linkedinSearch.trim()) return true;
                              const q = linkedinSearch.toLowerCase();
                              const fullName = `${pa.first_name || ''} ${pa.last_name || ''}`.toLowerCase();
                              return (
                                fullName.includes(q) ||
                                (pa.email || '').toLowerCase().includes(q) ||
                                (pa.mobile_number || '').includes(q)
                              );
                            });

                            const founditSearch = founditSearchTerms[reqId] || '';
                            const filteredFounditApps = uniqueFounditApps.filter(pa => {
                              if (!founditSearch.trim()) return true;
                              const q = founditSearch.toLowerCase();
                              const fullName = `${pa.first_name || ''} ${pa.last_name || ''}`.toLowerCase();
                              return (
                                fullName.includes(q) ||
                                (pa.email || '').toLowerCase().includes(q) ||
                                (pa.mobile_number || '').includes(q)
                              );
                            });

                            const isPortalSectionExpanded = expandedPortalSections[reqId] ?? true;
                            const isLinkedInSectionExpanded = expandedLinkedInSections[reqId] ?? true;
                            const isFounditSectionExpanded = expandedFounditSections[reqId] ?? true;

                            if (applicantTypeFilter === 'ATS') return null;

                            return (
                              <>
                                {/* Career Portal Section */}
                                <Box sx={{ mt: 2.5, pt: 2, borderTop: `1px solid ${theme.palette.divider}` }}>
                                  <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', mb: 1.5, flexWrap: 'wrap', gap: 1 }}>
                                    <Box
                                      sx={{ display: 'flex', alignItems: 'center', gap: 1, cursor: 'pointer' }}
                                      onClick={() => {
                                        const willExpand = !isPortalSectionExpanded;
                                        setExpandedPortalSections(prev => ({ ...prev, [reqId]: willExpand }));
                                        if (willExpand && !careerPortalHasLoaded && !careerPortalLoading) {
                                          void fetchCareerPortalApplicantsForJobs([...reqIds], jobKey, 1, careerPortalPageSize);
                                        }
                                      }}
                                    >
                                      <Typography variant="subtitle2" sx={{ fontWeight: 800, color: 'primary.main', fontSize: '0.75rem', display: 'flex', alignItems: 'center', gap: 0.5 }}>
                                        {isPortalSectionExpanded ? '▼' : '+'} Career Portal Applicants ({careerPortalTotalCount})
                                      </Typography>
                                    </Box>

                                    {isPortalSectionExpanded && (
                                      <Box sx={{ display: 'flex', alignItems: 'center', gap: 1.5, flexWrap: 'wrap' }}>
                                        {/* Pagination Controls */}
                                        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
                                          <Button
                                            size="small"
                                            variant="outlined"
                                            disabled={careerPortalPage <= 1 || careerPortalLoading}
                                            onClick={() => void fetchCareerPortalApplicantsForJobs([...reqIds], jobKey, Math.max(1, careerPortalPage - 1), careerPortalPageSize)}
                                            sx={{ minWidth: 65, height: 26, fontSize: '0.68rem', py: 0, px: 1, textTransform: 'none' }}
                                          >
                                            Previous
                                          </Button>
                                          <Typography variant="caption" sx={{ fontSize: '0.7rem', color: 'text.secondary', whiteSpace: 'nowrap' }}>
                                            Page {careerPortalPage} of {careerPortalTotalPages} ({careerPortalTotalCount} total)
                                          </Typography>
                                          <Button
                                            size="small"
                                            variant="outlined"
                                            disabled={careerPortalPage >= careerPortalTotalPages || careerPortalLoading}
                                            onClick={() => void fetchCareerPortalApplicantsForJobs([...reqIds], jobKey, Math.min(careerPortalTotalPages, careerPortalPage + 1), careerPortalPageSize)}
                                            sx={{ minWidth: 50, height: 26, fontSize: '0.68rem', py: 0, px: 1, textTransform: 'none' }}
                                          >
                                            Next
                                          </Button>
                                          <FormControl size="small" variant="standard" sx={{ minWidth: 70 }}>
                                            <Select
                                              value={careerPortalPageSize}
                                              onChange={(e) => {
                                                const newSize = Number(e.target.value);
                                                void fetchCareerPortalApplicantsForJobs([...reqIds], jobKey, 1, newSize);
                                              }}
                                              disableUnderline
                                              sx={{ fontSize: '0.68rem', fontWeight: 600, color: 'text.secondary' }}
                                            >
                                              <MenuItem value={25} sx={{ fontSize: '0.7rem' }}>25 / page</MenuItem>
                                              <MenuItem value={50} sx={{ fontSize: '0.7rem' }}>50 / page</MenuItem>
                                              <MenuItem value={100} sx={{ fontSize: '0.7rem' }}>100 / page</MenuItem>
                                            </Select>
                                          </FormControl>
                                        </Box>

                                        {careerPortalApps.length > 0 && (
                                          <TextField
                                            size="small"
                                            placeholder="Search portal applicants (Name, Email, Mobile)..."
                                            value={portalSearch}
                                            onChange={(e) => setPortalSearchTerms(prev => ({ ...prev, [reqId]: e.target.value }))}
                                            InputProps={{
                                              startAdornment: <Search size={14} style={{ marginRight: 6, color: '#94a3b8' }} />,
                                              sx: { fontSize: '0.7rem', height: 28, borderRadius: '6px', bgcolor: 'background.paper' }
                                            }}
                                            sx={{ width: 280 }}
                                          />
                                        )}
                                      </Box>
                                    )}
                                  </Box>

                                  {isPortalSectionExpanded && (
                                    <>
                                      {careerPortalLoading ? (
                                        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, py: 1 }}>
                                          <CircularProgress size={14} color="primary" />
                                          <Typography variant="body2" sx={{ fontSize: '0.7rem', color: 'text.secondary', fontStyle: 'italic' }}>
                                            Loading Career Portal applicants...
                                          </Typography>
                                        </Box>
                                      ) : careerPortalError ? (
                                        <Alert severity="error" sx={{ my: 1, fontSize: '0.75rem' }}>
                                          {careerPortalError}
                                          <Button size="small" onClick={() => {
                                            void fetchCareerPortalApplicantsForJobs([...reqIds], jobKey, careerPortalPage, careerPortalPageSize);
                                          }}>Retry</Button>
                                        </Alert>
                                      ) : filteredPortalApps.length === 0 ? (
                                        <Typography variant="body2" sx={{ fontSize: '0.7rem', color: 'text.secondary', py: 1, fontStyle: 'italic' }}>
                                          {careerPortalTotalCount === 0
                                            ? "No candidate applications received from Company Career Portal yet."
                                            : "No portal applicants match your search keyword."}
                                        </Typography>
                                      ) : (
                                        <table style={{ width: '100%', borderCollapse: 'collapse', textAlign: 'left', backgroundColor: theme.palette.background.paper, border: `1px solid ${theme.palette.divider}`, borderRadius: '6px', overflow: 'hidden' }}>
                                          <thead>
                                            <tr style={{ borderBottom: `1px solid ${theme.palette.divider}`, backgroundColor: theme.palette.mode === 'light' ? '#f8fafc' : '#1e293b' }}>
                                              <th style={{ padding: '4px 8px', fontSize: '0.68rem', fontWeight: 700, color: theme.palette.text.secondary }}>App ID</th>
                                              <th style={{ padding: '4px 8px', fontSize: '0.68rem', fontWeight: 700, color: theme.palette.text.secondary }}>First Name</th>
                                              <th style={{ padding: '4px 8px', fontSize: '0.68rem', fontWeight: 700, color: theme.palette.text.secondary }}>Last Name</th>
                                              <th style={{ padding: '4px 8px', fontSize: '0.68rem', fontWeight: 700, color: theme.palette.text.secondary }}>AI Match Score</th>
                                              <th style={{ padding: '4px 8px', fontSize: '0.68rem', fontWeight: 700, color: theme.palette.text.secondary }}>Email</th>
                                              <th style={{ padding: '4px 8px', fontSize: '0.68rem', fontWeight: 700, color: theme.palette.text.secondary }}>Mobile</th>
                                              <th style={{ padding: '4px 8px', fontSize: '0.68rem', fontWeight: 700, color: theme.palette.text.secondary }}>Exp</th>
                                              <th style={{ padding: '4px 8px', fontSize: '0.68rem', fontWeight: 700, color: theme.palette.text.secondary }}>Qualification</th>
                                              <th style={{ padding: '4px 8px', fontSize: '0.68rem', fontWeight: 700, color: theme.palette.text.secondary }}>Current Company</th>
                                              <th style={{ padding: '4px 8px', fontSize: '0.68rem', fontWeight: 700, color: theme.palette.text.secondary }}>Current CTC</th>
                                              <th style={{ padding: '4px 8px', fontSize: '0.68rem', fontWeight: 700, color: theme.palette.text.secondary }}>Expected Pay</th>
                                              <th style={{ padding: '4px 8px', fontSize: '0.68rem', fontWeight: 700, color: theme.palette.text.secondary }}>Primary Skills</th>
                                              <th style={{ padding: '4px 8px', fontSize: '0.68rem', fontWeight: 700, color: theme.palette.text.secondary }}>City</th>
                                              <th style={{ padding: '4px 8px', fontSize: '0.68rem', fontWeight: 700, color: theme.palette.text.secondary }}>State</th>
                                              <th style={{ padding: '4px 8px', fontSize: '0.68rem', fontWeight: 700, color: theme.palette.text.secondary }}>Applied Date</th>
                                              <th style={{ padding: '4px 8px', fontSize: '0.68rem', fontWeight: 700, color: theme.palette.text.secondary }}>Resume</th>
                                              <th style={{ padding: '4px 8px', fontSize: '0.68rem', fontWeight: 700, color: theme.palette.text.secondary }}>Status</th>
                                              <th style={{ padding: '4px 8px', fontSize: '0.68rem', fontWeight: 700, color: theme.palette.text.secondary }}>Modified By</th>
                                              {activeRole === 'ADMIN' && (
                                                <th style={{ padding: '4px 8px', fontSize: '0.68rem', fontWeight: 700, color: theme.palette.text.secondary, textAlign: 'center' }}>Actions</th>
                                              )}
                                            </tr>
                                          </thead>
                                          <tbody>
                                            {filteredPortalApps.map((pa) => (
                                              <tr key={pa.id} style={{ borderBottom: `1px solid ${theme.palette.divider}`, whiteSpace: 'nowrap' }}>
                                                <td style={{ padding: '4px 8px', fontSize: '0.7rem' }}>{pa.id}</td>
                                                <td
                                                  style={{ padding: '4px 8px', fontSize: '0.7rem', fontWeight: 700, color: theme.palette.primary.main, cursor: 'pointer' }}
                                                  onClick={() => navigate(`/career-portal-candidates/${pa.id}/details`)}
                                                >
                                                  <Typography variant="body2" sx={{ fontSize: '0.7rem', fontWeight: 700, color: 'primary.main', cursor: 'pointer', '&:hover': { textDecoration: 'underline' } }}>
                                                    {pa.first_name}
                                                  </Typography>
                                                </td>
                                                <td style={{ padding: '4px 8px', fontSize: '0.7rem', fontWeight: 700 }}>{pa.last_name}</td>
                                                <td style={{ padding: '4px 8px', fontSize: '0.7rem' }}>
                                                  {pa.ai_match_score !== null && pa.ai_match_score !== undefined ? (
                                                    <Chip
                                                      label={`${pa.ai_match_score}%`}
                                                      size="small"
                                                      color={pa.ai_match_score >= 70 ? 'success' : pa.ai_match_score >= 45 ? 'warning' : 'default'}
                                                      sx={{ fontWeight: 800, fontSize: '0.68rem', height: 20 }}
                                                    />
                                                  ) : (
                                                    <Typography variant="caption" color="text.secondary">N/A</Typography>
                                                  )}
                                                </td>
                                                <td style={{ padding: '4px 8px', fontSize: '0.7rem' }}>{pa.email}</td>
                                                <td style={{ padding: '4px 8px', fontSize: '0.7rem' }}>{pa.mobile_number}</td>
                                                <td style={{ padding: '4px 8px', fontSize: '0.7rem' }}>{pa.years_of_experience} Yrs</td>
                                                <td style={{ padding: '4px 8px', fontSize: '0.7rem' }}>{pa.qualification}</td>
                                                <td style={{ padding: '4px 8px', fontSize: '0.7rem' }}>{pa.current_company}</td>
                                                <td style={{ padding: '4px 8px', fontSize: '0.7rem' }}>{pa.current_ctc}</td>
                                                <td style={{ padding: '4px 8px', fontSize: '0.7rem' }}>{pa.expected_pay}</td>
                                                <td style={{ padding: '4px 8px', fontSize: '0.7rem' }}><ExpandableSkills skills={pa.primary_skills} /></td>
                                                <td style={{ padding: '4px 8px', fontSize: '0.7rem' }}>{pa.city}</td>
                                                <td style={{ padding: '4px 8px', fontSize: '0.7rem' }}>{pa.state}</td>
                                                <td style={{ padding: '4px 8px', fontSize: '0.7rem' }}>{formatDateDDMMYYYY(pa.created_at)}</td>
                                                <td style={{ padding: '4px 8px', fontSize: '0.7rem' }}>
                                                  {pa.resume ? (
                                                    <Typography
                                                      variant="caption"
                                                      color="primary"
                                                      sx={{ fontWeight: 700, cursor: 'pointer', textDecoration: 'underline' }}
                                                      onClick={async () => {
                                                        try {
                                                          const res: any = await api.post('applications/generate-resume-url/', { url: pa.resume });
                                                          window.open(res.data.url, '_blank', 'noopener,noreferrer');
                                                        } catch (err: any) {
                                                          const errMsg = err?.response?.data?.error || err?.message || 'Unknown error';
                                                          alert(`Failed to load resume: ${errMsg}`);
                                                        }
                                                      }}
                                                    >
                                                      View Resume
                                                    </Typography>
                                                  ) : (
                                                    'N/A'
                                                  )}
                                                </td>
                                                <td style={{ padding: '2px 8px', fontSize: '0.7rem' }}>
                                                  <FormControl size="small" variant="standard" sx={{ minWidth: 110 }}>
                                                    <Select
                                                      value={pa.status || 'New'}
                                                      onChange={(e) => handleUpdatePortalApplicantStatus(pa.id, e.target.value)}
                                                      disableUnderline
                                                      sx={{ fontSize: '0.7rem', fontWeight: 700, color: 'primary.main', cursor: 'pointer' }}
                                                    >
                                                      <MenuItem value="New" sx={{ fontSize: '0.7rem' }}>New</MenuItem>
                                                      <MenuItem value="Submitted" sx={{ fontSize: '0.7rem' }}>Submitted</MenuItem>
                                                      <MenuItem value="Under Review" sx={{ fontSize: '0.7rem' }}>Under Review</MenuItem>
                                                      <MenuItem value="Interview Scheduled" sx={{ fontSize: '0.7rem' }}>Interview Scheduled</MenuItem>
                                                      <MenuItem value="Interview Completed" sx={{ fontSize: '0.7rem' }}>Interview Completed</MenuItem>
                                                      <MenuItem value="Selected" sx={{ fontSize: '0.7rem' }}>Selected</MenuItem>
                                                      <MenuItem value="Rejected" sx={{ fontSize: '0.7rem' }}>Rejected</MenuItem>
                                                      <MenuItem value="On Hold" sx={{ fontSize: '0.7rem' }}>On Hold</MenuItem>
                                                      <MenuItem value="Closed" sx={{ fontSize: '0.7rem' }}>Closed</MenuItem>
                                                    </Select>
                                                  </FormControl>
                                                </td>
                                                <td style={{ padding: '4px 8px', fontSize: '0.7rem' }}>
                                                  {pa.modified_by || 'N/A'}
                                                </td>
                                                {activeRole === 'ADMIN' && (
                                                  <td style={{ padding: '2px 8px', fontSize: '0.7rem', textAlign: 'center' }}>
                                                    <IconButton
                                                      size="small"
                                                      color="error"
                                                      onClick={() => handleDeletePortalApplicant(pa.id, `${pa.first_name} ${pa.last_name}`)}
                                                      title="Delete Portal Applicant"
                                                    >
                                                      <Trash2 size={14} />
                                                    </IconButton>
                                                  </td>
                                                )}
                                              </tr>
                                            ))}
                                          </tbody>
                                        </table>
                                      )}
                                    </>
                                  )}
                                </Box>

                                {/* LinkedIn Section */}
                                <Box sx={{ mt: 2.5, pt: 2, borderTop: `1px solid ${theme.palette.divider}` }}>
                                  <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', mb: 1.5, flexWrap: 'wrap', gap: 1 }}>
                                    <Box
                                      sx={{ display: 'flex', alignItems: 'center', gap: 1, cursor: 'pointer' }}
                                      onClick={() => {
                                        const willExpand = !isLinkedInSectionExpanded;
                                        setExpandedLinkedInSections(prev => ({ ...prev, [reqId]: willExpand }));
                                        if (willExpand && !linkedinHasLoaded && !linkedinLoading) {
                                          void fetchLinkedInApplicantsForJobs([...reqIds], jobKey, 1, linkedinPageSize);
                                        }
                                      }}
                                    >
                                      <Typography variant="subtitle2" sx={{ fontWeight: 800, color: 'primary.main', fontSize: '0.75rem', display: 'flex', alignItems: 'center', gap: 0.5 }}>
                                        {isLinkedInSectionExpanded ? '▼' : '+'} LinkedIn Applicants ({linkedinTotalCount})
                                      </Typography>
                                    </Box>

                                    {isLinkedInSectionExpanded && (
                                      <Box sx={{ display: 'flex', alignItems: 'center', gap: 1.5, flexWrap: 'wrap' }}>
                                        {/* Pagination Controls */}
                                        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
                                          <Button
                                            size="small"
                                            variant="outlined"
                                            disabled={linkedinPage <= 1 || linkedinLoading}
                                            onClick={() => void fetchLinkedInApplicantsForJobs([...reqIds], jobKey, Math.max(1, linkedinPage - 1), linkedinPageSize)}
                                            sx={{ minWidth: 65, height: 26, fontSize: '0.68rem', py: 0, px: 1, textTransform: 'none' }}
                                          >
                                            Previous
                                          </Button>
                                          <Typography variant="caption" sx={{ fontSize: '0.7rem', color: 'text.secondary', whiteSpace: 'nowrap' }}>
                                            Page {linkedinPage} of {linkedinTotalPages} ({linkedinTotalCount} total)
                                          </Typography>
                                          <Button
                                            size="small"
                                            variant="outlined"
                                            disabled={linkedinPage >= linkedinTotalPages || linkedinLoading}
                                            onClick={() => void fetchLinkedInApplicantsForJobs([...reqIds], jobKey, Math.min(linkedinTotalPages, linkedinPage + 1), linkedinPageSize)}
                                            sx={{ minWidth: 50, height: 26, fontSize: '0.68rem', py: 0, px: 1, textTransform: 'none' }}
                                          >
                                            Next
                                          </Button>
                                          <FormControl size="small" variant="standard" sx={{ minWidth: 70 }}>
                                            <Select
                                              value={linkedinPageSize}
                                              onChange={(e) => {
                                                const newSize = Number(e.target.value);
                                                void fetchLinkedInApplicantsForJobs([...reqIds], jobKey, 1, newSize);
                                              }}
                                              disableUnderline
                                              sx={{ fontSize: '0.68rem', fontWeight: 600, color: 'text.secondary' }}
                                            >
                                              <MenuItem value={25} sx={{ fontSize: '0.7rem' }}>25 / page</MenuItem>
                                              <MenuItem value={50} sx={{ fontSize: '0.7rem' }}>50 / page</MenuItem>
                                              <MenuItem value={100} sx={{ fontSize: '0.7rem' }}>100 / page</MenuItem>
                                            </Select>
                                          </FormControl>
                                        </Box>

                                        {linkedinApps.length > 0 && (
                                          <TextField
                                            size="small"
                                            placeholder="Search LinkedIn applicants (Name, Email, Mobile)..."
                                            value={linkedinSearch}
                                            onChange={(e) => setLinkedinSearchTerms(prev => ({ ...prev, [reqId]: e.target.value }))}
                                            InputProps={{
                                              startAdornment: <Search size={14} style={{ marginRight: 6, color: '#94a3b8' }} />,
                                              sx: { fontSize: '0.7rem', height: 28, borderRadius: '6px', bgcolor: 'background.paper' }
                                            }}
                                            sx={{ width: 280 }}
                                          />
                                        )}
                                      </Box>
                                    )}
                                  </Box>

                                  {isLinkedInSectionExpanded && (
                                    <>
                                      {linkedinLoading ? (
                                        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, py: 1 }}>
                                          <CircularProgress size={14} color="primary" />
                                          <Typography variant="body2" sx={{ fontSize: '0.7rem', color: 'text.secondary', fontStyle: 'italic' }}>
                                            Loading LinkedIn applicants...
                                          </Typography>
                                        </Box>
                                      ) : linkedinError ? (
                                        <Alert severity="error" sx={{ my: 1, fontSize: '0.75rem' }}>
                                          {linkedinError}
                                          <Button size="small" onClick={() => {
                                            void fetchLinkedInApplicantsForJobs([...reqIds], jobKey, linkedinPage, linkedinPageSize);
                                          }}>Retry</Button>
                                        </Alert>
                                      ) : filteredLinkedInApps.length === 0 ? (
                                        <Typography variant="body2" sx={{ fontSize: '0.7rem', color: 'text.secondary', py: 1, fontStyle: 'italic' }}>
                                          {linkedinTotalCount === 0
                                            ? "No candidate applications received from LinkedIn yet."
                                            : "No LinkedIn applicants match your search keyword."}
                                        </Typography>
                                      ) : (
                                        <table style={{ width: '100%', borderCollapse: 'collapse', textAlign: 'left', backgroundColor: theme.palette.background.paper, border: `1px solid ${theme.palette.divider}`, borderRadius: '6px', overflow: 'hidden' }}>
                                          <thead>
                                            <tr style={{ borderBottom: `1px solid ${theme.palette.divider}`, backgroundColor: theme.palette.mode === 'light' ? '#f8fafc' : '#1e293b' }}>
                                              <th style={{ padding: '4px 8px', fontSize: '0.68rem', fontWeight: 700, color: theme.palette.text.secondary }}>App ID</th>
                                              <th style={{ padding: '4px 8px', fontSize: '0.68rem', fontWeight: 700, color: theme.palette.text.secondary }}>First Name</th>
                                              <th style={{ padding: '4px 8px', fontSize: '0.68rem', fontWeight: 700, color: theme.palette.text.secondary }}>Last Name</th>
                                              <th style={{ padding: '4px 8px', fontSize: '0.68rem', fontWeight: 700, color: theme.palette.text.secondary }}>AI Match Score</th>
                                              <th style={{ padding: '4px 8px', fontSize: '0.68rem', fontWeight: 700, color: theme.palette.text.secondary }}>Email</th>
                                              <th style={{ padding: '4px 8px', fontSize: '0.68rem', fontWeight: 700, color: theme.palette.text.secondary }}>Mobile</th>
                                              <th style={{ padding: '4px 8px', fontSize: '0.68rem', fontWeight: 700, color: theme.palette.text.secondary }}>Exp</th>
                                              <th style={{ padding: '4px 8px', fontSize: '0.68rem', fontWeight: 700, color: theme.palette.text.secondary }}>Qualification</th>
                                              <th style={{ padding: '4px 8px', fontSize: '0.68rem', fontWeight: 700, color: theme.palette.text.secondary }}>Current Company</th>
                                              <th style={{ padding: '4px 8px', fontSize: '0.68rem', fontWeight: 700, color: theme.palette.text.secondary }}>Current CTC</th>
                                              <th style={{ padding: '4px 8px', fontSize: '0.68rem', fontWeight: 700, color: theme.palette.text.secondary }}>Expected Pay</th>
                                              <th style={{ padding: '4px 8px', fontSize: '0.68rem', fontWeight: 700, color: theme.palette.text.secondary }}>Primary Skills</th>
                                              <th style={{ padding: '4px 8px', fontSize: '0.68rem', fontWeight: 700, color: theme.palette.text.secondary }}>City</th>
                                              <th style={{ padding: '4px 8px', fontSize: '0.68rem', fontWeight: 700, color: theme.palette.text.secondary }}>State</th>
                                              <th style={{ padding: '4px 8px', fontSize: '0.68rem', fontWeight: 700, color: theme.palette.text.secondary }}>Applied Date</th>
                                              <th style={{ padding: '4px 8px', fontSize: '0.68rem', fontWeight: 700, color: theme.palette.text.secondary }}>Resume</th>
                                              <th style={{ padding: '4px 8px', fontSize: '0.68rem', fontWeight: 700, color: theme.palette.text.secondary }}>Status</th>
                                              <th style={{ padding: '4px 8px', fontSize: '0.68rem', fontWeight: 700, color: theme.palette.text.secondary }}>Modified By</th>
                                              {activeRole === 'ADMIN' && (
                                                <th style={{ padding: '4px 8px', fontSize: '0.68rem', fontWeight: 700, color: theme.palette.text.secondary, textAlign: 'center' }}>Actions</th>
                                              )}
                                            </tr>
                                          </thead>
                                          <tbody>
                                            {filteredLinkedInApps.map((pa) => (
                                              <tr key={pa.id} style={{ borderBottom: `1px solid ${theme.palette.divider}`, whiteSpace: 'nowrap' }}>
                                                <td style={{ padding: '4px 8px', fontSize: '0.7rem' }}>{pa.id}</td>
                                                <td
                                                  style={{ padding: '4px 8px', fontSize: '0.7rem', fontWeight: 700, color: theme.palette.primary.main, cursor: 'pointer' }}
                                                  onClick={() => navigate(`/career-portal-candidates/${pa.id}/details`)}
                                                >
                                                  <Typography variant="body2" sx={{ fontSize: '0.7rem', fontWeight: 700, color: 'primary.main', cursor: 'pointer', '&:hover': { textDecoration: 'underline' } }}>
                                                    {pa.first_name}
                                                  </Typography>
                                                </td>
                                                <td style={{ padding: '4px 8px', fontSize: '0.7rem', fontWeight: 700 }}>{pa.last_name}</td>
                                                <td style={{ padding: '4px 8px', fontSize: '0.7rem' }}>
                                                  {pa.ai_match_score !== null && pa.ai_match_score !== undefined ? (
                                                    <Chip
                                                      label={`${pa.ai_match_score}%`}
                                                      size="small"
                                                      color={pa.ai_match_score >= 70 ? 'success' : pa.ai_match_score >= 45 ? 'warning' : 'default'}
                                                      sx={{ fontWeight: 800, fontSize: '0.68rem', height: 20 }}
                                                    />
                                                  ) : (
                                                    <Typography variant="caption" color="text.secondary">N/A</Typography>
                                                  )}
                                                </td>
                                                <td style={{ padding: '4px 8px', fontSize: '0.7rem' }}>{pa.email}</td>
                                                <td style={{ padding: '4px 8px', fontSize: '0.7rem' }}>{pa.mobile_number}</td>
                                                <td style={{ padding: '4px 8px', fontSize: '0.7rem' }}>{pa.years_of_experience} Yrs</td>
                                                <td style={{ padding: '4px 8px', fontSize: '0.7rem' }}>{pa.qualification}</td>
                                                <td style={{ padding: '4px 8px', fontSize: '0.7rem' }}>{pa.current_company}</td>
                                                <td style={{ padding: '4px 8px', fontSize: '0.7rem' }}>{pa.current_ctc}</td>
                                                <td style={{ padding: '4px 8px', fontSize: '0.7rem' }}>{pa.expected_pay}</td>
                                                <td style={{ padding: '4px 8px', fontSize: '0.7rem' }}><ExpandableSkills skills={pa.primary_skills} /></td>
                                                <td style={{ padding: '4px 8px', fontSize: '0.7rem' }}>{pa.city}</td>
                                                <td style={{ padding: '4px 8px', fontSize: '0.7rem' }}>{pa.state}</td>
                                                <td style={{ padding: '4px 8px', fontSize: '0.7rem' }}>{formatDateDDMMYYYY(pa.created_at)}</td>
                                                <td style={{ padding: '4px 8px', fontSize: '0.7rem' }}>
                                                  {pa.resume ? (
                                                    <Typography
                                                      variant="caption"
                                                      color="primary"
                                                      sx={{ fontWeight: 700, cursor: 'pointer', textDecoration: 'underline' }}
                                                      onClick={async () => {
                                                        try {
                                                          const res: any = await api.post('applications/generate-resume-url/', { url: pa.resume });
                                                          window.open(res.data.url, '_blank', 'noopener,noreferrer');
                                                        } catch (err: any) {
                                                          const errMsg = err?.response?.data?.error || err?.message || 'Unknown error';
                                                          alert(`Failed to load resume: ${errMsg}`);
                                                        }
                                                      }}
                                                    >
                                                      View Resume
                                                    </Typography>
                                                  ) : (
                                                    'N/A'
                                                  )}
                                                </td>
                                                <td style={{ padding: '2px 8px', fontSize: '0.7rem' }}>
                                                  <FormControl size="small" variant="standard" sx={{ minWidth: 110 }}>
                                                    <Select
                                                      value={pa.status || 'New'}
                                                      onChange={(e) => handleUpdatePortalApplicantStatus(pa.id, e.target.value)}
                                                      disableUnderline
                                                      sx={{ fontSize: '0.7rem', fontWeight: 700, color: 'primary.main', cursor: 'pointer' }}
                                                    >
                                                      <MenuItem value="New" sx={{ fontSize: '0.7rem' }}>New</MenuItem>
                                                      <MenuItem value="Submitted" sx={{ fontSize: '0.7rem' }}>Submitted</MenuItem>
                                                      <MenuItem value="Under Review" sx={{ fontSize: '0.7rem' }}>Under Review</MenuItem>
                                                      <MenuItem value="Interview Scheduled" sx={{ fontSize: '0.7rem' }}>Interview Scheduled</MenuItem>
                                                      <MenuItem value="Interview Completed" sx={{ fontSize: '0.7rem' }}>Interview Completed</MenuItem>
                                                      <MenuItem value="Selected" sx={{ fontSize: '0.7rem' }}>Selected</MenuItem>
                                                      <MenuItem value="Rejected" sx={{ fontSize: '0.7rem' }}>Rejected</MenuItem>
                                                      <MenuItem value="On Hold" sx={{ fontSize: '0.7rem' }}>On Hold</MenuItem>
                                                      <MenuItem value="Closed" sx={{ fontSize: '0.7rem' }}>Closed</MenuItem>
                                                    </Select>
                                                  </FormControl>
                                                </td>
                                                <td style={{ padding: '4px 8px', fontSize: '0.7rem' }}>
                                                  {pa.modified_by || 'N/A'}
                                                </td>
                                                {activeRole === 'ADMIN' && (
                                                  <td style={{ padding: '2px 8px', fontSize: '0.7rem', textAlign: 'center' }}>
                                                    <IconButton
                                                      size="small"
                                                      color="error"
                                                      onClick={() => handleDeletePortalApplicant(pa.id, `${pa.first_name} ${pa.last_name}`)}
                                                      title="Delete Portal Applicant"
                                                    >
                                                      <Trash2 size={14} />
                                                    </IconButton>
                                                  </td>
                                                )}
                                              </tr>
                                            ))}
                                          </tbody>
                                        </table>
                                      )}
                                    </>
                                  )}
                                </Box>

                                {/* Foundit Section */}
                                <Box sx={{ mt: 2.5, pt: 2, borderTop: `1px solid ${theme.palette.divider}` }}>
                                  <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', mb: 1.5, flexWrap: 'wrap', gap: 1 }}>
                                    <Box
                                      sx={{ display: 'flex', alignItems: 'center', gap: 1, cursor: 'pointer' }}
                                      onClick={() => {
                                        const willExpand = !isFounditSectionExpanded;
                                        setExpandedFounditSections(prev => ({ ...prev, [reqId]: willExpand }));
                                        if (willExpand && !founditHasLoaded && !founditLoading) {
                                          void fetchFounditApplicantsForJobs([...reqIds], founditJobKey);
                                        }
                                      }}
                                    >
                                      <Typography variant="subtitle2" sx={{ fontWeight: 800, color: 'primary.main', fontSize: '0.75rem', display: 'flex', alignItems: 'center', gap: 0.5 }}>
                                        {isFounditSectionExpanded ? '▼' : '+'} Foundit Applicants ({uniqueFounditApps.length})
                                      </Typography>
                                    </Box>

                                    {isFounditSectionExpanded && (
                                      <Box sx={{ display: 'flex', alignItems: 'center', gap: 1.5, flexWrap: 'wrap' }}>
                                        {uniqueFounditApps.length > 0 && (
                                          <TextField
                                            size="small"
                                            placeholder="Search Foundit applicants (Name, Email, Mobile)..."
                                            value={founditSearch}
                                            onChange={(e) => setFounditSearchTerms(prev => ({ ...prev, [reqId]: e.target.value }))}
                                            InputProps={{
                                              startAdornment: <Search size={14} style={{ marginRight: 6, color: '#94a3b8' }} />,
                                              sx: { fontSize: '0.7rem', height: 28, borderRadius: '6px', bgcolor: 'background.paper' }
                                            }}
                                            sx={{ width: 280 }}
                                          />
                                        )}
                                      </Box>
                                    )}
                                  </Box>

                                  {isFounditSectionExpanded && (
                                    <>
                                      {founditLoading ? (
                                        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, py: 1 }}>
                                          <CircularProgress size={14} color="primary" />
                                          <Typography variant="body2" sx={{ fontSize: '0.7rem', color: 'text.secondary', fontStyle: 'italic' }}>
                                            Loading Foundit applicants...
                                          </Typography>
                                        </Box>
                                      ) : founditError ? (
                                        <Alert severity="error" sx={{ my: 1, fontSize: '0.75rem' }}>
                                          {founditError}
                                          <Button size="small" onClick={() => {
                                            setFounditLoadedJobKeys(prev => ({ ...prev, [founditJobKey]: false }));
                                            void fetchFounditApplicantsForJobs([...reqIds], founditJobKey);
                                          }}>Retry</Button>
                                        </Alert>
                                      ) : filteredFounditApps.length === 0 ? (
                                        <Typography variant="body2" sx={{ fontSize: '0.7rem', color: 'text.secondary', py: 1, fontStyle: 'italic' }}>
                                          {uniqueFounditApps.length === 0
                                            ? "No candidate applications received from Foundit yet."
                                            : "No Foundit applicants match your search keyword."}
                                        </Typography>
                                      ) : (
                                        <table style={{ width: '100%', borderCollapse: 'collapse', textAlign: 'left', backgroundColor: theme.palette.background.paper, border: `1px solid ${theme.palette.divider}`, borderRadius: '6px', overflow: 'hidden' }}>
                                          <thead>
                                            <tr style={{ borderBottom: `1px solid ${theme.palette.divider}`, backgroundColor: theme.palette.mode === 'light' ? '#f8fafc' : '#1e293b' }}>
                                              <th style={{ padding: '4px 8px', fontSize: '0.68rem', fontWeight: 700, color: theme.palette.text.secondary }}>App ID</th>
                                              <th style={{ padding: '4px 8px', fontSize: '0.68rem', fontWeight: 700, color: theme.palette.text.secondary }}>First Name</th>
                                              <th style={{ padding: '4px 8px', fontSize: '0.68rem', fontWeight: 700, color: theme.palette.text.secondary }}>Last Name</th>
                                              <th style={{ padding: '4px 8px', fontSize: '0.68rem', fontWeight: 700, color: theme.palette.text.secondary }}>AI Match Score</th>
                                              <th style={{ padding: '4px 8px', fontSize: '0.68rem', fontWeight: 700, color: theme.palette.text.secondary }}>Email</th>
                                              <th style={{ padding: '4px 8px', fontSize: '0.68rem', fontWeight: 700, color: theme.palette.text.secondary }}>Mobile</th>
                                              <th style={{ padding: '4px 8px', fontSize: '0.68rem', fontWeight: 700, color: theme.palette.text.secondary }}>Exp</th>
                                              <th style={{ padding: '4px 8px', fontSize: '0.68rem', fontWeight: 700, color: theme.palette.text.secondary }}>Qualification</th>
                                              <th style={{ padding: '4px 8px', fontSize: '0.68rem', fontWeight: 700, color: theme.palette.text.secondary }}>Current Company</th>
                                              <th style={{ padding: '4px 8px', fontSize: '0.68rem', fontWeight: 700, color: theme.palette.text.secondary }}>Current CTC</th>
                                              <th style={{ padding: '4px 8px', fontSize: '0.68rem', fontWeight: 700, color: theme.palette.text.secondary }}>Expected Pay</th>
                                              <th style={{ padding: '4px 8px', fontSize: '0.68rem', fontWeight: 700, color: theme.palette.text.secondary }}>Primary Skills</th>
                                              <th style={{ padding: '4px 8px', fontSize: '0.68rem', fontWeight: 700, color: theme.palette.text.secondary }}>City</th>
                                              <th style={{ padding: '4px 8px', fontSize: '0.68rem', fontWeight: 700, color: theme.palette.text.secondary }}>State</th>
                                              <th style={{ padding: '4px 8px', fontSize: '0.68rem', fontWeight: 700, color: theme.palette.text.secondary }}>Applied Date</th>
                                              <th style={{ padding: '4px 8px', fontSize: '0.68rem', fontWeight: 700, color: theme.palette.text.secondary }}>Resume</th>
                                              <th style={{ padding: '4px 8px', fontSize: '0.68rem', fontWeight: 700, color: theme.palette.text.secondary }}>Status</th>
                                              <th style={{ padding: '4px 8px', fontSize: '0.68rem', fontWeight: 700, color: theme.palette.text.secondary }}>Modified By</th>
                                              {activeRole === 'ADMIN' && (
                                                <th style={{ padding: '4px 8px', fontSize: '0.68rem', fontWeight: 700, color: theme.palette.text.secondary, textAlign: 'center' }}>Actions</th>
                                              )}
                                            </tr>
                                          </thead>
                                          <tbody>
                                            {filteredFounditApps.map((pa) => (
                                              <tr key={pa.id} style={{ borderBottom: `1px solid ${theme.palette.divider}`, whiteSpace: 'nowrap' }}>
                                                <td style={{ padding: '4px 8px', fontSize: '0.7rem' }}>{pa.id}</td>
                                                <td
                                                  style={{ padding: '4px 8px', fontSize: '0.7rem', fontWeight: 700, color: theme.palette.primary.main, cursor: 'pointer' }}
                                                  onClick={() => navigate(`/career-portal-candidates/${pa.id}/details`)}
                                                >
                                                  <Typography variant="body2" sx={{ fontSize: '0.7rem', fontWeight: 700, color: 'primary.main', cursor: 'pointer', '&:hover': { textDecoration: 'underline' } }}>
                                                    {pa.first_name}
                                                  </Typography>
                                                </td>
                                                <td style={{ padding: '4px 8px', fontSize: '0.7rem', fontWeight: 700 }}>{pa.last_name}</td>
                                                <td style={{ padding: '4px 8px', fontSize: '0.7rem' }}>
                                                  {pa.ai_match_score !== null && pa.ai_match_score !== undefined ? (
                                                    <Chip
                                                      label={`${pa.ai_match_score}%`}
                                                      size="small"
                                                      color={pa.ai_match_score >= 70 ? 'success' : pa.ai_match_score >= 45 ? 'warning' : 'default'}
                                                      sx={{ fontWeight: 800, fontSize: '0.68rem', height: 20 }}
                                                    />
                                                  ) : (
                                                    <Typography variant="caption" color="text.secondary">N/A</Typography>
                                                  )}
                                                </td>
                                                <td style={{ padding: '4px 8px', fontSize: '0.7rem' }}>{pa.email}</td>
                                                <td style={{ padding: '4px 8px', fontSize: '0.7rem' }}>{pa.mobile_number}</td>
                                                <td style={{ padding: '4px 8px', fontSize: '0.7rem' }}>{pa.years_of_experience} Yrs</td>
                                                <td style={{ padding: '4px 8px', fontSize: '0.7rem' }}>{pa.qualification}</td>
                                                <td style={{ padding: '4px 8px', fontSize: '0.7rem' }}>{pa.current_company}</td>
                                                <td style={{ padding: '4px 8px', fontSize: '0.7rem' }}>{pa.current_ctc}</td>
                                                <td style={{ padding: '4px 8px', fontSize: '0.7rem' }}>{pa.expected_pay}</td>
                                                <td style={{ padding: '4px 8px', fontSize: '0.7rem' }}><ExpandableSkills skills={pa.primary_skills} /></td>
                                                <td style={{ padding: '4px 8px', fontSize: '0.7rem' }}>{pa.city}</td>
                                                <td style={{ padding: '4px 8px', fontSize: '0.7rem' }}>{pa.state}</td>
                                                <td style={{ padding: '4px 8px', fontSize: '0.7rem' }}>{formatDateDDMMYYYY(pa.created_at)}</td>
                                                <td style={{ padding: '4px 8px', fontSize: '0.7rem' }}>
                                                  {pa.resume ? (
                                                    <Typography
                                                      variant="caption"
                                                      color="primary"
                                                      sx={{ fontWeight: 700, cursor: 'pointer', textDecoration: 'underline' }}
                                                      onClick={async () => {
                                                        try {
                                                          const res: any = await api.post('applications/generate-resume-url/', { url: pa.resume });
                                                          window.open(res.data.url, '_blank', 'noopener,noreferrer');
                                                        } catch (err: any) {
                                                          const errMsg = err?.response?.data?.error || err?.message || 'Unknown error';
                                                          alert(`Failed to load resume: ${errMsg}`);
                                                        }
                                                      }}
                                                    >
                                                      View Resume
                                                    </Typography>
                                                  ) : (
                                                    'N/A'
                                                  )}
                                                </td>
                                                <td style={{ padding: '2px 8px', fontSize: '0.7rem' }}>
                                                  <FormControl size="small" variant="standard" sx={{ minWidth: 110 }}>
                                                    <Select
                                                      value={pa.status || 'New'}
                                                      onChange={async (e) => {
                                                        const newStatus = e.target.value;
                                                        try {
                                                          const res = await api.patch(
                                                            `applications/career-portal-applicants/${pa.id}/`,
                                                            { status: newStatus }
                                                          );
                                                          const updated = res.data as CareerPortalApplicant;
                                                          setFounditApplicantsByJobId(prev => {
                                                            const next = { ...prev };
                                                            for (const jobId of reqIds) {
                                                              next[jobId] = (next[jobId] || []).map(item =>
                                                                item.id === pa.id ? updated : item
                                                              );
                                                            }
                                                            return next;
                                                          });
                                                        } catch (err: any) {
                                                          alert(err?.response?.data?.error || 'Failed to update Foundit applicant status.');
                                                        }
                                                      }}
                                                      disableUnderline
                                                      sx={{ fontSize: '0.7rem', fontWeight: 700, color: 'primary.main', cursor: 'pointer' }}
                                                    >
                                                      <MenuItem value="New" sx={{ fontSize: '0.7rem' }}>New</MenuItem>
                                                      <MenuItem value="Submitted" sx={{ fontSize: '0.7rem' }}>Submitted</MenuItem>
                                                      <MenuItem value="Under Review" sx={{ fontSize: '0.7rem' }}>Under Review</MenuItem>
                                                      <MenuItem value="Interview Scheduled" sx={{ fontSize: '0.7rem' }}>Interview Scheduled</MenuItem>
                                                      <MenuItem value="Interview Completed" sx={{ fontSize: '0.7rem' }}>Interview Completed</MenuItem>
                                                      <MenuItem value="Selected" sx={{ fontSize: '0.7rem' }}>Selected</MenuItem>
                                                      <MenuItem value="Rejected" sx={{ fontSize: '0.7rem' }}>Rejected</MenuItem>
                                                      <MenuItem value="On Hold" sx={{ fontSize: '0.7rem' }}>On Hold</MenuItem>
                                                      <MenuItem value="Closed" sx={{ fontSize: '0.7rem' }}>Closed</MenuItem>
                                                    </Select>
                                                  </FormControl>
                                                </td>
                                                <td style={{ padding: '4px 8px', fontSize: '0.7rem' }}>
                                                  {pa.modified_by || 'N/A'}
                                                </td>
                                                {activeRole === 'ADMIN' && (
                                                  <td style={{ padding: '2px 8px', fontSize: '0.7rem', textAlign: 'center' }}>
                                                    <IconButton
                                                      size="small"
                                                      color="error"
                                                      onClick={async () => {
                                                        const name = `${pa.first_name} ${pa.last_name}`;
                                                        if (!window.confirm(`Are you sure you want to delete the Foundit applicant "${name}"?`)) return;
                                                        try {
                                                          await api.delete(`applications/career-portal-applicants/${pa.id}/`);
                                                          setFounditApplicantsByJobId(prev => {
                                                            const next = { ...prev };
                                                            for (const jobId of reqIds) {
                                                              next[jobId] = (next[jobId] || []).filter(item => item.id !== pa.id);
                                                            }
                                                            return next;
                                                          });
                                                        } catch (err: any) {
                                                          alert(err?.response?.data?.error || 'Failed to delete Foundit applicant.');
                                                        }
                                                      }}
                                                      title="Delete Foundit Applicant"
                                                    >
                                                      <Trash2 size={14} />
                                                    </IconButton>
                                                  </td>
                                                )}
                                              </tr>
                                            ))}
                                          </tbody>
                                        </table>
                                      )}
                                    </>
                                  )}
                                </Box>
                              </>
                            );
                          })()}
                        </td>
                      </tr>
                    )}
                  </React.Fragment>
                );
              })}
              {paginatedApps.length === 0 && (
                <tr>
                  <td colSpan={shouldHideAction ? 8 : 9} style={{ padding: '48px', textAlign: 'center', color: '#64748b' }}>
                    {loading ? (
                      <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'center', gap: 1, color: 'primary.main', fontWeight: 700 }}>
                        <CircularProgress size={18} color="primary" /> Loading...
                      </Box>
                    ) : (
                      "No applications match the active filters or search terms."
                    )}
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </Box>
        <TablePagination
          rowsPerPageOptions={[25, 50, 100]}
          component="div"
          count={totalCount}
          rowsPerPage={rowsPerPage}
          page={page}
          onPageChange={(_, newPage) => setPage(newPage)}
          onRowsPerPageChange={(e) => {
            setRowsPerPage(parseInt(e.target.value, 10));
            setPage(0);
          }}
        />
      </Card>

      {/* ========================================================
          CANDIDATE DETAILS AND PIPELINE MANAGER SIDE-DRAWER
          ======================================================== */}
      <Drawer
        anchor="right"
        open={selectedApp !== null}
        onClose={() => setSelectedApp(null)}
        PaperProps={{
          sx: { width: { xs: '100%', sm: 520 }, p: 3, borderLeft: `1px solid ${theme.palette.divider}` }
        }}
      >
        {selectedApp && (
          <Box sx={{ height: '100%', display: 'flex', flexDirection: 'column' }}>
            {/* Drawer Header */}
            <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', mb: 2 }}>
              <Typography variant="h6" fontWeight={800}>
                {isEditing ? 'Edit Details' : 'Application Details'}
              </Typography>
              <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
                {!isEditing && (activeRole === 'ADMIN' || activeRole === 'CEO' || activeRole === 'TEAM_LEAD' || activeRole === 'SUB_LEAD') && (
                  <Button
                    variant="outlined"
                    size="small"
                    onClick={handleStartEdit}
                    sx={{ borderRadius: '6px', fontWeight: 700 }}
                  >
                    Edit Info
                  </Button>
                )}
                <IconButton onClick={() => {
                  setSelectedApp(null);
                  setIsEditing(false);
                }}>
                  <X size={20} />
                </IconButton>
              </Box>
            </Box>
            <Divider sx={{ mb: 2.5 }} />

            {isEditing ? (
              <Box sx={{ flexGrow: 1, overflowY: 'auto', pr: 0.5 }}>
                <Box sx={{ display: 'flex', flexDirection: 'column', gap: 2.5, mt: 1 }}>
                  <Typography variant="subtitle2" fontWeight={750} color="primary">
                    Candidate Information
                  </Typography>
                  <TextField
                    label="Candidate Name"
                    fullWidth
                    size="small"
                    value={editForm.candidateName}
                    onChange={(e) => setEditForm({ ...editForm, candidateName: e.target.value })}
                  />
                  <TextField
                    label="Candidate Email"
                    fullWidth
                    size="small"
                    value={editForm.candidateEmail}
                    onChange={(e) => setEditForm({ ...editForm, candidateEmail: e.target.value })}
                  />
                  <TextField
                    label="Candidate Phone"
                    fullWidth
                    size="small"
                    value={editForm.candidatePhone}
                    onChange={(e) => setEditForm({ ...editForm, candidatePhone: e.target.value })}
                  />
                  <Divider sx={{ my: 1 }} />
                  <Typography variant="subtitle2" fontWeight={750} color="primary">
                    Job Requirement Details
                  </Typography>
                  <TextField
                    label="Technology / Stack"
                    fullWidth
                    size="small"
                    value={editForm.technology}
                    onChange={(e) => setEditForm({ ...editForm, technology: e.target.value })}
                  />
                  <TextField
                    label="Experience (Years)"
                    type="number"
                    inputProps={{ step: '0.5', min: '0' }}
                    fullWidth
                    size="small"
                    value={editForm.experience}
                    onChange={(e) => setEditForm({ ...editForm, experience: e.target.value })}
                  />
                  <TextField
                    label="Job Description"
                    fullWidth
                    multiline
                    rows={6}
                    size="small"
                    value={editForm.description}
                    onChange={(e) => setEditForm({ ...editForm, description: e.target.value })}
                  />

                  <Box sx={{ display: 'flex', gap: 2, mt: 3, mb: 2 }}>
                    <Button
                      variant="outlined"
                      fullWidth
                      onClick={() => setIsEditing(false)}
                      sx={{ borderRadius: '8px' }}
                    >
                      Cancel
                    </Button>
                    <Button
                      variant="contained"
                      color="success"
                      fullWidth
                      onClick={handleSaveEdit}
                      sx={{ borderRadius: '8px', fontWeight: 700 }}
                    >
                      Save Changes
                    </Button>
                  </Box>
                </Box>
              </Box>
            ) : (
              <>
                {/* Position info card */}
                <Paper variant="outlined" sx={{ p: 2, mb: 3, borderRadius: '12px', bgcolor: 'action.hover' }}>
                  <Typography variant="subtitle2" fontWeight={750} color="primary" display="block">
                    {selectedApp.position}
                  </Typography>
                  <Typography variant="body2" sx={{ fontWeight: 600, mt: 0.5 }}>
                    Client: {selectedApp.client_name}
                  </Typography>
                  <Typography variant="caption" color="text.secondary" sx={{ display: 'block', mt: 1 }}>
                    Stack: {selectedApp.technology} • Req Experience: {selectedApp.experience} yrs
                  </Typography>
                </Paper>

                {/* ==========================================
                    FLOW 1: ASSOCIATE SOURCING ENTRY FORM
                    If status is New, we show a form for the associate to enter candidate details.
                    ========================================== */}
                {selectedApp.status === 'New' && (
                  <Box sx={{ flexGrow: 1, overflowY: 'auto', pr: 0.5 }}>
                    <Alert severity="info" sx={{ mb: 2.5, borderRadius: '8px' }}>
                      <strong>New requirement assigned.</strong> Sourced candidates must be added here to be submitted to this client.
                    </Alert>
                    <form onSubmit={handleSourceCandidateSubmit}>
                      <Box sx={{ display: 'flex', flexDirection: 'column', gap: 2 }}>
                        <Grid container spacing={2}>
                          <Grid item xs={6}>
                            <TextField
                              label="First Name"
                              required
                              fullWidth
                              value={candidateForm.firstName}
                              onChange={(e) => setCandidateForm({ ...candidateForm, firstName: e.target.value })}
                              size="small"
                            />
                          </Grid>
                          <Grid item xs={6}>
                            <TextField
                              label="Last Name"
                              required
                              fullWidth
                              value={candidateForm.lastName}
                              onChange={(e) => setCandidateForm({ ...candidateForm, lastName: e.target.value })}
                              size="small"
                            />
                          </Grid>
                        </Grid>
                        <TextField
                          label="Candidate Email"
                          required
                          type="email"
                          fullWidth
                          value={candidateForm.email}
                          onChange={(e) => setCandidateForm({ ...candidateForm, email: e.target.value })}
                          size="small"
                        />
                        <TextField
                          label="Candidate Phone Number"
                          required
                          fullWidth
                          value={candidateForm.phone}
                          onChange={(e) => setCandidateForm({ ...candidateForm, phone: e.target.value })}
                          placeholder="+1 (555) 019-9234"
                          size="small"
                        />
                        <TextField
                          label="Current Location"
                          required
                          fullWidth
                          value={candidateForm.location}
                          onChange={(e) => setCandidateForm({ ...candidateForm, location: e.target.value })}
                          placeholder="City, State"
                          size="small"
                        />
                        <FormControl fullWidth size="small" required>
                          <InputLabel>Work Authorization</InputLabel>
                          <Select
                            value={candidateForm.workAuth}
                            label="Work Authorization"
                            onChange={(e) => setCandidateForm({ ...candidateForm, workAuth: e.target.value })}
                          >
                            <MenuItem value="US Citizen">US Citizen</MenuItem>
                            <MenuItem value="Green Card">Green Card</MenuItem>
                            <MenuItem value="H1B">H1B</MenuItem>
                            <MenuItem value="OPT/CPT">OPT / CPT</MenuItem>
                            <MenuItem value="H4 EAD">H4 EAD</MenuItem>
                            <MenuItem value="GC EAD">GC EAD</MenuItem>
                            <MenuItem value="L2 EAD">L2 EAD</MenuItem>
                            <MenuItem value="TN Visa">TN Visa</MenuItem>
                            <MenuItem value="Other">Other / Authorized</MenuItem>
                          </Select>
                        </FormControl>
                        <TextField
                          label="Expected Salary / Rate"
                          required
                          fullWidth
                          value={candidateForm.expectedSalary}
                          onChange={(e) => setCandidateForm({ ...candidateForm, expectedSalary: e.target.value.replace(/\D/g, '') })}
                          placeholder="e.g. 110000"
                          size="small"
                        />
                        <FormControl fullWidth size="small" required>
                          <InputLabel>Notice Period</InputLabel>
                          <Select
                            value={candidateForm.noticePeriod}
                            label="Notice Period"
                            onChange={(e) => setCandidateForm({ ...candidateForm, noticePeriod: e.target.value })}
                          >
                            <MenuItem value="Immediate">Immediate / Serving Notice</MenuItem>
                            <MenuItem value="1 Week">1 Week</MenuItem>
                            <MenuItem value="2 Weeks">2 Weeks</MenuItem>
                            <MenuItem value="30 Days">30 Days</MenuItem>
                            <MenuItem value="60 Days">60 Days</MenuItem>
                            <MenuItem value="90 Days">90 Days</MenuItem>
                          </Select>
                        </FormControl>
                        <TextField
                          label="Key Skills / Tech Stack"
                          required
                          fullWidth
                          value={candidateForm.skills}
                          onChange={(e) => setCandidateForm({ ...candidateForm, skills: e.target.value })}
                          size="small"
                        />
                        <TextField
                          label="Years of Experience"
                          required
                          fullWidth
                          type="number"
                          inputProps={{ step: '0.5', min: '0' }}
                          value={candidateForm.experience}
                          onChange={(e) => setCandidateForm({ ...candidateForm, experience: e.target.value })}
                          size="small"
                        />
                        <TextField
                          label="Resume Document URL"
                          fullWidth
                          value={candidateForm.resumeLink}
                          onChange={(e) => setCandidateForm({ ...candidateForm, resumeLink: e.target.value })}
                          placeholder="Google Drive, Dropbox, etc."
                          size="small"
                        />
                        <TextField
                          label="Recruiter Name"
                          fullWidth
                          value={candidateForm.recruiter}
                          onChange={(e) => setCandidateForm({ ...candidateForm, recruiter: e.target.value })}
                          size="small"
                        />
                        <TextField
                          label="Sourcing Remarks & Evaluation Notes"
                          multiline
                          rows={3}
                          fullWidth
                          value={candidateForm.remarks}
                          onChange={(e) => setCandidateForm({ ...candidateForm, remarks: e.target.value })}
                          placeholder="Notes about candidate screening, availability, etc."
                          size="small"
                        />
                        <Button
                          variant="contained"
                          color="success"
                          type="submit"
                          fullWidth
                          sx={{ mt: 1, py: 1.2, fontWeight: 700 }}
                          startIcon={<Check size={18} />}
                        >
                          Submit Candidate
                        </Button>
                      </Box>
                    </form>
                  </Box>
                )}

                {/* ==========================================
                FLOW 2: STANDARD CANDIDATE REVIEW & TIMELINE
                If candidate is sourced, show candidate profile and pipeline updates.
                ========================================== */}
                {selectedApp.status !== 'New' && (
                  <Box sx={{ flexGrow: 1, display: 'flex', flexDirection: 'column', overflow: 'hidden' }}>

                    {/* Scrollable Content Area */}
                    <Box sx={{ flexGrow: 1, overflowY: 'auto', pr: 0.5, display: 'flex', flexDirection: 'column', gap: 3, mb: 2 }}>
                      {/* Candidate Profile Details */}
                      <Box>
                        <Typography variant="subtitle2" sx={{ fontWeight: 700, mb: 1, color: 'text.secondary' }}>
                          Candidate Profile
                        </Typography>
                        <Paper variant="outlined" sx={{ p: 2, borderRadius: '12px' }}>
                          <Box sx={{ display: 'flex', alignItems: 'center', gap: 1.5, mb: 1.5 }}>
                            <Avatar sx={{ bgcolor: 'secondary.main', width: 40, height: 40 }}>
                              {selectedApp.candidate_name?.charAt(0) || 'C'}
                            </Avatar>
                            <Box>
                              <Typography variant="body2" fontWeight={750}>{selectedApp.candidate_name}</Typography>
                              <Typography variant="caption" color="text.secondary">{selectedApp.candidate_email}</Typography>
                            </Box>
                          </Box>
                          <Typography variant="body2" sx={{ fontSize: '0.85rem' }}>
                            <strong>Phone:</strong> {selectedApp.candidate_phone}
                          </Typography>
                          <Typography variant="body2" sx={{ fontSize: '0.85rem', mt: 0.5 }}>
                            <strong>Source:</strong> {selectedApp.recruiter || 'Self'}
                          </Typography>
                        </Paper>
                      </Box>

                      {/* Pipeline Status Action Box */}
                      <Box>
                        <Typography variant="subtitle2" sx={{ fontWeight: 700, mb: 1, color: 'text.secondary' }}>
                          Transition Pipeline Status
                        </Typography>
                        <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 1 }}>
                          {getVisibleApplicantStatuses(selectedApp.status).map((statusOption) => (
                            <Chip
                              key={statusOption}
                              label={statusOption}
                              clickable
                              onClick={() => handleStatusChange(statusOption)}
                              color={selectedApp.status === statusOption ? getStatusChipColor(statusOption) : 'default'}
                              variant={selectedApp.status === statusOption ? 'filled' : 'outlined'}
                              sx={{ fontWeight: 600, fontSize: '0.75rem' }}
                            />
                          ))}
                        </Box>
                      </Box>

                      {/* Timeline Notes */}
                      <Box>
                        <Typography variant="subtitle2" sx={{ fontWeight: 700, mb: 1, color: 'text.secondary' }}>
                          Comments & Timeline History
                        </Typography>

                        <Box sx={{ display: 'flex', flexDirection: 'column', gap: 2 }}>
                          {(notes[selectedApp.id] || []).map((note) => (
                            <Box key={note.id} sx={{ display: 'flex', gap: 1.5 }}>
                              <Avatar sx={{ width: 28, height: 28, fontSize: '0.75rem', bgcolor: '#4f46e5', color: 'white' }}>
                                {note.author.full_name.charAt(0)}
                              </Avatar>
                              <Box sx={{ flexGrow: 1 }}>
                                <Paper variant="outlined" sx={{ p: 1.5, borderRadius: '10px 10px 10px 10px', bgcolor: 'background.paper' }}>
                                  <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', mb: 0.5 }}>
                                    <Typography variant="caption" fontWeight={750}>{note.author.full_name}</Typography>
                                    <Typography variant="caption" color="text.secondary">
                                      {new Date(note.created_at).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}
                                    </Typography>
                                  </Box>
                                  <Typography variant="body2" sx={{ fontSize: '0.85rem', whiteSpace: 'pre-line' }}>
                                    {note.content}
                                  </Typography>
                                </Paper>
                                <Typography variant="caption" color="text.secondary" sx={{ display: 'block', mt: 0.2, pl: 0.5 }}>
                                  {note.author.role.replace('_', ' ')}
                                </Typography>
                              </Box>
                            </Box>
                          ))}
                          {(notes[selectedApp.id] || []).length === 0 && (
                            <Box sx={{ p: 2, textAlign: 'center', color: '#94a3b8' }}>
                              <BookOpen size={24} style={{ opacity: 0.4, marginBottom: 4 }} />
                              <Typography variant="caption" display="block">No activity log entries or notes yet.</Typography>
                            </Box>
                          )}
                        </Box>
                      </Box>
                    </Box>

                    {/* Add Note Footer (Pinned at the bottom) */}
                    <Box sx={{ display: 'flex', gap: 1, pt: 1.5, borderTop: `1px solid ${theme.palette.divider}` }}>
                      <TextField
                        fullWidth
                        size="small"
                        placeholder="Type review note, feedback or remarks..."
                        value={newNoteText}
                        onChange={(e) => setNewNoteText(e.target.value)}
                      />
                      <IconButton
                        color="primary"
                        onClick={handleAddNote}
                        disabled={!newNoteText.trim()}
                        sx={{ bgcolor: 'primary.light', '&:hover': { bgcolor: 'primary.main', color: 'white' } }}
                      >
                        <MessageSquare size={16} />
                      </IconButton>
                    </Box>
                  </Box>
                )}
              </>
            )}

          </Box>
        )}
      </Drawer>

      {/* DELETE CONFIRMATION DIALOG */}
      <Dialog
        open={deleteAppConfirm !== null}
        onClose={() => setDeleteAppConfirm(null)}
        PaperProps={{
          sx: { borderRadius: '12px', p: 1 }
        }}
      >
        <DialogTitle sx={{ fontWeight: 800, pb: 1 }}>
          Confirm Deletion
        </DialogTitle>
        <DialogContent>
          <DialogContentText sx={{ mb: 2 }}>
            Are you sure you want to delete this job requirement/application? This action is permanent and cannot be undone.
          </DialogContentText>
          {deleteAppConfirm && (
            <Paper variant="outlined" sx={{ p: 2, borderRadius: '8px', bgcolor: 'action.hover' }}>
              <Typography variant="subtitle2" fontWeight={750} color="primary">
                {deleteAppConfirm.position}
              </Typography>
              <Typography variant="body2" sx={{ fontWeight: 600, mt: 0.5 }}>
                Client: {deleteAppConfirm.client_name}
              </Typography>
              {deleteAppConfirm.candidate_name && (
                <Typography variant="body2" sx={{ mt: 1 }}>
                  <strong>Candidate:</strong> {deleteAppConfirm.candidate_name}
                </Typography>
              )}
              <Typography variant="caption" color="text.secondary" display="block" sx={{ mt: 1 }}>
                Assigned Analyst: {deleteAppConfirm.assigned_employee?.full_name || 'Unassigned'}
              </Typography>
            </Paper>
          )}
        </DialogContent>
        <DialogActions sx={{ px: 3, pb: 2 }}>
          <Button
            onClick={() => setDeleteAppConfirm(null)}
            variant="outlined"
            sx={{ borderRadius: '8px' }}
          >
            Cancel
          </Button>
          <Button
            onClick={handleConfirmDelete}
            color="error"
            variant="contained"
            sx={{ borderRadius: '8px', fontWeight: 700 }}
          >
            Delete
          </Button>
        </DialogActions>
      </Dialog>

      {/* JOB STATUS UPDATE DIALOG */}
      <Dialog
        open={jobStatusUpdateApp !== null}
        onClose={() => setJobStatusUpdateApp(null)}
        PaperProps={{
          sx: { borderRadius: '12px', p: 1, minWidth: 320 }
        }}
      >
        <DialogTitle sx={{ fontWeight: 800, pb: 1 }}>
          Update Job Status
        </DialogTitle>
        <DialogContent>
          <DialogContentText sx={{ mb: 2 }}>
            Change the status of this job posting.
          </DialogContentText>
          <FormControl fullWidth size="small" sx={{ mt: 1 }}>
            <InputLabel>Job Status</InputLabel>
            <Select
              value={jobStatusUpdateValue}
              label="Job Status"
              onChange={(e) => setJobStatusUpdateValue(e.target.value)}
            >
              <MenuItem value="Active">Active</MenuItem>
              <MenuItem value="Inactive">Inactive</MenuItem>
            </Select>
          </FormControl>
        </DialogContent>
        <DialogActions sx={{ px: 3, pb: 2 }}>
          <Button
            onClick={() => setJobStatusUpdateApp(null)}
            variant="outlined"
            sx={{ borderRadius: '8px' }}
          >
            Cancel
          </Button>
          <Button
            onClick={async () => {
              if (!jobStatusUpdateApp) return;
              try {
                const idsToUpdate = jobStatusUpdateApp.associatedIds || [String(jobStatusUpdateApp.id)];
                for (const id of idsToUpdate) {
                  const targetApp = jobStatusUpdateApp.associatedApps?.find((a: any) => String(a.id) === String(id)) || jobStatusUpdateApp;
                  let currentStatus = 'Active';
                  if (targetApp.remarks && targetApp.remarks.includes('Job Status:')) {
                    const lines = targetApp.remarks.split('\n');
                    const statusLine = lines.find((l: string) => l.startsWith('Job Status:'));
                    currentStatus = statusLine ? statusLine.replace('Job Status:', '').trim() : 'Active';
                  }

                  let newRemarks = targetApp.remarks || '';
                  if (targetApp.remarks && targetApp.remarks.includes('Job Status:')) {
                    newRemarks = targetApp.remarks.replace(`Job Status: ${currentStatus}`, `Job Status: ${jobStatusUpdateValue}`);
                  } else {
                    newRemarks = `[Job Details]\nJob Status: ${jobStatusUpdateValue}\n${newRemarks}`;
                  }

                  const res = await api.patch(`applications/${id}/`, { remarks: newRemarks });
                  dispatch(updateApplication(res.data));
                }
                setJobStatusUpdateApp(null);
              } catch (err) {
                alert("Failed to update job status.");
              }
            }}
            color="success"
            variant="contained"
            sx={{ borderRadius: '8px', fontWeight: 700 }}
          >
            Save
          </Button>
        </DialogActions>
      </Dialog>

      {/* UPDATE PIPELINE STATUS DIALOG */}
      <Dialog
        open={statusUpdateApp !== null}
        onClose={() => setStatusUpdateApp(null)}
        fullWidth
        maxWidth="sm"
        PaperProps={{ sx: { borderRadius: '16px', p: 1 } }}
      >
        <DialogTitle sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', pb: 1, borderBottom: `1px solid ${theme.palette.divider}`, mb: 2 }}>
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
            <RefreshCw size={20} style={{ color: theme.palette.text.primary }} />
            <Typography variant="h6" sx={{ fontWeight: 800 }}>Update Status</Typography>
          </Box>
          <Chip
            label={statusUpdateApp?.status || 'Unknown'}
            color="primary"
            variant="outlined"
            size="small"
            sx={{ fontWeight: 700 }}
          />
        </DialogTitle>
        <DialogContent>
          {statusUpdateApp && (
            <Box sx={{ mb: 4 }}>
              <Typography variant="subtitle1" sx={{ fontWeight: 800, color: 'text.primary' }}>
                {statusUpdateApp.candidate_name || 'No Candidate Assigned'}
              </Typography>
              <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>
                {statusUpdateApp.position} @ {statusUpdateApp.client_name}
              </Typography>

              <Typography variant="overline" sx={{ fontWeight: 700, color: 'text.secondary', display: 'block', mb: 1 }}>
                STATUS
              </Typography>
              <FormControl fullWidth size="small" sx={{ mb: 3 }}>
                <Select
                  value={statusUpdateValue}
                  onChange={(e) => setStatusUpdateValue(e.target.value as ApplicationStatus)}
                  sx={{ borderRadius: '8px' }}
                >
                  {getVisibleApplicantStatuses(statusUpdateApp?.status).map((st) => (
                    <MenuItem key={st} value={st}>{st}</MenuItem>
                  ))}
                </Select>
              </FormControl>

              {(statusUpdateValue === 'Offer Sent' || statusUpdateValue === 'Placed') && (
                <Box sx={{ mb: 3, p: 2, border: `1px solid ${theme.palette.divider}`, borderRadius: '8px', bgcolor: theme.palette.mode === 'light' ? '#f8fafc' : '#0f172a' }}>
                  <Typography variant="subtitle2" sx={{ fontWeight: 800, mb: 2, color: 'primary.main' }}>
                    FINANCIAL DETAILS ({statusUpdateValue === 'Placed' ? 'PLACED' : 'REQUIRED FOR OFFER SENT'})
                  </Typography>
                  <Grid container spacing={2}>
                    <Grid item xs={12} sm={6}>
                      <TextField
                        fullWidth
                        size="small"
                        required
                        label="Pay Rate *"
                        placeholder="e.g. $50/hr or 10 LPA"
                        value={payRateInput}
                        onChange={(e) => setPayRateInput(e.target.value)}
                        InputProps={{ sx: { borderRadius: '8px' } }}
                      />
                    </Grid>
                    <Grid item xs={12} sm={6}>
                      <TextField
                        fullWidth
                        size="small"
                        label="Variable Pay (Optional)"
                        placeholder="e.g. $10/hr"
                        value={variablePayInput}
                        onChange={(e) => setVariablePayInput(e.target.value)}
                        InputProps={{ sx: { borderRadius: '8px' } }}
                      />
                    </Grid>
                    <Grid item xs={12} sm={6}>
                      <TextField
                        fullWidth
                        size="small"
                        required
                        label="Offer Value *"
                        placeholder="e.g. $10,000"
                        value={offerValueInput}
                        onChange={(e) => setOfferValueInput(e.target.value)}
                        InputProps={{ sx: { borderRadius: '8px' } }}
                      />
                    </Grid>
                    <Grid item xs={12} sm={6}>
                      <TextField
                        fullWidth
                        size="small"
                        required
                        label="Profit Amount *"
                        placeholder="e.g. $15/hr"
                        value={profitAmountInput}
                        onChange={(e) => setProfitAmountInput(e.target.value)}
                        InputProps={{ sx: { borderRadius: '8px' } }}
                      />
                    </Grid>
                    <Grid item xs={12}>
                      <TextField
                        fullWidth
                        size="small"
                        type="date"
                        label="Date of Join (Optional)"
                        InputLabelProps={{ shrink: true }}
                        value={dateOfJoinInput}
                        onChange={(e) => setDateOfJoinInput(e.target.value)}
                        InputProps={{ sx: { borderRadius: '8px' } }}
                      />
                    </Grid>
                  </Grid>
                </Box>
              )}

              <Typography variant="overline" sx={{ fontWeight: 700, color: 'text.secondary', display: 'block', mb: 1 }}>
                COMMENTS
              </Typography>
              <TextField
                fullWidth
                multiline
                rows={3}
                placeholder="Optional comments..."
                value={statusUpdateComment}
                onChange={(e) => setStatusUpdateComment(e.target.value)}
                InputProps={{ sx: { borderRadius: '8px' } }}
              />
            </Box>
          )}
        </DialogContent>
        <DialogActions sx={{ px: 3, pb: 2, justifyContent: 'flex-start' }}>
          <Button
            onClick={handleUpdateStatusSubmit}
            color="primary"
            variant="contained"
            disabled={
              (statusUpdateValue === 'Offer Sent' || statusUpdateValue === 'Placed') &&
              (!payRateInput.trim() ||
                !offerValueInput.trim() ||
                !profitAmountInput.trim() ||
                !dateOfJoinInput.trim())
            }
            startIcon={<Check size={16} />}
            sx={{ borderRadius: '8px', fontWeight: 700, px: 3 }}
          >
            Update
          </Button>
          <Button
            onClick={() => setStatusUpdateApp(null)}
            variant="outlined"
            sx={{ borderRadius: '8px', fontWeight: 600, px: 3, color: 'text.secondary', borderColor: 'divider' }}
          >
            Cancel
          </Button>
        </DialogActions>
      </Dialog>

      {/* VIEW FULL VALUE DIALOG */}
      <Dialog open={!!clickedTextValue} onClose={() => setClickedTextValue(null)}>
        <DialogTitle sx={{ fontWeight: 800, pb: 1 }}>Full Value</DialogTitle>
        <DialogContent>
          <Typography variant="body1" sx={{ wordBreak: 'break-word', userSelect: 'text' }}>
            {clickedTextValue}
          </Typography>
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setClickedTextValue(null)}>Close</Button>
        </DialogActions>
      </Dialog>
    </Box>
  );
};

