import { useEffect, useState } from 'react'
import { BrowserRouter as Router, Route, Routes } from 'react-router-dom'

import HomePage from './pages/HomePage'
import UploadPage from './pages/UploadPage'
import Navbar from './components/Navbar'
import Footer from './components/Footer'

import { getRootResource, type RootResource } from './api'

import './App.css'

function App() {
  const [rootResource, setRootResource] = useState<RootResource | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    async function loadRootResource() {
      try {
        const root = await getRootResource()
        setRootResource(root)
      } catch (err) {
        setError(
          err instanceof Error
            ? err.message
            : 'Unable to retrieve API resources.'
        )
      } finally {
        setLoading(false)
      }
    }

    loadRootResource()
  }, [])

  const links = rootResource?.links ?? []

  return (
    <Router>
      <div className="min-h-screen flex flex-col">
        <div className="flex-1">
          <Navbar links={links} />

          {error && (
            <p className="text-center text-red-600 p-3" role="alert">
              API connection error: {error}
            </p>
          )}

          {loading ? (
            <div className="text-center p-8">
              Loading application resources...
            </div>
          ) : (
            <Routes>
              <Route
                path="/"
                element={
                  <HomePage
                    homepage={rootResource?.homepage}
                    welcomeMessage={rootResource?.messages?.[0]}
                  />
                }
              />

              <Route path="/upload" element={<UploadPage />} />
            </Routes>
          )}
        </div>

        <Footer links={links} />
      </div>
    </Router>
  )
}

export default App
