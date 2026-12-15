import { test, describe } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);

const userManagementPath = path.resolve(__dirname, '../src/pages/UserManagement.tsx');
const appPath = path.resolve(__dirname, '../src/App.tsx');

describe('Admin Reset Password UI & Redemption Flow Regression Tests', () => {
  const userMgmtContent = fs.readFileSync(userManagementPath, 'utf-8');
  const appContent = fs.readFileSync(appPath, 'utf-8');

  test('UserManagement calls authenticated admin-reset-password endpoint without client-side fake passwords', () => {
    assert.ok(
      !userMgmtContent.includes('Math.random()'),
      'UserManagement must not generate client-side random temporary passwords'
    );
    assert.match(
      userMgmtContent,
      /api\.post\(`users\/\$\{encodeURIComponent\(resetConfirmUser\.id\)\}\/admin-reset-password\/`/,
      'UserManagement must post to the authenticated admin-reset-password API endpoint'
    );
  });

  test('UserManagement shows confirmation dialog, prevents duplicate clicks, and displays errors', () => {
    assert.ok(
      userMgmtContent.includes('Confirm Password Reset'),
      'Confirmation dialog title must be present'
    );
    assert.ok(
      userMgmtContent.includes('resetConfirmUser?.full_name') &&
        userMgmtContent.includes('resetConfirmUser?.email'),
      'Confirmation dialog must identify the selected associate'
    );
    assert.ok(
      userMgmtContent.includes('if (!resetConfirmUser || resettingPassword) return;'),
      'Confirm handler must block duplicate submissions while pending'
    );
    assert.ok(
      userMgmtContent.includes('disabled={resettingPassword}'),
      'Dialog actions and reset trigger must be disabled while request is pending'
    );
    assert.ok(
      userMgmtContent.includes('setResetError(detail)'),
      'Reset errors must be captured and displayed clearly'
    );
  });

  test('Admin reset explains the temporary password and has no public reset page', () => {
    assert.ok(userMgmtContent.includes('Reset & Email Password'));
    assert.ok(userMgmtContent.includes('Their current password and sessions will stop working'));
    assert.ok(!appContent.includes('path="/reset-password"'));
  });
});
