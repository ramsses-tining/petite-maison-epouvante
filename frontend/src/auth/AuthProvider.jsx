import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
} from "react";
import Keycloak from "keycloak-js";

const KEYCLOAK_INIT_TIMEOUT_MS = 20_000;

const runtimeConfig = typeof window !== "undefined" ? window.__PME_CONFIG__ || {} : {};
const configuredFrontendUrl = (
  runtimeConfig.frontendPublicUrl ||
  import.meta.env.VITE_FRONTEND_PUBLIC_URL ||
  ""
).replace(/\\/+$/, "");
const configuredKeycloakUrl = (
  runtimeConfig.keycloakUrl ||
  import.meta.env.VITE_KEYCLOAK_URL ||
  "http://localhost:8081"
).replace(/\\/+$/, "");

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

function initializeKeycloak() {
  if (!keycloakInitPromise) {
    const initialization = keycloak.init({
      onLoad: "check-sso",
      silentCheckSsoRedirectUri: silentCheckSsoRedirectUri(),
      // Le fallback standard de Keycloak est nécessaire lorsque le navigateur
      // restreint le check-sso silencieux dans une iframe.
      silentCheckSsoFallback: true,
      pkceMethod: "S256",
      checkLoginIframe: false,
    });

    keycloakInitPromise = new Promise((resolve, reject) => {
      const timeoutId = window.setTimeout(() => {
        reject(new Error(`Délai dépassé après ${KEYCLOAK_INIT_TIMEOUT_MS / 1000} secondes.`));
      }, KEYCLOAK_INIT_TIMEOUT_MS);

      initialization.then(
        (authenticated) => {
          window.clearTimeout(timeoutId);
          resolve(authenticated);
        },
        (error) => {
          window.clearTimeout(timeoutId);
          reject(error);
        },
      );
    });
  }

  return keycloakInitPromise;
}

function readUsername() {
  const value = keycloak.tokenParsed?.preferred_username;
  return typeof value === "string" ? value : null;
}

function describeInitializationError(error) {
  const rawMessage = error instanceof Error ? error.message : "";
  const safeMessage = rawMessage
    .replace(/https?:\\/\\/[^\\s"'<>]+/g, "[URL OIDC]")
    .replace(/[\\r\\n]+/g, " ")
    .trim()
    .slice(0, 140);

  return safeMessage
    ? `La vérification de session OIDC a échoué : ${safeMessage}. Recharge la page pour réessayer.`
    : "La vérification de session OIDC a échoué. Vérifie le port privé 18765 puis recharge la page pour réessayer.";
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

    keycloak.onReady = refreshSession;
    keycloak.onAuthSuccess = refreshSession;
    keycloak.onAuthRefreshSuccess = refreshSession;
    keycloak.onAuthLogout = refreshSession;
    keycloak.onAuthError = (error) => {
      if (!active) return;
      setSession({
        ready: true,
        authenticated: false,
        username: null,
        error: describeInitializationError(error),
      });
    };
    keycloak.onAuthRefreshError = () => {
      if (active) {
        setSession({
          ready: true,
          authenticated: false,
          username: null,
          error: "La session a expiré. Reconnecte-toi à nouveau.",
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

    initializeKeycloak()
      .then(refreshSession)
      .catch((error) => {
        if (active) {
          setSession({
            ready: true,
            authenticated: false,
            username: null,
            error: describeInitializationError(error),
          });
        }
      });

    return () => {
      active = false;
    };
  }, []);

  const login = useCallback(async () => {
    // Attend la fin de keycloak.init : le bouton de la section client ne doit
    // jamais lancer login pendant que l'adaptateur est encore en initialisation.
    await initializeKeycloak();
    await keycloak.login({ redirectUri: frontendRedirectUri() });
  }, []);

  const logout = useCallback(async () => {
    await initializeKeycloak();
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
        error: "La session a expiré. Reconnecte-toi à nouveau.",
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
