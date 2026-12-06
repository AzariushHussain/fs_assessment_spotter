import { formatDuration, formatEta, formatNumber, riskStyle, routeColor } from './routePresentation'

function RiskLabel({ risk }) {
  const { label, color } = riskStyle(risk)
  return (
    <span className="risk-label">
      <span className="risk-dot" style={{ backgroundColor: color }} aria-hidden="true" />
      {label}
    </span>
  )
}

export default function RouteResults({ trip, selectedRouteId, onSelectRoute }) {
  const { origin, destination, routes, recommended_route_id: recommendedRouteId } = trip
  const selectedIndex = routes.findIndex((route) => route.id === selectedRouteId)
  const selected = routes[selectedIndex]

  return (
    <section className="results-panel surface" aria-labelledby="route-options">
      <h2 id="route-options">Route options</h2>
      <p className="trip-locations">
        <span>{origin.label}</span><span aria-hidden="true">→</span><span>{destination.label}</span>
      </p>
      {routes.length === 0 ? (
        <p className="route-notice" role="status">
          No truck routes found. Try a specific origin or destination address with truck access.
        </p>
      ) : (
        <>
          {!recommendedRouteId && (
            <p className="route-notice" role="status">
              No route recommended. Each option has a No Travel checkpoint or incomplete weather.
            </p>
          )}
          <ul className="route-list">
            {routes.map((route, index) => {
              const recommended = route.id === recommendedRouteId
              const miles = route.risk_summary?.miles_by_risk
              return (
                <li key={route.id}>
                  <button
                    type="button"
                    className="route-card"
                    aria-pressed={route.id === selectedRouteId}
                    onClick={() => onSelectRoute(route.id)}
                    style={{ '--route-color': routeColor(index, recommended) }}
                  >
                    <span className="route-card-heading">
                      <strong>Route {index + 1}</strong>
                      {recommended && <span className="recommendation">Recommended</span>}
                    </span>
                    <span className="route-card-metrics">
                      {formatNumber(route.distance_miles)} mi · {formatDuration(route.duration_minutes)}
                    </span>
                    <span className="route-card-risk">
                      {miles
                        ? `${formatNumber(miles.severe)} mi Severe · ${formatNumber(miles.high)} mi High`
                        : 'Forecast incomplete'}
                    </span>
                    {miles?.no_travel > 0 && (
                      <span className="route-blocked">{formatNumber(miles.no_travel)} mi No Travel</span>
                    )}
                  </button>
                </li>
              )
            })}
          </ul>
        </>
      )}
      {selected && (
        <div className="selected-route">
          <h3>Route {selectedIndex + 1} checkpoints</h3>
          {selected.risk_summary && (
            <dl className="risk-summary">
              {Object.entries(selected.risk_summary.miles_by_risk).map(([risk, miles]) => (
                <div key={risk}>
                  <dt><RiskLabel risk={risk} /></dt>
                  <dd>{formatNumber(miles)} mi</dd>
                </div>
              ))}
              <div>
                <dt>Average risk</dt>
                <dd>{formatNumber(selected.risk_summary.average_risk)} / 4</dd>
              </div>
            </dl>
          )}
          {selected.checkpoint_timing === 'distance_proportional' && (
            <p className="field-hint">Arrival times are estimated from distance and total travel time.</p>
          )}
          <div className="checkpoint-table" tabIndex={0} role="region" aria-label="Checkpoint arrival times and risk">
            <table>
              <thead><tr><th>Mile</th><th>Arrival</th><th>Risk</th></tr></thead>
              <tbody>
                {selected.checkpoints.map((checkpoint) => (
                  <tr key={checkpoint.mile}>
                    <td>{formatNumber(checkpoint.mile)}</td>
                    <td><time dateTime={checkpoint.eta}>{formatEta(checkpoint.eta)}</time></td>
                    <td><RiskLabel risk={checkpoint.risk} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </section>
  )
}
