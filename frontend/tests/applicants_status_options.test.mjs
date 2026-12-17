import { test, describe } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import {
  APPLICANTS_ONLY_CHANGE_STATUS_OPTIONS,
  canAssignRestrictedApplicantStatuses,
  getApplicantsChangeStatusOptions,
  getApplicantsPageStatusLabel,
  getVisibleApplicantStatuses,
} from '../src/utils/statusVisibility.ts';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);

const EXPECTED_EIGHT_OPTIONS = [
  'Screen reject',
  'Candidate drop',
  'L1 scheduled',
  'L1 selected',
  'L1 rejected',
  'L2 scheduled',
  'L2 selected',
  'L2 rejected',
];

const ALLOWED_ROLES = ['TEAM_LEAD', 'SUB_LEAD'];
const DENIED_ROLES = [
  'ADMIN',
  'CEO',
  'SENIOR_MANAGER',
  'JUNIOR_MANAGER',
  'SENIOR_ANALYST',
  'ASSOCIATE_ANALYST',
  'REPORTING_TEAM',
  undefined,
  null,
  '',
];

describe('Applicants Change Status Dropdown Scope & Role Visibility', () => {
  test('APPLICANTS_ONLY_CHANGE_STATUS_OPTIONS matches the eight exact labels', () => {
    assert.deepEqual(APPLICANTS_ONLY_CHANGE_STATUS_OPTIONS, EXPECTED_EIGHT_OPTIONS);
  });

  test('canAssignRestrictedApplicantStatuses allows only TEAM_LEAD and SUB_LEAD', () => {
    for (const role of ALLOWED_ROLES) {
      assert.equal(canAssignRestrictedApplicantStatuses(role), true, `${role} should be allowed`);
    }
    for (const role of DENIED_ROLES) {
      assert.equal(canAssignRestrictedApplicantStatuses(role), false, `${String(role)} must be denied`);
    }
  });

  test('getApplicantsChangeStatusOptions exposes all eight options to TEAM_LEAD and SUB_LEAD while preserving visibility rules', () => {
    for (const role of ALLOWED_ROLES) {
      const preOfferOptions = getApplicantsChangeStatusOptions('Submitted', role);
      assert.deepEqual(preOfferOptions, [
        'New',
        'Submitted',
        'Under Review',
        'Interview Scheduled',
        'Interview Completed',
        'On Hold',
        'Offer Sent',
        'Selected',
        'Rejected',
        ...EXPECTED_EIGHT_OPTIONS,
      ]);

      // When currently on one of the 8 new statuses, final post-offer statuses stay hidden
      const l1Options = getApplicantsChangeStatusOptions('L1 scheduled', role);
      assert.ok(l1Options.includes('L1 scheduled'));
      assert.ok(!l1Options.includes('Offer Accepted'));
      assert.ok(!l1Options.includes('Placed'));

      // Reaching Offer Sent still unlocks the 4 final statuses alongside all 8 new options
      const postOfferOptions = getApplicantsChangeStatusOptions('Offer Sent', role);
      assert.ok(postOfferOptions.includes('Offer Accepted'));
      assert.ok(postOfferOptions.includes('Offer Rejected'));
      assert.ok(postOfferOptions.includes('Closed'));
      assert.ok(postOfferOptions.includes('Placed'));
      for (const label of EXPECTED_EIGHT_OPTIONS) {
        assert.ok(postOfferOptions.includes(label), `Missing ${label} after Offer Sent for ${role}`);
      }
    }
  });

  test('getApplicantsChangeStatusOptions omits all eight options for non-lead roles even on restricted or post-offer apps', () => {
    for (const role of DENIED_ROLES) {
      for (const current of ['Submitted', 'Offer Sent', 'L1 scheduled', 'Screen reject']) {
        const options = getApplicantsChangeStatusOptions(current, role);
        assert.deepEqual(options, getVisibleApplicantStatuses(current));
        for (const label of EXPECTED_EIGHT_OPTIONS) {
          assert.ok(!options.includes(label), `${String(role)} must not see ${label}`);
        }
      }
    }
  });

  test('shared getVisibleApplicantStatuses excludes all eight Applicants-only options', () => {
    for (const current of ['New', 'Submitted', 'Offer Sent', 'Placed']) {
      const visible = getVisibleApplicantStatuses(current);
      for (const label of EXPECTED_EIGHT_OPTIONS) {
        assert.ok(!visible.includes(label), `Shared helper must not expose ${label}`);
      }
    }
  });

  test('new options are wired only to Applications.tsx Change Status dialog with activeRole and omitted elsewhere', () => {
    const applicationsSrc = fs.readFileSync(
      path.resolve(__dirname, '../src/pages/Applications.tsx'),
      'utf-8'
    );
    const jobPostingsSrc = fs.readFileSync(
      path.resolve(__dirname, '../src/pages/JobPostings.tsx'),
      'utf-8'
    );
    const dashboardSrc = fs.readFileSync(
      path.resolve(__dirname, '../src/pages/Dashboard.tsx'),
      'utf-8'
    );
    const leadDashboardSrc = fs.readFileSync(
      path.resolve(__dirname, '../src/pages/dashboards/LeadDashboard.tsx'),
      'utf-8'
    );
    const viewCandidatesSrc = fs.readFileSync(
      path.resolve(__dirname, '../src/pages/ViewCandidates.tsx'),
      'utf-8'
    );

    // Applications.tsx Change Status dialog uses page-specific helper scoped by activeRole
    assert.match(
      applicationsSrc,
      /getApplicantsChangeStatusOptions\(statusUpdateApp\?\.status,\s*activeRole\)/
    );

    // Applicant filter dropdown in Applications.tsx does not contain any of the 8 new options
    const filterSection = applicationsSrc.slice(
      applicationsSrc.indexOf('<InputLabel>Pipeline Status</InputLabel>'),
      applicationsSrc.indexOf('Filter by Team')
    );
    for (const label of EXPECTED_EIGHT_OPTIONS) {
      assert.ok(!filterSection.includes(label), `Applicants filter must not include ${label}`);
    }

    // LeadDashboard dialog keeps using shared getVisibleApplicantStatuses
    assert.match(
      leadDashboardSrc,
      /getVisibleApplicantStatuses\(statusUpdateApp\?\.status\)/
    );

    // Job Postings, Dashboard, LeadDashboard, ViewCandidates (and external inbox) remain scoped out
    for (const otherSrc of [jobPostingsSrc, dashboardSrc, leadDashboardSrc, viewCandidatesSrc]) {
      assert.ok(!otherSrc.includes('getApplicantsChangeStatusOptions'));
      for (const label of EXPECTED_EIGHT_OPTIONS) {
        assert.ok(!otherSrc.includes(label), `Non-Applicants page must not include ${label}`);
      }
    }
  });

  test('getApplicantsPageStatusLabel maps Submitted and Selected only while keeping L1/L2 selected and case-sensitive values unchanged', () => {
    assert.equal(getApplicantsPageStatusLabel('Submitted'), 'Submitted to Client');
    assert.equal(getApplicantsPageStatusLabel('Selected'), 'Final Select');

    // Exact match only; L1 selected / L2 selected and other statuses remain unchanged
    assert.equal(getApplicantsPageStatusLabel('L1 selected'), 'L1 selected');
    assert.equal(getApplicantsPageStatusLabel('L2 selected'), 'L2 selected');
    assert.equal(getApplicantsPageStatusLabel('submitted'), 'submitted');
    assert.equal(getApplicantsPageStatusLabel('selected'), 'selected');
    assert.equal(getApplicantsPageStatusLabel('Placed'), 'Placed');
    assert.equal(getApplicantsPageStatusLabel('Offer Sent'), 'Offer Sent');
    assert.equal(getApplicantsPageStatusLabel(''), '');
    assert.equal(getApplicantsPageStatusLabel(null), '');
    assert.equal(getApplicantsPageStatusLabel(undefined), '');

    // Underlying option values remain Submitted and Selected regardless of role
    for (const role of [...ALLOWED_ROLES, 'ADMIN', 'ASSOCIATE_ANALYST']) {
      const options = getApplicantsChangeStatusOptions('Submitted', role);
      assert.ok(options.includes('Submitted'));
      assert.ok(options.includes('Selected'));
      assert.ok(!options.includes('Submitted to Client'));
      assert.ok(!options.includes('Final Select'));
      assert.equal(options.includes('L1 selected'), ALLOWED_ROLES.includes(role));
      assert.equal(options.includes('L2 selected'), ALLOWED_ROLES.includes(role));
    }
  });

  test('Applicants page displays Submitted to Client and Final Select while preserving stored API values and leaving other pages unchanged', () => {
    const applicationsSrc = fs.readFileSync(
      path.resolve(__dirname, '../src/pages/Applications.tsx'),
      'utf-8'
    );

    // Status filter keeps API option values Submitted and Selected with updated display labels
    assert.match(applicationsSrc, /<MenuItem value="Submitted">Submitted to Client<\/MenuItem>/);
    assert.match(applicationsSrc, /<MenuItem value="Selected">Final Select<\/MenuItem>/);

    // Table cell, expanded Submissions sub-table, dialog badge chip, Select renderValue, and MenuItem label use helper
    assert.match(applicationsSrc, /\{getApplicantsPageStatusLabel\(app\.status\)\}/);
    assert.match(applicationsSrc, /\{getApplicantsPageStatusLabel\(sub\.status\)\}/);
    assert.match(applicationsSrc, /statusUpdateApp\?\.status \? getApplicantsPageStatusLabel\(statusUpdateApp\.status\)/);
    assert.match(applicationsSrc, /getApplicantsPageStatusLabel\(selected as string\)/);
    assert.match(applicationsSrc, /<MenuItem key=\{st\} value=\{st\}>\{getApplicantsPageStatusLabel\(st\)\}<\/MenuItem>/);

    // API writes and transition Note payloads continue using stored statusUpdateValue
    assert.match(applicationsSrc, /const patchPayload: any = \{ status: statusUpdateValue \};/);
    assert.match(applicationsSrc, /content: `Status updated to \$\{statusUpdateValue\}\.\$\{commentMsg\}`/);

    // Non-Applicants pages must not use Applicants display labels or helper
    const nonApplicantsFiles = [
      '../src/pages/JobPostings.tsx',
      '../src/pages/Dashboard.tsx',
      '../src/pages/ViewCandidates.tsx',
      '../src/pages/Placements.tsx',
      '../src/pages/CareerPortalCandidateDetails.tsx',
      '../src/pages/dashboards/LeadDashboard.tsx',
      '../src/pages/dashboards/AssociateDashboard.tsx',
      '../src/pages/dashboards/DrillDownPage.tsx',
      '../src/pages/dashboards/AdminDashboard.tsx',
      '../src/pages/dashboards/PipelineKPIs.tsx',
    ];
    for (const relPath of nonApplicantsFiles) {
      const src = fs.readFileSync(path.resolve(__dirname, relPath), 'utf-8');
      assert.ok(!src.includes('getApplicantsPageStatusLabel'), `${relPath} must not use getApplicantsPageStatusLabel`);
      assert.ok(!src.includes('Submitted to Client'), `${relPath} must not contain Submitted to Client`);
      assert.ok(!src.includes('Final Select'), `${relPath} must not contain Final Select`);
    }
  });
});
