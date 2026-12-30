import React from 'react'

const STANDALONE_SETTINGS_API_URL = '/api/ear-tuner'
const STORAGE_KEYS = {
  enabled: 'focus-enabled',
  separateChannels: 'focus-separate-channels',
  mode: { left: 'focus-mode-left', right: 'focus-mode-right' },
  level: { left: 'focus-level-left', right: 'focus-level-right' },
} as const
const LOAD_ERROR =
  'Could not load the latest settings. Showing last known values.'

export type FocusMode = 0 | 1 | 2 | 3 | 4
export type FocusLevel = 1 | 2 | 3
export type EarTunerSettings = {
  enabled: boolean
  separate_channels: boolean
  left_mode: FocusMode
  left_level: FocusLevel
  right_mode: FocusMode
  right_level: FocusLevel
}
export type EarTunerUpdate = EarTunerSettings & { expected: EarTunerSettings }

type Persistence = {
  get: () => Promise<EarTunerSettings>
  set: (value: EarTunerUpdate) => Promise<boolean>
}
type SettingsView = {
  value: EarTunerSettings
  error: string | null
  powerPending: boolean
}
type Edit = Partial<EarTunerSettings>

let persistence: Persistence = {
  async get() {
    const response = await fetch(STANDALONE_SETTINGS_API_URL)
    if (!response.ok)
      throw new Error(`Desktop settings request failed: ${response.status}`)
    return response.json()
  },
  async set(value) {
    const response = await fetch(STANDALONE_SETTINGS_API_URL, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(value),
      keepalive: true,
    })
    return response.ok
  },
}

export function configureDeckyPersistence(adapter: Persistence): void {
  persistence = adapter
}

function readStoredNumber<T extends number>(
  key: string,
  fallback: T,
  min: number,
  max: number,
): T {
  const storedValue = localStorage.getItem(key)
  if (storedValue === null || storedValue.trim() === '') return fallback
  const value = Number(storedValue)
  return Number.isInteger(value) && value >= min && value <= max
    ? (value as T)
    : fallback
}

function cachedSettings(): EarTunerSettings {
  return {
    enabled: localStorage.getItem(STORAGE_KEYS.enabled) === 'true',
    separate_channels:
      localStorage.getItem(STORAGE_KEYS.separateChannels) === 'true',
    left_mode: readStoredNumber(STORAGE_KEYS.mode.left, 2, 0, 4),
    left_level: readStoredNumber(STORAGE_KEYS.level.left, 2, 1, 3),
    right_mode: readStoredNumber(STORAGE_KEYS.mode.right, 2, 0, 4),
    right_level: readStoredNumber(STORAGE_KEYS.level.right, 2, 1, 3),
  }
}

function cacheSettings(value: EarTunerSettings): void {
  localStorage.setItem(STORAGE_KEYS.enabled, String(value.enabled))
  localStorage.setItem(
    STORAGE_KEYS.separateChannels,
    String(value.separate_channels),
  )
  localStorage.setItem(STORAGE_KEYS.mode.left, String(value.left_mode))
  localStorage.setItem(STORAGE_KEYS.mode.right, String(value.right_mode))
  localStorage.setItem(STORAGE_KEYS.level.left, String(value.left_level))
  localStorage.setItem(STORAGE_KEYS.level.right, String(value.right_level))
}

function sameSettings(
  left: EarTunerSettings,
  right: EarTunerSettings,
): boolean {
  return (
    left.enabled === right.enabled &&
    left.separate_channels === right.separate_channels &&
    left.left_mode === right.left_mode &&
    left.left_level === right.left_level &&
    left.right_mode === right.right_mode &&
    left.right_level === right.right_level
  )
}

// The Guide and Decky menus can unmount the controls during a write.
const listeners = new Set<(view: SettingsView) => void>()
let baseline: EarTunerSettings | undefined
let inFlight: Edit | undefined
let queued: Edit | undefined
let saveTimer: number | undefined
let readGeneration = 0
let refreshPending = false
let error: string | null = null

function currentSettings(): EarTunerSettings {
  if (!baseline) throw new Error('Ear Tuner settings are not loaded')
  return { ...baseline, ...inFlight, ...queued }
}

function publish() {
  const view = {
    value: currentSettings(),
    error,
    powerPending:
      queued?.enabled !== undefined || inFlight?.enabled !== undefined,
  }
  for (const listener of listeners) listener(view)
}

async function readSettings() {
  try {
    const saved = await persistence.get()
    if (!saved) throw new Error('Missing Ear Tuner settings')
    return saved
  } catch (reason) {
    console.error('Could not load Ear Tuner settings:', reason)
    return undefined
  }
}

export async function refreshEarTunerSettings() {
  if (inFlight || queued) {
    refreshPending = true
    publish()
    return
  }
  refreshPending = false
  const generation = ++readGeneration
  const saved = await readSettings()
  if (generation !== readGeneration) return
  if (saved) {
    baseline = saved
    if (error === LOAD_ERROR) error = null
  } else {
    baseline ??= cachedSettings()
    error ??= LOAD_ERROR
  }
  publish()
}

export function reconcileOnDemandPower(running: boolean) {
  if (baseline && baseline.enabled !== running) void refreshEarTunerSettings()
}

function clearDelay() {
  window.clearTimeout(saveTimer)
  saveTimer = undefined
}

async function flush() {
  clearDelay()
  if (inFlight || !queued || !baseline) return
  const expected = baseline
  const edits = queued
  queued = undefined
  const next = { ...expected, ...edits }
  if (sameSettings(expected, next)) {
    publish()
    if (refreshPending) void refreshEarTunerSettings()
    return
  }
  inFlight = edits
  try {
    if (!(await persistence.set({ ...next, expected })))
      throw new Error('The backend did not confirm the settings update')
    baseline = next
  } catch (reason) {
    console.error('Could not save Ear Tuner settings:', reason)
    const latest = await readSettings()
    if (latest && sameSettings(latest, next)) {
      // The write reached the host but its acknowledgement did not.
      baseline = latest
    } else if (latest && !sameSettings(latest, expected)) {
      // Queued edits were made against the losing profile, not the new one.
      baseline = latest
      queued = undefined
      clearDelay()
      error =
        'Settings changed elsewhere. Showing the latest settings. Try your change again.'
    } else if (Object.keys(edits).some((key) => !(key in (queued ?? {})))) {
      error =
        'Settings were not confirmed. Audio may still use the previous settings. Try your change again.'
    }
  }
  inFlight = undefined
  try {
    cacheSettings(baseline)
  } catch (reason) {
    console.error('Could not cache Ear Tuner settings:', reason)
    error ??= 'Could not cache settings on this device.'
  }
  publish()
  if (queued && saveTimer === undefined) void flush()
  else if (!queued && refreshPending) void refreshEarTunerSettings()
}

export function editSettings(change: Edit) {
  const current = currentSettings()
  if (sameSettings(current, { ...current, ...change })) return
  ++readGeneration
  error = null
  queued = { ...queued, ...change }
  publish()
  clearDelay()
  if ('enabled' in queued || 'left_mode' in queued || 'right_mode' in queued) {
    void flush()
  } else {
    saveTimer = window.setTimeout(flush, 150)
  }
}

export function useEarTunerSettings(visible: boolean) {
  const [view, setView] = React.useState<SettingsView | null>(null)
  React.useEffect(() => {
    if (!visible) return
    listeners.add(setView)
    window.addEventListener('focus', refreshEarTunerSettings)
    window.addEventListener('pagehide', flush)
    void refreshEarTunerSettings()
    return () => {
      listeners.delete(setView)
      if (listeners.size) return
      ++readGeneration
      window.removeEventListener('focus', refreshEarTunerSettings)
      window.removeEventListener('pagehide', flush)
      void flush()
    }
  }, [visible])
  return view
}
