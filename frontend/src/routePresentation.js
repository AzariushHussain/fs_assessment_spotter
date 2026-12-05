export const RISK_LEVELS = {
  low: { label: 'Low', color: '#23836e' },
  moderate: { label: 'Moderate', color: '#bc7b16' },
  high: { label: 'High', color: '#d45336' },
  severe: { label: 'Severe', color: '#be3553' },
  no_travel: { label: 'No Travel', color: '#6e325e' },
  unavailable: { label: 'Forecast unavailable', color: '#687789' },
}

const routeColors = ['#3266af', '#7851a3', '#956040']
const number = new Intl.NumberFormat(undefined, { maximumFractionDigits: 2 })
const eta = new Intl.DateTimeFormat(undefined, {
  month: 'short',
  day: 'numeric',
  hour: 'numeric',
  minute: '2-digit',
  timeZoneName: 'short',
})

export function routeColor(index, recommended) {
  return recommended ? RISK_LEVELS.low.color : routeColors[index % routeColors.length]
}

export function riskStyle(risk) {
  return RISK_LEVELS[risk] ?? RISK_LEVELS.unavailable
}

export function formatNumber(value) {
  return number.format(value)
}

export function formatEta(value) {
  return eta.format(new Date(value))
}

export function formatDuration(durationMinutes) {
  const minutes = Math.round(durationMinutes)
  const hours = Math.floor(minutes / 60)
  const remaining = minutes % 60
  return hours ? `${hours}h ${remaining}m` : `${remaining}m`
}
