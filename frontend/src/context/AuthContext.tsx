import React, { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react';
import type { AcademicRole, FilterResult, IUserSession } from '../types/auth';
import { AuthSessionManager } from '../patterns/singleton';
import type { SecurityCheckResult, SecurityViolation } from '../patterns/proxy';
import { DEMO_ACCOUNTS, DEMO_ENABLED, DEMO_PASSWORD } from '../config/demoAccounts';
import { ClassroomAcademicFacade } from '../patterns/facade/ClassroomAcademicFacade';

import api from '../services/api';

type AuthResult = FilterResult & { session?: IUserSession };

interface AuthContextValue {
  session: IUserSession | null;
  securityViolation: SecurityViolation | null;
  isBackendConnected: boolean;
  login: (email: string, password: string) => Promise<AuthResult>;
  register: (data: {
    fullName: string;
    username: string;
    email: string;
    password: string;
    phone?: string;
    role: AcademicRole;
  }) => Promise<AuthResult>;
  sendRegistrationVerification: (email: string) => Promise<FilterResult>;
  verifyRegistrationEmail: (email: string, otp: string) => Promise<FilterResult>;
  updateProfile: (data: { fullName: string; username: string; phone?: string }) => Promise<IUserSession>;
  logout: () => Promise<void>;
  isLoggingOut: boolean;
  /** Development only: signs in as a seeded demo account. Fails in production builds. */
  switchPersona: (role: AcademicRole) => Promise<AuthResult>;
  verifyResetEmail: (email: string) => Promise<{ success: boolean; message?: string; retryAfter?: number }>;
  resetPassword: (email: string, otp: string, newPassword: string, confirmPassword: string) => Promise<{ success: boolean; message: string; retryAfter?: number }>;
  setViolation: (check: SecurityCheckResult) => void;
  clearViolation: () => void;
}

const AuthContext = createContext<AuthContextValue | undefined>(undefined);

export const AuthProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const authManager = AuthSessionManager.getInstance();
  const [session, setSession] = useState<IUserSession | null>(authManager.getCurrentSession());
  const [securityViolation, setSecurityViolation] = useState<SecurityViolation | null>(null);
  const [isBackendConnected, setIsBackendConnected] = useState<boolean>(false);
  const [isLoggingOut, setIsLoggingOut] = useState<boolean>(false);
  const isLoggingOutRef = useRef<boolean>(false);

  useEffect(() => {
    let active = true;
    const checkConnection = async () => {
      if (typeof document !== 'undefined' && document.visibilityState === 'hidden') return;
      try {
        await api.checkHealth();
        if (active) setIsBackendConnected((prev) => (prev ? prev : true));
      } catch {
        if (active) setIsBackendConnected((prev) => (prev ? false : prev));
      }
    };
    void checkConnection();
    const interval = setInterval(checkConnection, 60000);
    return () => {
      active = false;
      clearInterval(interval);
    };
  }, []);

  useEffect(() => {
    const unsubscribe = authManager.subscribe((event, updatedSession) => {
      if (event === 'logout') {
        ClassroomAcademicFacade.getInstance().clearCache();
      }
      setSession(updatedSession);
    });
    // A session restored after a reload is confirmed with the backend once.
    void authManager.revalidate();
    return () => unsubscribe();
  }, [authManager]);

  const login = useCallback(async (email: string, password: string) => {
    ClassroomAcademicFacade.getInstance().clearCache();
    const res = await authManager.login(email, password);
    if (res.session) setSession(res.session);
    return res;
  }, [authManager]);

  const register: AuthContextValue['register'] = useCallback(async (data) => {
    ClassroomAcademicFacade.getInstance().clearCache();
    const res = await authManager.register(data);
    if (res.session) setSession(res.session);
    return res;
  }, [authManager]);

  const sendRegistrationVerification = useCallback(
    (email: string) => authManager.sendRegistrationVerification(email),
    [authManager]
  );
  const verifyRegistrationEmail = useCallback(
    (email: string, otp: string) => authManager.verifyRegistrationEmail(email, otp),
    [authManager]
  );

  const updateProfile = useCallback(async (data: { fullName: string; username: string; phone?: string }) => {
    return authManager.updateProfile(data);
  }, [authManager]);

  const logout = useCallback(async () => {
    if (isLoggingOutRef.current) return;
    isLoggingOutRef.current = true;
    setIsLoggingOut(true);
    try {
      ClassroomAcademicFacade.getInstance().clearCache();
      await authManager.logout(1000);
      setSession(null);
    } finally {
      isLoggingOutRef.current = false;
      setIsLoggingOut(false);
    }
  }, [authManager]);

  const switchPersona = useCallback(async (role: AcademicRole): Promise<AuthResult> => {
    const account = DEMO_ACCOUNTS.find((item) => item.role === role);
    if (!DEMO_ENABLED || !account) {
      return { success: false, message: 'Demo accounts are only available in development builds.' };
    }
    return login(account.email, DEMO_PASSWORD);
  }, [login]);

  const setViolation = useCallback((check: SecurityCheckResult) => {
    if (!check.allowed && check.violation) {
      setSecurityViolation(check.violation);
    }
  }, []);

  const clearViolation = useCallback(() => setSecurityViolation(null), []);

  const verifyResetEmail = useCallback((email: string) => authManager.verifyResetEmail(email), [authManager]);
  const resetPassword = useCallback(
    (email: string, otp: string, newPassword: string, confirmPassword: string) =>
      authManager.resetPassword(email, otp, newPassword, confirmPassword),
    [authManager]
  );

  const value = useMemo<AuthContextValue>(
    () => ({
      session,
      securityViolation,
      isBackendConnected,
      login,
      register,
      sendRegistrationVerification,
      verifyRegistrationEmail,
      updateProfile,
      logout,
      isLoggingOut,
      switchPersona,
      verifyResetEmail,
      resetPassword,
      setViolation,
      clearViolation,
    }),
    [
      session,
      securityViolation,
      isBackendConnected,
      login,
      register,
      sendRegistrationVerification,
      verifyRegistrationEmail,
      updateProfile,
      logout,
      isLoggingOut,
      switchPersona,
      verifyResetEmail,
      resetPassword,
      setViolation,
      clearViolation,
    ]
  );

  return (
    <AuthContext.Provider value={value}>
      {children}
    </AuthContext.Provider>
  );
};

export const useAuth = (): AuthContextValue => {
  const ctx = useContext(AuthContext);
  if (!ctx) {
    throw new Error('useAuth must be used within an AuthProvider');
  }
  return ctx;
};
