import { formatEta } from './routePresentation'

export default function ForecastControls({ forecast, hour, visible, onHourChange, onToggle }) {
  const endHour = forecast.hour_count - 1
  const time = new Date(Date.parse(forecast.start_time) + hour * 3_600_000).toISOString()
  const formattedTime = formatEta(time)
  const available = forecast.points.filter((point) => point.risk_by_hour[hour] != null).length

  return (
    <section className="forecast-controls" aria-labelledby="forecast-heatmap-heading">
      <div className="forecast-heading">
        <h2 id="forecast-heatmap-heading">Forecast heatmap</h2>
        <button type="button" onClick={onToggle}>
          {visible ? 'Hide heatmap' : 'Show heatmap'}
        </button>
      </div>
      <div className="forecast-time">
        <span>+{hour}h</span>
        <time dateTime={time}>{formattedTime}</time>
      </div>
      <input
        type="range"
        min="0"
        max={endHour}
        step="1"
        value={hour}
        aria-label="Forecast hour"
        aria-valuetext={`+${hour} hours, ${formattedTime}`}
        onChange={(event) => onHourChange(event.currentTarget.valueAsNumber)}
      />
      <div className="forecast-ticks" aria-hidden="true">
        <span>0h</span><span>{endHour / 2}h</span><span>{endHour}h</span>
      </div>
      <p className="forecast-note">Checkpoint risks and recommendations use weather at arrival.</p>
      {available < forecast.points.length && (
        <p className="forecast-status" role="status">
          {available === 0
            ? 'Weather unavailable along the corridor for this hour.'
            : `Weather available at ${available} of ${forecast.points.length} corridor points.`}
        </p>
      )}
    </section>
  )
}
