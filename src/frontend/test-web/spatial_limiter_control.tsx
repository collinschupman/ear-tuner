import React from 'react'

import { refreshEarTunerSettings } from '../decky/settings'
import { previewDeckyUi } from './preview_ui'

type SpatialState = { available: boolean; enabled: boolean }

async function readState(): Promise<SpatialState> {
  const response = await fetch('/api/spatial-limiter')
  if (!response.ok) throw new Error(`HTTP ${response.status}`)
  const state: unknown = await response.json()
  if (
    !state ||
    typeof state !== 'object' ||
    !('available' in state) ||
    typeof state.available !== 'boolean' ||
    !('enabled' in state) ||
    typeof state.enabled !== 'boolean'
  ) {
    throw new Error('Invalid spatial limiter status')
  }
  return { available: state.available, enabled: state.enabled }
}

export function SpatialLimiterControl({ disabled }: { disabled: boolean }) {
  const [state, setState] = React.useState<SpatialState>()
  const [busy, setBusy] = React.useState(false)
  const [error, setError] = React.useState('')

  React.useEffect(() => {
    let active = true
    void readState().then(
      (value) => {
        if (active) setState(value)
      },
      (reason: unknown) => {
        if (active)
          setError(`Could not check spatial limiter: ${String(reason)}`)
      },
    )
    return () => {
      active = false
    }
  }, [])

  async function change(enabled: boolean) {
    if (!state || busy) return
    setBusy(true)
    setError('')
    try {
      const response = await fetch('/api/spatial-limiter', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ enabled, expected: state.enabled }),
      })
      if (!response.ok) throw new Error(`HTTP ${response.status}`)
      setState(await readState())
    } catch (reason) {
      setError(`Could not switch spatial limiter: ${String(reason)}`)
      try {
        setState(await readState())
      } catch (refreshError) {
        setState(undefined)
        setError(
          `Could not switch or check spatial limiter: ${String(refreshError)}`,
        )
      }
    } finally {
      await refreshEarTunerSettings()
      window.dispatchEvent(new Event('ear-tuner:settings'))
      setBusy(false)
    }
  }

  if (!state?.available && !error) return null
  const { PanelSection, ToggleField } = previewDeckyUi
  return (
    <PanelSection title="Experimental">
      {state?.available && (
        <ToggleField
          label="Spatial limiter"
          description={
            busy
              ? 'Switching audio...'
              : 'Switching restarts audio and may briefly interrupt sound.'
          }
          checked={state.enabled}
          disabled={busy || disabled}
          onChange={(value) => void change(value)}
        />
      )}
      {error && (
        <div className="sampleError" role="alert">
          {error}
        </div>
      )}
    </PanelSection>
  )
}
