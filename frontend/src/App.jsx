import { useEffect, useState } from 'react'

export default function App() {
  const [apiStatus, setApiStatus] = useState('Checking API connection…')

  useEffect(() => {
    const request = new AbortController()

    async function checkApi() {
      try {
        const response = await fetch('/api/health/', { signal: request.signal })
        if (!response.ok || (await response.json()).status !== 'ok') {
          throw new Error('Unexpected health response')
        }
        setApiStatus('API connected')
      } catch {
        if (!request.signal.aborted) {
          setApiStatus('API unavailable')
        }
      }
    }

    checkApi()
    return () => request.abort()
  }, [])

  return (
    <main>
      <h1>Weather-Aware Truck Routing</h1>
      <p role="status">{apiStatus}</p>
    </main>
  )
}
