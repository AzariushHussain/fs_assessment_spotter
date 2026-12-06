export async function loadTripWeather(trip, signal) {
  const { urls, plan, csrf_token: csrfToken } = trip.weather_request
  const batches = await Promise.all(urls.map(async (url) => {
    try {
      const response = await fetch(url, {
        credentials: 'omit',
        signal: AbortSignal.any([signal, AbortSignal.timeout(15000)]),
      })
      return response.ok ? await response.json() : null
    } catch (error) {
      if (signal.aborted) throw error
      return null
    }
  }))

  const response = await fetch('/api/routes/weather/', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrfToken },
    body: JSON.stringify({ plan, batches }),
    signal,
  })
  if (!response.ok) throw new Error('Weather scoring request failed.')

  const scored = await response.json()
  const scoresById = new Map(scored.routes.map((route) => [route.id, route]))
  return {
    ...trip,
    ...scored,
    routes: trip.routes.map((route) => ({ ...route, ...scoresById.get(route.id) })),
  }
}
