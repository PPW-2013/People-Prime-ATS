import React, { useEffect, useState } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import {
  Alert,
  Box,
  Button,
  Card,
  CardContent,
  CircularProgress,
  IconButton,
  InputAdornment,
  TextField,
  Toolbar,
  Typography,
  useTheme
} from '@mui/material';
import { Eye, EyeOff, Lock, Moon, Sun } from 'lucide-react';
import { publicApi } from '../services/api';

interface ResetPasswordProps {
  themeMode: 'light' | 'dark';
  toggleTheme: () => void;
}

export const ResetPassword: React.FC<ResetPasswordProps> = ({ themeMode, toggleTheme }) => {
  const navigate = useNavigate();
  const theme = useTheme();
  const location = useLocation();

  const hashParams = new URLSearchParams(
    location.hash.startsWith('#') ? location.hash.slice(1) : location.hash
  );
  const uid = hashParams.get('uid') || '';
  const token = hashParams.get('token') || '';
  const isDark = themeMode === 'dark';

  const [validating, setValidating] = useState(true);
  const [linkValid, setLinkValid] = useState(false);
  const [linkError, setLinkError] = useState('');
  const [targetEmail, setTargetEmail] = useState('');

  const [newPassword, setNewPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [showNewPassword, setShowNewPassword] = useState(false);
  const [showConfirmPassword, setShowConfirmPassword] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState('');
  const [resetComplete, setResetComplete] = useState(false);

  useEffect(() => {
    let active = true;
    if (!uid || !token) {
      setValidating(false);
      setLinkValid(false);
      setLinkError('This password reset link is invalid or incomplete.');
      return;
    }

    publicApi
      .post('auth/reset-password/validate/', { uid, token })
      .then((res) => {
        if (!active) return;
        setLinkValid(true);
        setTargetEmail(res.data?.email || '');
      })
      .catch((err) => {
        if (!active) return;
        const msg =
          err?.response?.data?.detail ||
          'This password reset link is invalid or has expired.';
        setLinkValid(false);
        setLinkError(msg);
      })
      .finally(() => {
        if (active) setValidating(false);
      });

    return () => {
      active = false;
    };
  }, [uid, token]);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (submitting) return;

    setSubmitError('');
    if (newPassword.length < 8) {
      setSubmitError('Password must be at least 8 characters long.');
      return;
    }
    if (newPassword !== confirmPassword) {
      setSubmitError('Passwords do not match.');
      return;
    }

    setSubmitting(true);
    try {
      await publicApi.post('auth/reset-password/confirm/', {
        uid,
        token,
        new_password: newPassword,
        confirm_password: confirmPassword,
      });
      setResetComplete(true);
    } catch (err: any) {
      const data = err?.response?.data;
      let msg = 'Failed to reset password. Please request a new reset link.';
      if (data?.detail) {
        msg = data.detail;
      } else if (Array.isArray(data?.new_password) && data.new_password.length > 0) {
        msg = data.new_password.join(' ');
      } else if (Array.isArray(data?.confirm_password) && data.confirm_password.length > 0) {
        msg = data.confirm_password.join(' ');
      }
      setSubmitError(msg);
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <Box
      sx={{
        minHeight: '100vh',
        display: 'flex',
        flexDirection: 'column',
        alignItems: 'center',
        justifyContent: 'center',
        background: isDark
          ? 'linear-gradient(135deg, #090d16 0%, #0b1528 50%, #001a4e 100%)'
          : 'linear-gradient(135deg, #f1f5f9 0%, #e2e8f0 100%)',
        pt: { xs: 10, sm: 12 },
        pb: { xs: 4, sm: 6 },
        px: 2,
      }}
    >
      <Box
        sx={{
          width: '100%',
          position: 'fixed',
          top: 0,
          right: 0,
          left: 0,
          zIndex: theme.zIndex.drawer + 2,
          borderBottom: '1px solid rgba(255, 255, 255, 0.1)',
          backgroundColor: '#001a4eDA',
          backdropFilter: 'blur(10px)',
        }}
      >
        <Toolbar sx={{ px: { xs: 2, sm: 4 }, minHeight: { xs: '68px', sm: '80px' }, display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
          <IconButton onClick={() => navigate('/login')} sx={{ p: 0 }}>
            <Box
              component="img"
              src="/logo.png"
              alt="People Prime Worldwide"
              sx={{ height: { xs: 36, sm: 46 }, width: 'auto', display: 'block', objectFit: 'contain' }}
            />
          </IconButton>
          <IconButton
            onClick={toggleTheme}
            sx={{
              border: '1px solid rgba(255, 255, 255, 0.15)',
              borderRadius: '10px',
              p: 1.25,
              color: 'white',
            }}
          >
            {themeMode === 'light' ? <Moon size={20} /> : <Sun size={20} />}
          </IconButton>
        </Toolbar>
      </Box>

      <Card
        sx={{
          maxWidth: 440,
          width: '100%',
          borderRadius: '20px',
          boxShadow: isDark ? '0 20px 40px rgba(0,0,0,0.4)' : '0 20px 40px rgba(0,0,0,0.08)',
          border: isDark ? '1px solid rgba(255, 255, 255, 0.1)' : '1px solid rgba(0, 0, 0, 0.06)',
        }}
      >
        <CardContent sx={{ p: { xs: 3, sm: 4 } }}>
          <Typography variant="h5" sx={{ fontWeight: 800, mb: 1, textAlign: 'center' }}>
            Set New Password
          </Typography>

          {validating ? (
            <Box sx={{ py: 4, display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 2 }}>
              <CircularProgress size={28} />
              <Typography variant="body2" color="text.secondary">
                Verifying your reset link...
              </Typography>
            </Box>
          ) : resetComplete ? (
            <Box sx={{ mt: 2 }}>
              <Alert severity="success" sx={{ mb: 3, borderRadius: '8px' }}>
                Your password has been updated. You can now sign in with your new password.
              </Alert>
              <Button
                fullWidth
                variant="contained"
                onClick={() => navigate('/login', { replace: true })}
                sx={{ py: 1.25, borderRadius: '10px', fontWeight: 700 }}
              >
                Go to Sign In
              </Button>
            </Box>
          ) : !linkValid ? (
            <Box sx={{ mt: 2 }}>
              <Alert severity="error" sx={{ mb: 3, borderRadius: '8px' }}>
                {linkError}
              </Alert>
              <Typography variant="body2" color="text.secondary" sx={{ mb: 2.5, textAlign: 'center' }}>
                Please contact your ATS administrator to request a fresh reset link.
              </Typography>
              <Button
                fullWidth
                variant="outlined"
                onClick={() => navigate('/login', { replace: true })}
                sx={{ py: 1.25, borderRadius: '10px', fontWeight: 700 }}
              >
                Back to Sign In
              </Button>
            </Box>
          ) : (
            <>
              <Typography variant="body2" color="text.secondary" sx={{ mb: 3, textAlign: 'center' }}>
                Choose a new password for <strong>{targetEmail}</strong>
              </Typography>

              {submitError && (
                <Alert severity="error" sx={{ mb: 2.5, borderRadius: '8px' }}>
                  {submitError}
                </Alert>
              )}

              <form onSubmit={handleSubmit}>
                <Box sx={{ display: 'flex', flexDirection: 'column', gap: 2.5 }}>
                  <TextField
                    fullWidth
                    label="New Password"
                    type={showNewPassword ? 'text' : 'password'}
                    value={newPassword}
                    onChange={(e) => setNewPassword(e.target.value)}
                    helperText="Minimum 8 characters"
                    required
                    InputProps={{
                      startAdornment: (
                        <InputAdornment position="start">
                          <Lock size={18} />
                        </InputAdornment>
                      ),
                      endAdornment: (
                        <InputAdornment position="end">
                          <IconButton onClick={() => setShowNewPassword((prev) => !prev)}>
                            {showNewPassword ? <EyeOff size={18} /> : <Eye size={18} />}
                          </IconButton>
                        </InputAdornment>
                      ),
                    }}
                  />

                  <TextField
                    fullWidth
                    label="Confirm New Password"
                    type={showConfirmPassword ? 'text' : 'password'}
                    value={confirmPassword}
                    onChange={(e) => setConfirmPassword(e.target.value)}
                    required
                    InputProps={{
                      startAdornment: (
                        <InputAdornment position="start">
                          <Lock size={18} />
                        </InputAdornment>
                      ),
                      endAdornment: (
                        <InputAdornment position="end">
                          <IconButton onClick={() => setShowConfirmPassword((prev) => !prev)}>
                            {showConfirmPassword ? <EyeOff size={18} /> : <Eye size={18} />}
                          </IconButton>
                        </InputAdornment>
                      ),
                    }}
                  />

                  <Button
                    fullWidth
                    type="submit"
                    variant="contained"
                    size="large"
                    disabled={submitting}
                    sx={{ py: 1.4, borderRadius: '10px', fontWeight: 700 }}
                  >
                    {submitting ? (
                      <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
                        <CircularProgress size={18} color="inherit" /> Updating...
                      </Box>
                    ) : (
                      'Update Password'
                    )}
                  </Button>
                </Box>
              </form>
            </>
          )}
        </CardContent>
      </Card>
    </Box>
  );
};
