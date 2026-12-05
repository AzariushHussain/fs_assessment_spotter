import { useEffect, useRef, useState } from 'react'
import { LngLatBounds, Map, NavigationControl, Popup, setWorkerUrl } from 'maplibre-gl'
import 'maplibre-gl/dist/maplibre-gl.css'
import workerUrl from 'maplibre-gl/dist/maplibre-gl-worker.mjs?worker&url'
import { formatEta, formatNumber, riskStyle, RISK_LEVELS, routeColor } from './routePresentation'

setWorkerUrl(workerUrl)

const ROUTE_LAYER = 'trip-routes'
const CHECKPOINT_LAYER = 'trip-checkpoints'

function featureCollection(features = []) {
  return { type: 'FeatureCollection', features }
}

function installLayers(map) {
  map.addSource(ROUTE_LAYER, {
    type: 'geojson',
    data: featureCollection(),
    attribution: 'Routing © <a href="https://www.tomtom.com/">TomTom</a>',
  })
  map.addLayer({
    id: ROUTE_LAYER,
    type: 'line',
    source: ROUTE_LAYER,
    layout: {
      'line-cap': 'round',
      'line-join': 'round',
      'line-sort-key': ['get', 'priority'],
    },
    paint: {
      'line-color': ['get', 'color'],
      'line-width': ['case', ['get', 'selected'], 6, 4],
      'line-opacity': ['case', ['get', 'selected'], 1, 0.72],
    },
  })
  map.addSource(CHECKPOINT_LAYER, {
    type: 'geojson',
    data: featureCollection(),
    attribution: 'Weather by <a href="https://open-meteo.com/">Open-Meteo</a>',
  })
  map.addLayer({
    id: CHECKPOINT_LAYER,
    type: 'circle',
    source: CHECKPOINT_LAYER,
    layout: { 'circle-sort-key': ['get', 'priority'] },
    paint: {
      'circle-color': ['get', 'color'],
      'circle-radius': ['case', ['get', 'selected'], 6, 4],
      'circle-opacity': ['case', ['get', 'selected'], 1, 0.8],
      'circle-stroke-width': 2,
      'circle-stroke-color': '#ffffff',
    },
  })
}

function popupContent(properties) {
  const content = document.createElement('div')
  content.className = 'checkpoint-popup'
  const heading = document.createElement('strong')
  heading.textContent = `Route ${properties.routeNumber} · Mile ${formatNumber(properties.mile)}`
  const arrival = document.createElement('p')
  arrival.textContent = formatEta(properties.eta)
  const risk = document.createElement('p')
  risk.textContent = properties.riskLabel
  content.append(heading, arrival, risk)
  if (properties.weatherText) {
    const weather = document.createElement('p')
    weather.textContent = properties.weatherText
    content.append(weather)
  }
  return content
}

function mapFeatures(routes, selectedRouteId, recommendedRouteId) {
  const lines = []
  const checkpoints = []
  routes.forEach((route, index) => {
    const selected = route.id === selectedRouteId
    const recommended = route.id === recommendedRouteId
    const properties = { routeId: route.id, selected, priority: selected ? 1 : 0 }
    lines.push({
      type: 'Feature',
      geometry: route.geometry,
      properties: { ...properties, color: routeColor(index, recommended) },
    })
    for (const point of route.checkpoints) {
      const risk = riskStyle(point.risk)
      const weather = point.weather
      const weatherText = weather
        ? `Wind ${formatNumber(weather.wind_mph)} mph · Rain ${formatNumber(weather.rain_in_per_hour)} in/hr · Snow ${formatNumber(weather.snow_in_per_hour)} in/hr`
        : ''
      checkpoints.push({
        type: 'Feature',
        geometry: { type: 'Point', coordinates: [point.longitude, point.latitude] },
        properties: {
          ...properties,
          color: risk.color,
          routeNumber: index + 1,
          mile: point.mile,
          eta: point.eta,
          riskLabel: risk.label,
          weatherText,
        },
      })
    }
  })
  return { lines: featureCollection(lines), checkpoints: featureCollection(checkpoints) }
}

export default function RouteMap({ routes, selectedRouteId, recommendedRouteId, onSelectRoute }) {
  const container = useRef(null)
  const mapRef = useRef(null)
  const popupRef = useRef(null)
  const [status, setStatus] = useState('loading')

  useEffect(() => {
    let map
    try {
      map = new Map({
        container: container.current,
        style: 'https://tiles.openfreemap.org/styles/positron',
        center: [-98, 39],
        zoom: 3.5,
        attributionControl: { compact: true },
      })
    } catch {
      setStatus('unavailable')
      return
    }

    mapRef.current = map
    const popup = new Popup({ offset: 12, maxWidth: '245px' })
    popupRef.current = popup
    map.addControl(new NavigationControl({ showCompass: false }), 'top-right')
    map.on('load', () => {
      installLayers(map)
      setStatus('ready')
    })
    map.on('error', () => {
      if (!map.getSource(ROUTE_LAYER)) setStatus('unavailable')
    })

    function featureAt(point) {
      if (!map.getLayer(ROUTE_LAYER)) return null
      return map.queryRenderedFeatures(point, { layers: [CHECKPOINT_LAYER, ROUTE_LAYER] })[0]
    }

    map.on('mousemove', (event) => {
      map.getCanvas().style.cursor = featureAt(event.point) ? 'pointer' : ''
    })
    map.on('click', (event) => {
      const feature = featureAt(event.point)
      if (!feature) return
      onSelectRoute(feature.properties.routeId)
      if (feature.layer.id === CHECKPOINT_LAYER) {
        const [longitude, latitude] = feature.geometry.coordinates
        const visibleLongitude = longitude + 360 * Math.round((event.lngLat.lng - longitude) / 360)
        popup
          .setLngLat([visibleLongitude, latitude])
          .setDOMContent(popupContent(feature.properties))
          .addTo(map)
      }
    })

    return () => {
      popup.remove()
      map.remove()
      mapRef.current = null
      popupRef.current = null
    }
  }, [onSelectRoute])

  useEffect(() => {
    if (status !== 'ready') return
    const features = mapFeatures(routes, selectedRouteId, recommendedRouteId)
    mapRef.current.getSource(ROUTE_LAYER).setData(features.lines)
    mapRef.current.getSource(CHECKPOINT_LAYER).setData(features.checkpoints)
  }, [status, routes, selectedRouteId, recommendedRouteId])

  useEffect(() => {
    if (status !== 'ready') return
    popupRef.current?.remove()
    if (routes.length === 0) return
    const bounds = new LngLatBounds()
    const reference = routes[0].geometry.coordinates[0][0]
    for (const route of routes) {
      for (const [longitude, latitude] of route.geometry.coordinates) {
        const nearbyLongitude = longitude + 360 * Math.round((reference - longitude) / 360)
        bounds.extend([nearbyLongitude, latitude])
      }
    }
    const map = mapRef.current
    const padding = map.getContainer().clientWidth < 540
      ? { top: 44, bottom: 88, left: 40, right: 40 }
      : 56
    map.fitBounds(bounds, { padding, maxZoom: 13, duration: 0 })
  }, [status, routes])

  return (
    <>
      <div className="map-viewport">
        <div className="map-canvas" ref={container} />
        {status === 'loading' && <p className="map-message" role="status">Loading map…</p>}
        {status === 'unavailable' && (
          <p className="map-message" role="status">Map unavailable. Route details are available separately.</p>
        )}
        {status === 'ready' && routes.length === 0 && (
          <p className="map-message">Compare a trip to see routes and checkpoint risks.</p>
        )}
      </div>
      {status === 'ready' && routes.length > 0 && (
        <ul className="map-legend" aria-label="Checkpoint risk legend">
          {Object.values(RISK_LEVELS).map(({ label, color }) => (
            <li key={label}>
              <span className="risk-dot" style={{ backgroundColor: color }} aria-hidden="true" />
              {label}
            </li>
          ))}
        </ul>
      )}
    </>
  )
}
