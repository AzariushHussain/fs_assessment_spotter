import { useState } from 'react'

function initialDeparture() {
  const nextHour = new Date()
  nextHour.setMinutes(0, 0, 0)
  nextHour.setHours(nextHour.getHours() + 1)
  const localClock = new Date(nextHour.getTime() - nextHour.getTimezoneOffset() * 60_000)
  return localClock.toISOString().slice(0, 16)
}

export default function TripForm({ onSubmit, isLoading, error }) {
  const [initialTime] = useState(initialDeparture)
  const [validationError, setValidationError] = useState('')
  const timeZone = Intl.DateTimeFormat().resolvedOptions().timeZone

  function submit(event) {
    event.preventDefault()
    const fields = new FormData(event.currentTarget)
    const origin = fields.get('origin').trim()
    const destination = fields.get('destination').trim()
    const departure = new Date(fields.get('departure_time'))

    if (!origin || !destination || Number.isNaN(departure.getTime())) {
      setValidationError('Enter both locations and a valid departure time.')
      return
    }

    setValidationError('')
    onSubmit({
      origin,
      destination,
      departure_time: departure.toISOString(),
      load_lb: fields.get('load_lb'),
      checkpoint_interval_miles: fields.get('checkpoint_interval_miles'),
    })
  }

  return (
    <section className="trip-panel surface" aria-labelledby="plan-trip">
      <h2 id="plan-trip">Plan a trip</h2>
      <form onSubmit={submit} aria-busy={isLoading}>
        <div className="location-fields">
          <label className="field">
            Origin
            <input name="origin" placeholder="Portland, OR" required maxLength={256} />
          </label>
          <label className="field">
            Destination
            <input name="destination" placeholder="Seattle, WA" required maxLength={256} />
          </label>
        </div>
        <label className="field">
          Departure time
          <input name="departure_time" type="datetime-local" defaultValue={initialTime} required />
          <span className="field-hint">Local time · {timeZone}</span>
        </label>
        <div className="field-pair">
          <label className="field">
            Cargo weight (lb)
            <input name="load_lb" type="number" min="0" step="any" placeholder="30,000" required />
          </label>
          <label className="field">
            Checkpoint spacing
            <select name="checkpoint_interval_miles" defaultValue="25">
              <option value="10">10 miles</option>
              <option value="25">25 miles</option>
              <option value="50">50 miles</option>
            </select>
          </label>
        </div>
        <button className="submit-button" type="submit" disabled={isLoading}>
          {isLoading ? 'Comparing routes…' : 'Compare routes'}
        </button>
        {(validationError || error) && (
          <p className="form-error" role="alert">{validationError || error}</p>
        )}
      </form>
    </section>
  )
}
