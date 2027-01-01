import React from 'react'

import { stopAuditionSample, type OnDemandPower } from '../decky/app'
import { reconcileOnDemandPower } from '../decky/settings'
import { WindowsOutputControl } from './windows_output_control'

type AudioStatus =
  | 'unknown'
  | 'starting'
  | 'startFailed'
  | 'noStereo'
  | 'unsupported'
  | 'running'
  | 'stopped'
  | 'reconnecting'
  | 'disconnected'
  | 'unavailable'

export function AudioServiceControl({
  children,
}: {
  children: React.ReactNode | ((power?: OnDemandPower) => React.ReactNode)
}) {
  const [status, setStatus] = React.useState<AudioStatus>('unknown')
  const [windowsOutput, setWindowsOutput] = React.useState(false)
  const [outputName, setOutputName] = React.useState('')
  const [onDemand, setOnDemand] = React.useState(false)
  const [bilinear, setBilinear] = React.useState<boolean>()
  const [filterError, setFilterError] = React.useState(false)
  const [busy, setBusy] = React.useState(false)
  const [error, setError] = React.useState('')

  React.useEffect(() => {
    if (busy || status === 'unsupported') return
    let active = true
    let generation = 0
    const refresh = async () => {
      const request = ++generation
      try {
        const response = await fetch('/api/audio-service')
        if (!active || request !== generation) return
        if (response.status === 404) {
          setStatus('unsupported')
          return
        }
        if (!response.ok) throw new Error(`HTTP ${response.status}`)
        const value: unknown = await response.json()
        if (
          !value ||
          typeof value !== 'object' ||
          !('running' in value) ||
          typeof value.running !== 'boolean'
        ) {
          throw new Error('Invalid audio service status')
        }
        if (active && request === generation) {
          const nativePower = 'onDemand' in value && value.onDemand === true
          setOnDemand(nativePower)
          setBilinear(
            nativePower &&
              'bilinear' in value &&
              typeof value.bilinear === 'boolean'
              ? value.bilinear
              : undefined,
          )
          setOutputName(
            'outputName' in value && typeof value.outputName === 'string'
              ? value.outputName
              : '',
          )
          setWindowsOutput(
            'windowsOutput' in value && value.windowsOutput === true,
          )
          if ('starting' in value && value.starting === true) {
            setStatus('starting')
          } else if ('startFailed' in value && value.startFailed === true) {
            setStatus('startFailed')
          } else if (
            'stereoUnavailable' in value &&
            value.stereoUnavailable === true
          ) {
            setStatus('noStereo')
            stopAuditionSample()
          } else if ('unavailable' in value && value.unavailable === true) {
            setStatus('unavailable')
          } else if ('reconnecting' in value && value.reconnecting === true) {
            setStatus('reconnecting')
            stopAuditionSample()
          } else {
            setStatus(value.running ? 'running' : 'stopped')
            if (nativePower) reconcileOnDemandPower(value.running)
          }
        }
      } catch {
        if (active && request === generation) {
          setStatus('disconnected')
          stopAuditionSample()
        }
      }
    }
    void refresh()
    const timer = window.setInterval(refresh, 3000)
    window.addEventListener('ear-tuner:settings', refresh)
    return () => {
      active = false
      window.clearInterval(timer)
      window.removeEventListener('ear-tuner:settings', refresh)
    }
  }, [busy, status === 'unsupported'])

  async function selectFilter(selected: boolean) {
    setBusy(true)
    setFilterError(false)
    try {
      const response = await fetch('/api/live-filter', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ bilinear: selected }),
      })
      if (!response.ok) throw new Error(`HTTP ${response.status}`)
      setBilinear(selected)
    } catch {
      setFilterError(true)
    } finally {
      setBusy(false)
    }
  }

  async function setRunning(running: boolean) {
    setBusy(true)
    setError('')
    try {
      const response = await fetch('/api/audio-service', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ running }),
      })
      if (!response.ok) throw new Error(`HTTP ${response.status}`)
      setStatus(running ? 'running' : 'stopped')
      if (!running) stopAuditionSample()
    } catch {
      setError(
        running
          ? 'Could not start audio. Check your stereo output and try again.'
          : 'Could not stop audio. Try again or quit Ear Tuner.',
      )
    } finally {
      setBusy(false)
    }
  }

  const power: OnDemandPower | undefined = onDemand
    ? {
        busy: status === 'starting',
        paused:
          status === 'noStereo' ||
          status === 'reconnecting' ||
          status === 'disconnected' ||
          status === 'unavailable',
        description(enabled, bypassed) {
          if (status === 'starting')
            return 'Starting... Allow system audio recording if macOS asks.'
          if (status === 'noStereo')
            return enabled
              ? 'Paused. Ear Tuner will resume when stereo returns after a call. Turn off to cancel.'
              : 'Off. Select a stereo output or end the call, then enable again.'
          if (enabled && status === 'reconnecting')
            return 'Reconnecting to the Mac output...'
          if (status === 'disconnected' || status === 'unavailable')
            return 'Cannot confirm audio status.'
          if (status === 'startFailed') return 'Audio did not start.'
          if (enabled !== (status === 'running'))
            return 'Checking audio status...'
          if (!enabled)
            return 'Off. Enable to tune Mac playback. Audio stays on this Mac and is not recorded to disk.'
          const output = outputName || 'the system output'
          return bypassed
            ? `Tuning bypassed. Capture is active on ${output}. Turn off to stop capture.`
            : `Processing Mac audio on ${output}. Turn off to stop capture.`
        },
        error:
          status === 'startFailed'
            ? 'Could not start audio. Check your stereo output and Ear Tuner in System Settings > Privacy & Security > Screen & System Audio Recording, then enable again.'
            : undefined,
      }
    : undefined
  const controls = typeof children === 'function' ? children(power) : children
  return (
    <>
      {bilinear !== undefined && (
        <section className="deckyPreviewSection" aria-label="Live crossover">
          <h2>Live crossover</h2>
          <div style={{ display: 'flex', gap: 8 }}>
            {[false, true].map((selected) => (
              <button
                key={String(selected)}
                className="deckyPreviewButtonItem"
                aria-pressed={selected === bilinear}
                disabled={
                  busy || status === 'starting' || status === 'disconnected'
                }
                style={{
                  background: selected === bilinear ? '#14699a' : undefined,
                }}
                onClick={() => void selectFilter(selected)}
              >
                {selected ? 'Bilinear' : 'Current'}
                {selected === bilinear ? ' ✓' : ''}
              </button>
            ))}
          </div>
          {filterError && (
            <small role="alert">
              Could not confirm the crossover. Check audio status and try again.
            </small>
          )}
        </section>
      )}
      {onDemand && (status === 'stopped' || status === 'startFailed') && (
        <details className="deckyPreviewSection macSetup">
          <summary>Getting started on Mac</summary>
          <ol>
            <li>
              Select stereo headphones in System Settings → Sound. Start at low
              volume.
            </li>
            <li>
              Turn on Enable Ear Tuner. If macOS asks, allow system audio
              recording so Ear Tuner can process playback. No microphone or
              extra driver is needed.
            </li>
            <li>
              Try Voices at Weak and play the Listening Sample. Choose None to
              compare, or turn off Enable Ear Tuner to stop capture.
            </li>
          </ol>
          <p>
            By default, closing the window leaves Ear Tuner in the menu bar. Use
            the equalizer icon to reopen it or quit.
          </p>
        </details>
      )}
      {windowsOutput ? (
        <WindowsOutputControl reconnecting={status === 'reconnecting'} />
      ) : (
        !onDemand &&
        status !== 'unsupported' &&
        status !== 'unknown' &&
        status !== 'disconnected' && (
          <section className="deckyPreviewSection">
            <h2>Audio service</h2>
            <div className="deckyPreviewSectionContent">
              <button
                className="deckyPreviewButtonItem"
                disabled={busy}
                onClick={() => void setRunning(status === 'stopped')}
              >
                {busy
                  ? 'Changing audio service...'
                  : status === 'stopped'
                    ? 'Start Audio'
                    : 'Stop Audio'}
              </button>
              <small role="status">
                {status === 'reconnecting' &&
                  'Reconnecting to audio. Stop Audio cancels retries.'}
                {status === 'stopped' &&
                  'Audio is stopped. Start Audio to try again.'}
                {status === 'running' &&
                  `Audio service running on ${outputName || 'the system output'}. Disable tuning to compare, or use Stop Audio to release capture.`}
              </small>
            </div>
          </section>
        )
      )}
      {status === 'unavailable' && (
        <small role="alert">
          Audio status is unavailable. Quit and reopen Ear Tuner.
        </small>
      )}
      {status === 'disconnected' && (
        <small role="alert">
          Cannot confirm whether audio is running. If this continues, quit and
          reopen Ear Tuner.
        </small>
      )}
      {error && <small role="alert">{error}</small>}
      {(onDemand || status !== 'stopped') && controls}
    </>
  )
}
