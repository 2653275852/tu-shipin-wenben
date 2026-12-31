import { createContext, useContext, useEffect, useRef, useState } from "react";
import type { ReactNode } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { api, ApiError, setApiToken } from "./api";
import type { Identity } from "./types";

const storageName = "asset-console-session";
function readKey() {
  try {
    return sessionStorage.getItem(storageName) || "";
  } catch {
    return "";
  }
}
interface SessionValue {
  identity: Identity | null;
  key: string;
  loading: boolean;
  login: (key: string) => Promise<void>;
  logout: () => void;
}
const SessionContext = createContext<SessionValue | null>(null);
export function SessionProvider({ children }: { children: ReactNode }) {
  const [key, setKey] = useState(readKey);
  const [identity, setIdentity] = useState<Identity | null>(null);
  const [loading, setLoading] = useState(Boolean(key));
  const verifiedKey = useRef("");
  const queries = useQueryClient();
  const logout = () => {
    verifiedKey.current = "";
    setApiToken("");
    setKey("");
    setIdentity(null);
    queries.clear();
    try {
      sessionStorage.removeItem(storageName);
    } catch {
      /* Session still clears in memory. */
    }
  };
  useEffect(() => {
    let active = true;
    setApiToken(key);
    if (!key) {
      setLoading(false);
      return;
    }
    if (verifiedKey.current === key) {
      setLoading(false);
      return;
    }
    api
      .get<Identity>("/v1/me")
      .then((value) => {
        if (active) {
          verifiedKey.current = key;
          setIdentity(value);
        }
      })
      .catch((error) => {
        if (active && error instanceof ApiError && error.status === 401)
          logout();
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
    // Authentication is revalidated when a different credential is installed.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);
  async function login(value: string) {
    const trimmed = value.trim();
    setApiToken(trimmed);
    try {
      const current = await api.get<Identity>("/v1/me");
      queries.clear();
      verifiedKey.current = trimmed;
      setIdentity(current);
      setKey(trimmed);
      try {
        sessionStorage.setItem(storageName, trimmed);
      } catch {
        /* Memory-only fallback. */
      }
    } catch (error) {
      setApiToken(key);
      throw error;
    }
  }
  return (
    <SessionContext.Provider value={{ identity, key, loading, login, logout }}>
      {children}
    </SessionContext.Provider>
  );
}
export function useSession() {
  const value = useContext(SessionContext);
  if (!value) throw new Error("SessionProvider missing");
  return value;
}
