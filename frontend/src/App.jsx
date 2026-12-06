import { lazy, Suspense, useEffect, useRef, useState } from 'react'
import RouteResults from './RouteResults.jsx'
import TripForm from './TripForm.jsx'
import { loadTripWeather } from './tripWeather'

const RouteMap = lazy(() => import('./RouteMap.jsx'))
const EMPTY_ROUTES = []

export default function App() {
  const [apiStatus, setApiStatus] = useState('Checking API connection…')
  const [trip, setTrip] = useState(null)
  const [selectedRouteId, setSelectedRouteId] = useState(null)
  const [forecastHour, setForecastHour] = useState(0)
  const [isLoading, setIsLoading] = useState(false)
  const [error, setError] = useState('')
  const activeRequest = useRef(null)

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

  useEffect(() => () => activeRequest.current?.abort(), [])

  async function planTrip(criteria) {
    activeRequest.current?.abort()
    const request = new AbortController()
    activeRequest.current = request
    setIsLoading(true)
    setError('')
    setTrip(null)
    setSelectedRouteId(null)
    setForecastHour(0)

    try {
      const query = new URLSearchParams({ ...criteria, include_forecast: '1', weather_source: 'browser' })
      const response = await fetch(`/api/routes/?${query}`, { signal: request.signal })
      const data = await response.json().catch(() => null)
      if (!response.ok || !Array.isArray(data?.routes)) {
        throw new Error(data?.error || 'Could not load routes. Try again.')
      }
      let result = data
      if (data.weather_request) {
        try {
          result = await loadTripWeather(data, request.signal)
        } catch {
          if (request.signal.aborted) return
          setError('Could not score route weather. Route options are still available.')
        }
      }
      if (request.signal.aborted) return
      setTrip(result)
      setSelectedRouteId(result.recommended_route_id ?? result.routes[0]?.id ?? null)
    } catch (failure) {
      if (!request.signal.aborted) setError(failure.message || 'Could not load routes.')
    } finally {
      if (activeRequest.current === request && !request.signal.aborted) {
        setIsLoading(false)
      }
    }
  }

  return (
    <>
      <header className="app-header">
        <div className="app-header-inner">
          <div className="app-brand">
            <span className="app-mark" aria-hidden="true" />
            <h1>Weather-Aware Truck Routing</h1>
          </div>
          <p className="connection-status" role="status" data-connected={apiStatus === 'API connected'}>
            {apiStatus}
          </p>
        </div>
      </header>
      <main className="workspace">
        <TripForm onSubmit={planTrip} isLoading={isLoading} error={error} />
        <section
          className="map-panel"
          aria-label="Trip map"
          data-forecast={Boolean(trip?.forecast?.points?.length)}
        >
          <Suspense fallback={<p className="map-message">Loading map…</p>}>
            <RouteMap
              routes={trip?.routes ?? EMPTY_ROUTES}
              selectedRouteId={selectedRouteId}
              recommendedRouteId={trip?.recommended_route_id}
              forecast={trip?.forecast}
              forecastHour={forecastHour}
              onForecastHourChange={setForecastHour}
              onSelectRoute={setSelectedRouteId}
            />
          </Suspense>
        </section>
        {trip && (
          <RouteResults
            trip={trip}
            selectedRouteId={selectedRouteId}
            onSelectRoute={setSelectedRouteId}
          />
        )}
      </main>
    </>
  )
}
