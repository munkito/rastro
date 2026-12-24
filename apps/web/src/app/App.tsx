import type { ReactNode } from 'react'
import { lazy, Suspense, useEffect, useRef } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Navigate, Outlet, Route, Routes, useLocation } from 'react-router-dom'
import { AccountPage } from '@/features/auth/AccountPage'
import { LoginPage } from '@/features/auth/LoginPage'
import { canSeeAudit, canSeeUsers, ME_KEY, useMe } from '@/features/auth/useAuth'
import { CaseDetailPage } from '@/features/cases/CaseDetailPage'
import { CaseFormPage } from '@/features/cases/CaseFormPage'
import { CasesListPage } from '@/features/cases/CasesListPage'
import { SearchPage } from '@/features/search/SearchPage'
import { setUnauthorizedHandler } from '@/lib/api'
import type { GlobalRole } from '@/lib/types'
import { SourceLink } from './SourceLink'
import { TopBar } from './TopBar'

// sigma pesa y necesita WebGL: se carga solo al abrir un grafo.
const GraphPage = lazy(() => import('@/features/graph/GraphPage').then((m) => ({ default: m.GraphPage })))
// machines (F5): su página y su editor van en su propio trozo; CodeMirror, en otro que solo pide el editor
const MachinesPage = lazy(() => import('@/features/machines/MachinesPage').then((m) => ({ default: m.MachinesPage })))
// administración de la automatización (F5 · E8): solo la pide un administrador
const AutomationPage = lazy(() => import('@/features/admin/automation/AutomationPage').then((m) => ({ default: m.AutomationPage })))
// las páginas de administración, fuera del bundle inicial (presupuesto de check_bundle, F6b-2)
const UsersPage = lazy(() => import('@/features/admin/UsersPage').then((m) => ({ default: m.UsersPage })))
const AuditPage = lazy(() => import('@/features/admin/AuditPage').then((m) => ({ default: m.AuditPage })))
const ExtensionsPage = lazy(() => import('@/features/admin/ExtensionsPage').then((m) => ({ default: m.ExtensionsPage })))
const TransformsAdminPage = lazy(() => import('@/features/admin/TransformsAdminPage').then((m) => ({ default: m.TransformsAdminPage })))
// conjuntos de datos (F6b-1 · E7): solo la pide un administrador
const DatasetsPage = lazy(() => import('@/features/admin/datasets/DatasetsPage').then((m) => ({ default: m.DatasetsPage })))
// solicitudes del agente (F7 · E6): su página y su diálogo van en su propio trozo
const AgentRequestsPage = lazy(() => import('@/features/agents/AgentRequestsPage').then((m) => ({ default: m.AgentRequestsPage })))
const MachineEditor = lazy(() => import('@/features/machines/MachineEditor').then((m) => ({ default: m.MachineEditor })))

/**
 * Un 401 en cualquier llamada deja la sesión en null y RequireAuth lleva al login.
 * Antes se vacía la caché: el siguiente usuario de la pestaña no debe ver datos del anterior.
 */
function useUnauthorizedRedirect() {
  const qc = useQueryClient()
  useEffect(() => {
    setUnauthorizedHandler(() => {
      // Equivale a qc.clear() salvo por la sesión: si se borrase también ['me'], el Shell
      // seguiría observando la consulta eliminada y no llevaría al login.
      qc.getMutationCache().clear()
      qc.removeQueries({ predicate: (q) => q.queryKey[0] !== ME_KEY[0] })
      qc.setQueryData(ME_KEY, null)
    })
    return () => setUnauthorizedHandler(null)
  }, [qc])
}

function Shell() {
  const { t } = useTranslation()
  const me = useMe()
  const loc = useLocation()
  useUnauthorizedRedirect()
  const mainRef = useRef<HTMLElement>(null)
  const lastPath = useRef(loc.pathname)
  // Al cambiar de pantalla el foco pasa al contenido; no en la primera carga.
  useEffect(() => {
    if (lastPath.current === loc.pathname) return
    lastPath.current = loc.pathname
    mainRef.current?.focus()
  }, [loc.pathname])
  if (me.isPending) return <p className="p-s6">{t('common.loading')}</p>
  if (!me.data) return <Navigate to="/login" replace state={{ from: loc.pathname }} />
  return (
    <>
      <a href="#main" className="sr-only focus:not-sr-only focus:absolute focus:z-50 focus:bg-panel focus:p-s2">
        {t('nav.skip')}
      </a>
      <TopBar />
      <main id="main" ref={mainRef} tabIndex={-1} className="outline-none">
        <Outlet />
      </main>
      <SourceLink className="mx-auto w-full max-w-5xl px-s4 pb-s4" />
    </>
  )
}

function Loading() {
  const { t } = useTranslation()
  return <p className="p-s6">{t('common.loading')}</p>
}

function Guard({ allow, children }: { allow: (r: GlobalRole | undefined) => boolean; children: ReactNode }) {
  const role = useMe().data?.role
  return allow(role) ? <>{children}</> : <Navigate to="/cases" replace />
}

export function App() {
  return (
    <Routes>
      <Route path="/login" element={<LoginPage />} />
      <Route element={<Shell />}>
        <Route path="/cases" element={<CasesListPage />} />
        <Route path="/cases/new" element={<CaseFormPage />} />
        <Route path="/cases/:id" element={<CaseDetailPage />} />
        <Route path="/cases/:id/edit" element={<CaseFormPage />} />
        <Route
          path="/cases/:caseId/graphs/:graphId"
          element={
            <Suspense fallback={<Loading />}>
              <GraphPage />
            </Suspense>
          }
        />
        <Route path="/machines" element={<Suspense fallback={<Loading />}><MachinesPage /></Suspense>} />
        <Route path="/machines/:ref" element={<Suspense fallback={<Loading />}><MachineEditor /></Suspense>} />
        <Route path="/users" element={<Guard allow={canSeeUsers}><Suspense fallback={<Loading />}><UsersPage /></Suspense></Guard>} />
        <Route path="/admin/transforms" element={<Guard allow={canSeeUsers}><Suspense fallback={<Loading />}><TransformsAdminPage /></Suspense></Guard>} />
        <Route path="/admin/extensions" element={<Guard allow={canSeeUsers}><Suspense fallback={<Loading />}><ExtensionsPage /></Suspense></Guard>} />
        <Route path="/admin/datasets" element={<Guard allow={canSeeUsers}><Suspense fallback={<Loading />}><DatasetsPage /></Suspense></Guard>} />
        <Route path="/admin/automation" element={<Guard allow={canSeeUsers}><Suspense fallback={<Loading />}><AutomationPage /></Suspense></Guard>} />
        <Route path="/audit" element={<Guard allow={canSeeAudit}><Suspense fallback={<Loading />}><AuditPage /></Suspense></Guard>} />
        <Route path="/search" element={<SearchPage />} />
        <Route path="/agent-requests" element={<Suspense fallback={<Loading />}><AgentRequestsPage /></Suspense>} />
        <Route path="/account" element={<AccountPage />} />
      </Route>
      <Route path="*" element={<Navigate to="/cases" replace />} />
    </Routes>
  )
}
