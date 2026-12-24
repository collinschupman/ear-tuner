import React from 'react'

import { stopAuditionSample } from '../decky/app'

const OUTPUT_API = '/api/windows-output'
type Outputs = { selected: string; outputs: { uid: string; name: string }[] }

function isOutputList(value: unknown): value is Outputs {
  return (
    !!value &&
    typeof value === 'object' &&
    'selected' in value &&
    typeof value.selected === 'string' &&
    'outputs' in value &&
    Array.isArray(value.outputs) &&
    value.outputs.every(
      (item) => typeof item?.uid === 'string' && typeof item?.name === 'string',
    )
  )
}

export function WindowsOutputControl({
  reconnecting,
}: {
  reconnecting: boolean
}) {
  const [devices, setDevices] = React.useState<Outputs>()
  const [choice, setChoice] = React.useState('')
  const [changing, setChanging] = React.useState(false)
  const [revision, refresh] = React.useReducer((n: number) => n + 1, 0)
  const [error, setError] = React.useState('')

  React.useEffect(() => {
    if (changing) return
    let active = true
    async function load() {
      try {
        const response = await fetch(OUTPUT_API)
        if (!response.ok) throw new Error(`HTTP ${response.status}`)
        const value: unknown = await response.json()
        if (!isOutputList(value)) throw new Error('Invalid output list')
        if (active) {
          setDevices(value)
          setChoice(value.selected)
        }
      } catch (reason) {
        if (active) {
          setDevices(undefined)
          setError(`Could not list audio outputs: ${String(reason)}`)
        }
      }
    }
    void load()
    return () => {
      active = false
    }
  }, [revision, changing, reconnecting])

  async function switchOutput(expected: string) {
    setChanging(true)
    setError('')
    stopAuditionSample()
    try {
      const response = await fetch(OUTPUT_API, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ uid: choice, expected }),
      })
      if (!response.ok) {
        setError(
          'Could not confirm the output change. Check your headphones and try again.',
        )
      }
    } catch (reason) {
      setError(`Could not confirm the output change: ${String(reason)}`)
    } finally {
      setDevices(undefined)
      setChanging(false)
    }
  }

  const missing =
    devices && !devices.outputs.some(({ uid }) => uid === devices.selected)
  return (
    <section className="deckyPreviewSection">
      <h2>
        <label htmlFor="headphones">Headphone output</label>
      </h2>
      <div className="deckyPreviewSectionContent">
        <select
          id="headphones"
          className="deckyPreviewButtonItem"
          disabled={changing || !devices}
          value={choice}
          title={devices?.outputs.find(({ uid }) => uid === choice)?.name}
          onChange={(event) => setChoice(event.target.value)}
        >
          {missing && (
            <option value={devices.selected} disabled>
              Output disconnected
            </option>
          )}
          {devices?.outputs.map(({ uid, name }) => (
            <option key={uid} value={uid}>
              {name}
            </option>
          ))}
        </select>
        <div className="desktopOutputActions">
          <button
            className="deckyPreviewButtonItem"
            disabled={!devices || choice === devices.selected || changing}
            onClick={() => devices && void switchOutput(devices.selected)}
          >
            {changing ? 'Switching...' : 'Switch output'}
          </button>
          <button
            className="deckyPreviewButtonItem"
            disabled={changing}
            onClick={() => {
              setError('')
              refresh()
            }}
          >
            Refresh
          </button>
        </div>
        {(missing || reconnecting) && (
          <small role="status">
            Waiting for the selected headphones and VB-CABLE. No other output
            will be used automatically.
          </small>
        )}
        <small>
          Restore Windows playback to your headphones before quitting.
        </small>
        {error && <small role="alert">{error}</small>}
      </div>
    </section>
  )
}
