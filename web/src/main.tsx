import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { RouterProvider } from 'react-router/dom'
import './index.css'
import { MotionProvider } from './components/ui/motion'
import { Toaster } from './components/ui/toast'
import { AuthProvider } from './lib/AuthProvider'
import { router } from './router'

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <MotionProvider>
      <AuthProvider>
        <RouterProvider router={router} />
      </AuthProvider>
      <Toaster />
    </MotionProvider>
  </StrictMode>,
)
