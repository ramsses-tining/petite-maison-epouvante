import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
} from "react";
import Keycloak from "keycloak-js";

const runtimeConfig = typeof window !== "undefined" ? window.__PME_CONFIG__ || {} : {};
const configuredFrontendUrl = (
  runtimeConfig.frontendPublicUrl ||
  import.meta.env.VITE_FRONTEND_PUBLIC_URL ||
  ""
).replace(/\/+$/, "");
const configuredKeycloakUrl = (
  runtimeConfig.keycloakUrl ||
  import.meta.env.VITE_KEYCLOAK_URL ||
  "http://localhost:8081"
).replace(/\/+$/, "");

function frontendOrigin() {
  if (configuredFrontendUrl) return configuredFrontendUrl;
  if (typeof window !== "undefined" && window.location?.origin) return window.location.origin;
  return "http://localhost:5173";
}

function frontendRedirectUri() {
  return `${frontendOrigin()}/`;
}

function silentCheckSsoRedirectUri() {
  return `${frontendOrigin()}/silent-check-sso.html`;
}

const keycloak = new Keycloak({
  url: configuredKeycloakUrl,
  realm: "pme",
  clientId: "pme-web",
});

const AuthContext = createContext(null);
let keycloakInitPromise = null;

function readUsername() {
  const value = keycloak.tokenParsed?.preferred_username;
  return typeof value === "string" ? value : null;
}

export function AuthProvider({ children }) {
  const [session, setSession] = useState({
    ready: false,
    authenticated: false,
    username: null,
    error: null,
  });

  useEffect(() => {
    let active = true;

    const refreshSession = () => {
      if (!active) return;
      setSession({
        ready: true,
        authenticated: Boolean(keycloak.authenticated),
        username: readUsername(),
        error: null,
      });
    };

    keycloak.onAuthSuccess = refreshSession;
    keycloak.onAuthRefreshSuccess = refreshSession;
    keycloak.onAuthLogout = refreshSession;
    keycloak.onAuthRefreshError = () => {
      if (active) {
        setSession({
          ready: true,
          authenticated: false,
          username: null,
          error: "La session a expiré. Connecte-toi à nouveau.",
        });
      }
    };
    keycloak.onTokenExpired = async () => {
      try {
        await keycloak.updateToken(30);
        refreshSession();
      } catch {
        keycloak.clearToken();
        refreshSession();
      }
    };

    if (!keycloakInitPromise) {
      keycloakInitPromise = keycloak.init({
        onLoad: "check-sso",
        silentCheckSsoRedirectUri: silentCheckSsoRedirectUri(),
        silentCheckSsoFallback: false,
        pkceMethod: "S256",
        checkLoginIframe: false,
      });
    }

    keycloakInitPromise
      .then(refreshSession)
      .catch(() => {
        if (active) {
          setSession({
            ready: true,
            authenticated: false,
            username: null,
            error: "Keycloak n'est pas joignable. Vérifie que le service est démarré.",
          });
        }
      });

    return () => {
      active = false;
    };
  }, []);

  const login = useCallback(async () => {
    await keycloak.login({ redirectUri: frontendRedirectUri() });
  }, []);

  const logout = useCallback(async () => {
    await keycloak.logout({ redirectUri: frontendRedirectUri() });
  }, []);

  const getAccessToken = useCallback(async () => {
    if (!keycloak.authenticated) return null;
    try {
      await keycloak.updateToken(30);
      return keycloak.token || null;
    } catch {
      keycloak.clearToken();
      setSession({
        ready: true,
        authenticated: false,
        username: null,
        error: "La session a expiré. Connecte-toi à nouveau.",
      });
      return null;
    }
  }, []);

  const value = useMemo(
    () => ({ ...session, login, logout, getAccessToken }),
    [session, login, logout, getAccessToken],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const context = useContext(AuthContext);
  if (!context) throw new Error("useAuth doit être utilisé dans AuthProvider.");
  return context;
}
