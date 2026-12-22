/**
 * Routes (SPEC §2, §11). Static paths rank above `/:hotel`, so "signup" is never read as a
 * hotel slug; the API also refuses reserved slugs at signup. The homepage, the
 * manager portal and the signup wizard load on demand, so the guest page (often on a phone) downloads only what it needs.
 */
import { createBrowserRouter } from 'react-router'
import { GuestPage } from '@/pages/guest/GuestPage'
import { Loading } from '@/components/ui/feedback'
import { NotFound } from '@/pages/NotFound'

const page = <M,>(load: () => Promise<M>, pick: (m: M) => React.ComponentType) => async () => ({ Component: pick(await load()) })

export const router = createBrowserRouter([
  { path: '/', hydrateFallbackElement: <Loading />, lazy: page(() => import('@/pages/Home'), (m) => m.Home) },
  { path: '/signup', hydrateFallbackElement: <Loading />, lazy: page(() => import('@/pages/signup/SignupWizard'), (m) => m.SignupWizard) },
  { path: '/:hotel', element: <GuestPage /> },
  {
    path: '/:hotel/housekeeping',
    hydrateFallbackElement: <Loading />,
    lazy: page(() => import('@/pages/housekeeping/HousekeepingPage'), (m) => m.HousekeepingPage),
  },
  {
    path: '/:hotel/manager',
    hydrateFallbackElement: <Loading />,
    lazy: page(() => import('@/pages/manager/ManagerLayout'), (m) => m.ManagerLayout),
    children: [
      { index: true, lazy: page(() => import('@/pages/manager/Dashboard'), (m) => m.Dashboard) },
      { path: 'grid', lazy: page(() => import('@/pages/manager/RoomGridPage'), (m) => m.RoomGridPage) },
      { path: 'bookings', lazy: page(() => import('@/pages/manager/BookingsPage'), (m) => m.BookingsPage) },
      { path: 'conversations', lazy: page(() => import('@/pages/manager/ConversationsPage'), (m) => m.ConversationsPage) },
      { path: 'alerts', lazy: page(() => import('@/pages/manager/AlertsPage'), (m) => m.AlertsPage) },
      { path: 'rooms', lazy: page(() => import('@/pages/manager/RoomsPricesPage'), (m) => m.RoomsPricesPage) },
      { path: 'documents', lazy: page(() => import('@/pages/manager/DocumentsPage'), (m) => m.DocumentsPage) },
      { path: 'settings', lazy: page(() => import('@/pages/manager/SettingsPage'), (m) => m.SettingsPage) },
      { path: 'agent', lazy: page(() => import('@/pages/manager/AgentPage'), (m) => m.AgentPage) },
      { path: '*', element: <NotFound /> },
    ],
  },
  { path: '*', element: <NotFound /> },
])
