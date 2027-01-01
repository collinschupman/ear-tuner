import { act, cleanup, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'

import { App } from '../decky/app'
import { AudioServiceControl } from './audio_service_control'
import { previewDeckyUi } from './preview_ui'

beforeEach(() => {
  vi.spyOn(HTMLMediaElement.prototype, 'pause').mockImplementation(() => {})
})

afterEach(() => {
  cleanup()
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

it('switches the live crossover without changing power or tuning', async () => {
  let bilinear = false
  const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
    if (url === '/api/live-filter')
      bilinear = JSON.parse(String(init?.body)).bilinear
    return {
      ok: true,
      json: async () => ({ running: true, onDemand: true, bilinear }),
    }
  })
  vi.stubGlobal('fetch', fetchMock)
  render(<AudioServiceControl>Controls</AudioServiceControl>)
  await userEvent.click(await screen.findByRole('button', { name: /Bilinear/ }))
  expect(
    screen.getByRole('button', { name: /Bilinear/, pressed: true }),
  ).toBeTruthy()
  expect(
    fetchMock.mock.calls.filter(([, init]) => init?.method === 'POST'),
  ).toEqual([
    [
      '/api/live-filter',
      expect.objectContaining({ body: '{"bilinear":true}' }),
    ],
  ])
})

it('stops and restarts audio while keeping the desktop page open', async () => {
  let running = true
  const fetchMock = vi.fn(async (_url: string, init?: RequestInit) => {
    if (init?.method === 'POST') running = JSON.parse(String(init.body)).running
    return { ok: true, status: 200, json: async () => ({ running }) }
  })
  vi.stubGlobal('fetch', fetchMock)
  const user = userEvent.setup()
  render(
    <AudioServiceControl>
      <div>Audio settings</div>
    </AudioServiceControl>,
  )

  await user.click(await screen.findByRole('button', { name: 'Stop Audio' }))
  expect(screen.queryByText('Getting started on Mac')).toBeNull()
  expect(
    await screen.findByRole('button', { name: 'Start Audio' }),
  ).toBeTruthy()
  expect(screen.queryByText('Audio settings')).toBeNull()
  expect(fetchMock).toHaveBeenCalledWith(
    '/api/audio-service',
    expect.objectContaining({ method: 'POST', body: '{"running":false}' }),
  )
  await user.click(screen.getByRole('button', { name: 'Start Audio' }))
  expect(await screen.findByRole('button', { name: 'Stop Audio' })).toBeTruthy()
  expect(screen.getByText('Audio settings')).toBeTruthy()
})

it('offers Mac setup before capture without starting the service', async () => {
  const fetchMock = vi.fn(async () => ({
    ok: true,
    json: async () => ({ onDemand: true, running: false }),
  }))
  vi.stubGlobal('fetch', fetchMock)
  render(<AudioServiceControl>Controls</AudioServiceControl>)
  await userEvent.click(await screen.findByText('Getting started on Mac'))
  expect(screen.queryByText('Live crossover')).toBeNull()
  expect(
    screen.getByText(/allow system audio recording/).closest('details')?.open,
  ).toBe(true)
  expect(fetchMock.mock.calls).toEqual([['/api/audio-service']])
})

it('updates a replacement Mac window when a pending Enable finishes without focus', async () => {
  vi.useFakeTimers()
  let running = false
  const fetchMock = vi.fn(async (url: string, _init?: RequestInit) => ({
    ok: true,
    json: async () =>
      url === '/api/audio-service'
        ? {
            onDemand: true,
            starting: !running,
            running,
            outputName: 'USB Headphones',
          }
        : {
            enabled: running,
            separate_channels: false,
            left_mode: 2,
            right_mode: 2,
            left_level: 2,
            right_level: 2,
          },
  }))
  vi.stubGlobal('fetch', fetchMock)
  await act(async () => {
    render(
      <AudioServiceControl>
        {(power) => <App deckyUi={previewDeckyUi} onDemandPower={power} />}
      </AudioServiceControl>,
    )
  })
  const toggle = screen.getByRole('checkbox', { name: /Enable Ear Tuner/ })
  expect(toggle.hasAttribute('disabled')).toBe(true)
  expect(toggle.matches(':checked')).toBe(false)
  running = true
  await act(async () => vi.advanceTimersByTimeAsync(3000))
  expect(toggle.matches(':checked')).toBe(true)
  expect(toggle.hasAttribute('disabled')).toBe(false)
  expect(
    screen.getByText(/Processing Mac audio on USB Headphones/),
  ).toBeTruthy()
  expect(fetchMock.mock.calls.some(([, init]) => init?.method === 'POST')).toBe(
    false,
  )
})

it('keeps Mac tuning visible without a second power switch after capture fails', async () => {
  const fetchMock = vi.fn(async () => ({
    ok: true,
    json: async () => ({ running: false, onDemand: true, startFailed: true }),
  }))
  vi.stubGlobal('fetch', fetchMock)
  render(
    <AudioServiceControl>
      {(power) => (
        <>
          <div>Audio settings</div>
          {power?.error && <div role="alert">{power.error}</div>}
        </>
      )}
    </AudioServiceControl>,
  )
  expect((await screen.findByRole('alert')).textContent).toContain(
    'System Settings',
  )
  expect(screen.getByText('Audio settings')).toBeTruthy()
  expect(screen.queryByText('Audio service')).toBeNull()
  expect(screen.queryByRole('button')).toBeNull()
})

it('explains a lost stereo output without blocking Mac power or promising a restart while off', async () => {
  vi.stubGlobal(
    'fetch',
    vi.fn(async () => ({
      ok: true,
      json: async () => ({
        running: false,
        onDemand: true,
        stereoUnavailable: true,
      }),
    })),
  )
  render(
    <AudioServiceControl>
      {(power) =>
        power && (
          <>
            <button disabled={power.busy}>{power.description(true)}</button>
            <span>{power.description(false)}</span>
            {!power.paused && <span>Play sample</span>}
          </>
        )
      }
    </AudioServiceControl>,
  )
  const power = await screen.findByRole('button', {
    name: /resume when stereo returns/i,
  })
  expect(power.hasAttribute('disabled')).toBe(false)
  expect(screen.getByText(/then enable again/)).toBeTruthy()
  expect(screen.queryByText('Play sample')).toBeNull()
})

it('replaces stale Mac processing status until the service responds again', async () => {
  const status = {
    ok: true,
    json: async () => ({ onDemand: true, running: true }),
  }
  vi.stubGlobal(
    'fetch',
    vi
      .fn()
      .mockResolvedValueOnce(status)
      .mockRejectedValueOnce(new TypeError('Failed to fetch'))
      .mockResolvedValue(status),
  )
  render(
    <AudioServiceControl>
      {(power) => power?.description(true)}
    </AudioServiceControl>,
  )
  await screen.findByText(/Processing Mac audio/)
  const refresh = () => {
    window.dispatchEvent(new Event('ear-tuner:settings'))
  }
  await act(refresh)
  expect((await screen.findByRole('alert')).textContent).toContain(
    'quit and reopen',
  )
  expect(screen.queryByText(/Processing Mac audio|Failed to fetch/)).toBeNull()
  await act(refresh)
  await screen.findByText(/Processing Mac audio/)
  expect(screen.queryByRole('alert')).toBeNull()
})

it('reports failed stop requests without claiming audio stopped', async () => {
  vi.stubGlobal(
    'fetch',
    vi.fn(async (_url: string, init?: RequestInit) =>
      init?.method === 'POST'
        ? { ok: false, status: 503 }
        : { ok: true, status: 200, json: async () => ({ running: true }) },
    ),
  )
  const user = userEvent.setup()
  render(<AudioServiceControl>Audio settings</AudioServiceControl>)
  await user.click(await screen.findByRole('button', { name: 'Stop Audio' }))
  expect((await screen.findByRole('alert')).textContent).toContain(
    'Could not stop audio',
  )
  expect(screen.getByRole('button', { name: 'Stop Audio' })).toBeTruthy()
})

it('does not show the control on unsupported desktop hosts', async () => {
  vi.stubGlobal(
    'fetch',
    vi.fn(async () => ({ ok: false, status: 404 })),
  )
  render(<AudioServiceControl>Audio settings</AudioServiceControl>)
  expect(await screen.findByText('Audio settings')).toBeTruthy()
  await vi.waitFor(() => expect(screen.queryByText('Audio service')).toBeNull())
})

it('allows a user to cancel reconnection instead of starting a second capture', async () => {
  const fetchMock = vi.fn(async () => ({
    ok: true,
    json: async () => ({ running: false, reconnecting: true }),
  }))
  vi.stubGlobal('fetch', fetchMock)
  const user = userEvent.setup()
  render(<AudioServiceControl>Audio settings</AudioServiceControl>)
  await user.click(await screen.findByRole('button', { name: 'Stop Audio' }))
  expect(fetchMock).toHaveBeenCalledWith(
    '/api/audio-service',
    expect.objectContaining({ method: 'POST', body: '{"running":false}' }),
  )
})

it('never selects a fallback Windows output and reloads the confirmed selection on failure', async () => {
  const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
    if (init?.method === 'POST') return { ok: false, status: 503 }
    return {
      ok: true,
      json: async () =>
        url === '/api/audio-service'
          ? { running: false, reconnecting: true, windowsOutput: true }
          : { selected: 'usb', outputs: [{ uid: 'bt', name: 'Headset' }] },
    }
  })
  vi.stubGlobal('fetch', fetchMock)
  const user = userEvent.setup()
  render(<AudioServiceControl>Audio settings</AudioServiceControl>)
  const output = await screen.findByDisplayValue('Output disconnected')
  expect(screen.getByRole('status').textContent).toContain('VB-CABLE')
  expect(screen.queryByRole('button', { name: /Audio/ })).toBeNull()
  await user.selectOptions(output, 'bt')
  expect(
    fetchMock.mock.calls.filter(([, init]) => init?.method === 'POST'),
  ).toEqual([])
  await user.click(screen.getByRole('button', { name: 'Switch output' }))
  expect(fetchMock).toHaveBeenCalledWith(
    '/api/windows-output',
    expect.objectContaining({
      method: 'POST',
      body: '{"uid":"bt","expected":"usb"}',
    }),
  )
  expect((await screen.findByRole('alert')).textContent).toContain(
    'Could not confirm',
  )
  expect(await screen.findByDisplayValue('Output disconnected')).toBeTruthy()
})
