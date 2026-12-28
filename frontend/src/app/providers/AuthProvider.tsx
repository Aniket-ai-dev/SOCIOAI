import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useState,
  type ReactNode,
} from "react";
import { clearFirebaseClientSession } from "../../auth/firebaseClient";
import { ApiError, setCsrfToken, socioApi } from "../../services/api";
import type { AuthProviders, UserPreferences, UserProfile } from "../../types/domain";

interface AuthContextValue {
  loading: boolean;
  providers: AuthProviders | null;
  user: UserProfile | null;
  preferences: UserPreferences;
  refreshMe: () => Promise<void>;
  exchangeFirebaseToken: (idToken: string) => Promise<void>;
  linkFirebaseToken: (idToken: string) => Promise<string[]>;
  devLogin: (displayName: string, email: string, avatarId?: string) => Promise<void>;
  logout: () => Promise<void>;
  logoutAll: () => Promise<void>;
  updatePreferences: (patch: Partial<UserPreferences>) => Promise<void>;
}

const DEFAULT_PREFS: UserPreferences = {
  reduced_motion: false,
  low_performance: false,
  sound_enabled: false,
  onboarding_step: "welcome",
};

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [loading, setLoading] = useState(true);
  const [providers, setProviders] = useState<AuthProviders | null>(null);
  const [user, setUser] = useState<UserProfile | null>(null);
  const [preferences, setPreferences] = useState<UserPreferences>(DEFAULT_PREFS);

  const refreshMe = useCallback(async () => {
    try {
      const me = await socioApi.me();
      setCsrfToken(me.csrf_token);
      setUser(me);
      if (me.preferences) setPreferences(me.preferences);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        setCsrfToken("");
        setUser(null);
      }
    }
  }, []);

  useEffect(() => {
    let active = true;
    (async () => {
      try {
        const prov = await socioApi.authProviders();
        if (active) setProviders(prov);
      } catch {
        // leave null
      }
      await refreshMe();
      if (active) setLoading(false);
    })();
    return () => {
      active = false;
    };
  }, [refreshMe]);

  useEffect(() => {
    document.documentElement.dataset.reducedMotion = preferences.reduced_motion
      ? "true"
      : "false";
  }, [preferences.reduced_motion]);

  const exchangeFirebaseToken = useCallback(
    async (idToken: string) => {
      const res = await socioApi.firebaseSession(idToken);
      setCsrfToken(res.user.csrf_token);
      await clearFirebaseClientSession();
      await refreshMe();
    },
    [refreshMe],
  );

  const linkFirebaseToken = useCallback(
    async (idToken: string) => {
      const res = await socioApi.linkFirebaseMethod(idToken);
      await clearFirebaseClientSession();
      await refreshMe();
      return res.linked_methods;
    },
    [refreshMe],
  );

  const devLogin = useCallback(
    async (displayName: string, email: string, avatarId = "mayor_teal") => {
      const res = await socioApi.devLogin({ display_name: displayName, email, avatar_id: avatarId });
      setCsrfToken(res.user.csrf_token);
      await refreshMe();
    },
    [refreshMe],
  );

  const logout = useCallback(async () => {
    try {
      await socioApi.logout();
    } finally {
      await clearFirebaseClientSession();
      setCsrfToken("");
      setUser(null);
    }
  }, []);

  const logoutAll = useCallback(async () => {
    try {
      await socioApi.logoutAll();
    } finally {
      await clearFirebaseClientSession();
      setCsrfToken("");
      setUser(null);
    }
  }, []);

  const updatePreferences = useCallback(async (patch: Partial<UserPreferences>) => {
    const updated = await socioApi.updatePreferences(patch);
    setPreferences(updated);
  }, []);

  return (
    <AuthContext.Provider
      value={{
        loading,
        providers,
        user,
        preferences,
        refreshMe,
        exchangeFirebaseToken,
        linkFirebaseToken,
        devLogin,
        logout,
        logoutAll,
        updatePreferences,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside AuthProvider");
  return ctx;
}
