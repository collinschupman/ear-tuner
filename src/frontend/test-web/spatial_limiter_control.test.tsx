import { cleanup, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, expect, it, vi } from 'vitest'

import { SpatialLimiterControl } from './spatial_limiter_control'

vi.mock('../decky/settings', () => ({
  refreshEarTunerSettings: vi.fn(async () => {}),
}))

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

it('switches the confirmed limiter state and shows the restart warning', async () => {
  let enabled = false
  const fetchMock = vi.fn(async (_url: string, init?: RequestInit) => {
    if (init?.method === 'POST') enabled = JSON.parse(String(init.body)).enabled
    return {
      ok: true,
      json: async () => ({ available: true, enabled }),
    }
  })
  vi.stubGlobal('fetch', fetchMock)
  const user = userEvent.setup()
  render(<SpatialLimiterControl disabled={false} />)

  const toggle = await screen.findByRole('checkbox', {
    name: /Spatial limiter/,
  })
  expect(toggle.matches(':checked')).toBe(false)
  expect(screen.getByText(/briefly interrupt sound/)).toBeTruthy()
  await user.click(toggle)
  await waitFor(() => expect(toggle.matches(':checked')).toBe(true))
  expect(fetchMock).toHaveBeenCalledWith(
    '/api/spatial-limiter',
    expect.objectContaining({
      method: 'POST',
      body: '{"enabled":true,"expected":false}',
    }),
  )
})

it('reports a failed switch and keeps the confirmed state', async () => {
  vi.stubGlobal(
    'fetch',
    vi.fn(async (_url: string, init?: RequestInit) =>
      init?.method === 'POST'
        ? { ok: false, status: 503 }
        : { ok: true, json: async () => ({ available: true, enabled: false }) },
    ),
  )
  const user = userEvent.setup()
  render(<SpatialLimiterControl disabled={false} />)
  const toggle = await screen.findByRole('checkbox', {
    name: /Spatial limiter/,
  })
  await user.click(toggle)
  expect((await screen.findByRole('alert')).textContent).toContain(
    'Could not switch spatial limiter',
  )
  expect(toggle.matches(':checked')).toBe(false)
})

it('does not show the switch when comparison builds are unavailable', async () => {
  vi.stubGlobal(
    'fetch',
    vi.fn(async () => ({
      ok: true,
      json: async () => ({ available: false, enabled: false }),
    })),
  )
  render(<SpatialLimiterControl disabled={false} />)
  await waitFor(() => expect(fetch).toHaveBeenCalled())
  expect(screen.queryByRole('checkbox', { name: /Spatial limiter/ })).toBeNull()
})
