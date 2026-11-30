import { onAuthStateChanged, type User } from 'firebase/auth';
import { createContext, useContext, useEffect, useMemo, useState, type ReactNode } from 'react';
import { getFirebaseAuth } from '@/services/firebase';

type AuthState = {
  /** AsyncStorage에서 저장된 세션을 확인하는 중이면 true */
  loading: boolean;
  user: User | null;
};

const AuthContext = createContext<AuthState>({ loading: true, user: null });

export function AuthProvider({ children }: { children: ReactNode }) {
  // Firebase 설정이 없으면 확인할 세션이 없으니 바로 로그인 화면에서 안내한다.
  const [auth] = useState(() => getFirebaseAuth());
  const [state, setState] = useState<AuthState>({ loading: auth !== null, user: null });

  useEffect(() => {
    if (!auth) return;
    return onAuthStateChanged(auth, (user) => setState({ loading: false, user }));
  }, [auth]);

  const value = useMemo(() => state, [state]);
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthState {
  return useContext(AuthContext);
}
