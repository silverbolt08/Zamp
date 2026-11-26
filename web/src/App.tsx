import { BrowserRouter, Route, Routes } from 'react-router-dom'
import { AppShell } from './components/AppShell'
import { PortalShell } from './components/PortalShell'
import { DashboardPage } from './pages/DashboardPage'
import { NotFoundPage } from './pages/NotFoundPage'
import { PortalPage } from './pages/PortalPage'
import { RunPage } from './pages/RunPage'
import { SubmitPage } from './pages/SubmitPage'

export default function App() {
  return (
    <BrowserRouter>
      <Routes>
        <Route element={<AppShell />}>
          <Route index element={<SubmitPage />} />
          <Route path="runs/:id" element={<RunPage />} />
          <Route path="dashboard" element={<DashboardPage />} />
          <Route path="*" element={<NotFoundPage />} />
        </Route>
        {/* Vendors arrive by token link and must never see staff navigation. */}
        <Route element={<PortalShell />}>
          <Route path="portal/:token" element={<PortalPage />} />
        </Route>
      </Routes>
    </BrowserRouter>
  )
}
