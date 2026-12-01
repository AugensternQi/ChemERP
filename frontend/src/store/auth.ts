import { create } from 'zustand'
import { persist } from 'zustand/middleware'

export interface Me {
  id: number
  username: string
  display_name: string
  role: string
  role_label: string
  permissions: string[]
  tenant: { id: number; code: string; name: string }
}

interface AuthState {
  token: string | null
  user: Me | null
  lastTenant: string
  setAuth: (token: string, user: Me) => void
  setUser: (user: Me) => void
  logout: () => void
}

export const useAuth = create<AuthState>()(
  persist(
    (set) => ({
      token: null,
      user: null,
      lastTenant: 'demo',
      setAuth: (token, user) => set({ token, user, lastTenant: user.tenant.code }),
      setUser: (user) => set({ user }),
      logout: () => set({ token: null, user: null }),
    }),
    { name: 'chemerp-auth' },
  ),
)

export const can = (perm: string) => !!useAuth.getState().user?.permissions.includes(perm)
export const useCan = () => {
  const perms = useAuth((s) => s.user?.permissions)
  return (perm: string) => !!perms?.includes(perm)
}

interface UiState {
  collapsed: boolean
  toggle: () => void
  columnPrefs: Record<string, string[]>
  setColumns: (table: string, hidden: string[]) => void
}

export const useUi = create<UiState>()(
  persist(
    (set) => ({
      collapsed: false,
      toggle: () => set((s) => ({ collapsed: !s.collapsed })),
      columnPrefs: {},
      setColumns: (table, hidden) => set((s) => ({ columnPrefs: { ...s.columnPrefs, [table]: hidden } })),
    }),
    { name: 'chemerp-ui' },
  ),
)
