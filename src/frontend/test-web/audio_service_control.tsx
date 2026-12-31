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
  | 'unavailable'

export function AudioServiceControl({
  children,
}: {
  children: React.ReactNode | ((power?: OnDemandPower) => React.ReactNode)
}) {
  const [status, setStatus] = React.useState<AudioStatus>('unknown')
  const [windowsOutput, setWindowsOutput] = React.useState(false)
  const [onDemand, setOnDemand] = React.useState(false)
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
          setError((current) =>
            current.startsWith('Could not check audio service:') ? '' : current,
          )
        }
      } catch (reason) {
        if (active && request === generation)
          setError(`Could not check audio service: ${String(reason)}`)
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
    } catch (reason) {
      setError(
        `Could not ${running ? 'start' : 'stop'} audio: ${String(reason)}`,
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
          status === 'unavailable',
        description(enabled) {
          if (status === 'starting')
            return 'Starting... Allow system audio recording if macOS asks.'
          if (status === 'noStereo')
            return enabled
              ? 'Paused. Ear Tuner will resume when stereo returns after a call. Turn off to cancel.'
              : 'Off. Select a stereo output or end the call, then enable again.'
          if (enabled && status === 'reconnecting')
            return 'Reconnecting to the Mac output...'
          if (status === 'unavailable') return 'Cannot confirm audio status.'
          return enabled
            ? 'Processing Mac audio. Turn off to stop capture.'
            : 'Off. Enabling uses system audio access to tune what you hear.'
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
      {windowsOutput ? (
        <WindowsOutputControl reconnecting={status === 'reconnecting'} />
      ) : (
        !onDemand &&
        status !== 'unsupported' &&
        status !== 'unknown' && (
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
              <small>
                {status === 'reconnecting' &&
                  'Reconnecting to audio. Stop Audio cancels retries.'}
                {status === 'stopped' &&
                  'Audio is stopped. Start Audio to try again.'}
                {status === 'running' &&
                  'Stop audio to release the system audio capture.'}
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
      {error && <small role="alert">{error}</small>}
      {(onDemand || status !== 'stopped') && controls}
    </>
  )
}
