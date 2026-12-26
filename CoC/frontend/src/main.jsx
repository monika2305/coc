import React, { lazy, Suspense } from 'react'
import ReactDOM from 'react-dom/client'
import './fonts.css'
import './index.css'

const App = lazy(() => import('./App.jsx'))
const CheckLogPage = lazy(() => import('./components/CheckLogPage.jsx'))
const Page = window.location.pathname === '/check-log' ? CheckLogPage : App

ReactDOM.createRoot(document.getElementById('root')).render(
  <React.StrictMode>
    <Suspense fallback={null}>
      <Page />
    </Suspense>
  </React.StrictMode>,
)
