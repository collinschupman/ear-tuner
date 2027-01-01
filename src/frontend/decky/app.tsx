import React from 'react'
import type {
  ButtonItemProps,
  DialogButtonProps,
  FocusableProps,
  PanelSectionProps,
  PanelSectionRowProps,
  SliderFieldProps,
  ToggleFieldProps,
} from '@decky/ui'
import { auditionSampleUrl } from './audition_sample'
import { editSettings, useEarTunerSettings } from './settings'
import type { FocusLevel, FocusMode } from './settings'
import './styles.css'

export { configureDeckyPersistence } from './settings'
export type { EarTunerSettings } from './settings'

const AUDITION_SAMPLE_VOLUME = 1
const GITHUB_REPOSITORY_URL =
  'https://github.com/collinschupman/decky-ear-tuner-plugin'
const BUG_REPORT_URL = `${GITHUB_REPOSITORY_URL}/issues/new?template=bug_report.yml`
const FEATURE_REQUEST_URL = `${GITHUB_REPOSITORY_URL}/discussions/new?category=ideas`
const PRODUCT_SUMMARY =
  'Make voices, bass, higher pitches, or quiet sounds easier to hear.'
const HEADPHONE_ADVISORY =
  'For stereo headphones. Other outputs may not sound as intended.'
const SEPARATE_EARS_LABEL = 'Adjust Ears Separately'
const PLAY_SAMPLE_LABEL = 'Play'
const STOP_SAMPLE_LABEL = 'Stop'

const FOCUS_MODE_MENU_OPTIONS = [
  { value: 1, label: 'Low Frequencies' },
  { value: 2, label: 'Voices' },
  { value: 3, label: 'High Frequencies' },
  { value: 4, label: 'Quiet Sounds' },
  { value: 0, label: 'None' },
] as const

type Channel = 'left' | 'right'

type DeckyContextMenu = {
  Hide: () => void
}

type DeckyUiComponents = {
  Navigation: { NavigateToExternalWeb: (url: string) => void }
  GamepadButton: {
    BUMPER_LEFT: number
    BUMPER_RIGHT: number
  }
  PanelSection: React.ComponentType<PanelSectionProps>
  PanelSectionRow: React.ComponentType<PanelSectionRowProps>
  Focusable: React.ComponentType<
    FocusableProps & React.RefAttributes<HTMLDivElement>
  >
  DialogButton: React.ComponentType<DialogButtonProps>
  ToggleField: React.ComponentType<ToggleFieldProps>
  Menu: React.ComponentType<{
    label: string
    cancelText?: string
    onCancel?: () => void
    children?: React.ReactNode
  }>
  MenuItem: React.ComponentType<{
    children?: React.ReactNode
    selected?: boolean
    onClick?: (event: Event) => void
  }>
  SliderField: React.ComponentType<SliderFieldProps>
  ButtonItem: React.ComponentType<ButtonItemProps>
  showContextMenu: (
    children: React.ReactNode,
    parent?: EventTarget,
  ) => DeckyContextMenu
}

let pendingModeMenuRestore:
  { channel: Channel; scrollTop: number | undefined } | undefined
let pendingGuideRestore: { scrollTop: number | undefined } | undefined
let auditionAudio: HTMLAudioElement | undefined
let modeMenuOpen = false

function getAuditionAudio(): HTMLAudioElement {
  if (!auditionAudio) {
    auditionAudio = new Audio(auditionSampleUrl)
    auditionAudio.preload = 'metadata'
    auditionAudio.loop = true
    auditionAudio.volume = AUDITION_SAMPLE_VOLUME
  }
  return auditionAudio
}

export function stopAuditionSample(): void {
  if (!auditionAudio) return
  auditionAudio.pause()
  auditionAudio.currentTime = 0
}

function findScrollableAncestor(element: HTMLElement): HTMLElement | null {
  for (
    let ancestor = element.parentElement;
    ancestor;
    ancestor = ancestor.parentElement
  ) {
    const overflowY = window.getComputedStyle(ancestor).overflowY
    if (
      overflowY !== 'visible' &&
      overflowY !== 'clip' &&
      ancestor.scrollHeight > ancestor.clientHeight
    ) {
      return ancestor
    }
  }
  return null
}

function resetScrollableAncestors(element: HTMLElement): void {
  for (
    let ancestor = element.parentElement;
    ancestor;
    ancestor = ancestor.parentElement
  ) {
    const overflowY = window.getComputedStyle(ancestor).overflowY
    if (
      overflowY !== 'visible' &&
      overflowY !== 'clip' &&
      ancestor.scrollHeight > ancestor.clientHeight
    ) {
      ancestor.scrollTop = 0
    }
  }
}

function GitHubIcon() {
  return (
    <svg viewBox="0 0 24 24" aria-hidden="true">
      <path
        fill="currentColor"
        d="M12 .7a11.5 11.5 0 0 0-3.6 22.4c.6.1.8-.2.8-.6v-2.2c-3.3.7-4-1.4-4-1.4-.5-1.4-1.3-1.7-1.3-1.7-1.1-.8.1-.8.1-.8 1.2.1 1.8 1.2 1.8 1.2 1.1 1.8 2.8 1.3 3.5 1 .1-.8.4-1.3.8-1.6-2.7-.3-5.5-1.3-5.5-5.7 0-1.3.5-2.3 1.2-3.1-.1-.3-.5-1.6.1-3.1 0 0 1-.3 3.2 1.2a11.1 11.1 0 0 1 5.8 0C17 4.8 18 5.1 18 5.1c.6 1.5.2 2.8.1 3.1.8.8 1.2 1.8 1.2 3.1 0 4.4-2.8 5.4-5.5 5.7.4.4.8 1.1.8 2.1v3.4c0 .4.2.7.8.6A11.5 11.5 0 0 0 12 .7Z"
      />
    </svg>
  )
}

function QrCodeIcon() {
  return (
    <svg viewBox="0 0 24 24" aria-hidden="true">
      <path
        fill="currentColor"
        d="M3 3h7v7H3V3Zm2 2v3h3V5H5Zm9-2h7v7h-7V3Zm2 2v3h3V5h-3ZM3 14h7v7H3v-7Zm2 2v3h3v-3H5Zm9-2h3v3h-3v-3Zm4 0h3v7h-3v-3h-2v3h-2v-3h2v-2h2v-2Z"
      />
    </svg>
  )
}

function DeckyGitHubLink({
  deckyUi,
  label,
  url,
}: {
  deckyUi: DeckyUiComponents
  label: string
  url: string
}) {
  const { DialogButton } = deckyUi
  const openUrl = () => deckyUi.Navigation.NavigateToExternalWeb(url)

  return (
    <div className="deckyGitHubLink">
      <span className="deckyGitHubIcon">
        <GitHubIcon />
      </span>
      <DialogButton className="deckyGitHubButton" onClick={openUrl}>
        <span className="deckyGitHubButtonContent">
          <span>{label}</span>
          <QrCodeIcon />
        </span>
      </DialogButton>
    </div>
  )
}

export function DeckyInfoPage({
  deckyUi,
  onBack,
  desktop = false,
}: {
  deckyUi: DeckyUiComponents
  onBack: () => void
  desktop?: boolean
}) {
  const { ButtonItem, Focusable } = deckyUi
  const guidePageRef = React.useRef<HTMLDivElement>(null)

  const resetGuideScroll = React.useCallback((element: HTMLElement) => {
    resetScrollableAncestors(element)
    window.requestAnimationFrame(() => {
      resetScrollableAncestors(element)
    })
  }, [])

  React.useLayoutEffect(() => {
    if (guidePageRef.current) resetGuideScroll(guidePageRef.current)
  }, [resetGuideScroll])

  const returnToControls = (event: Event) => {
    event.stopPropagation()
    onBack()
  }

  const scrollGuideToTop = (event: Event) => {
    const guideTop = event.currentTarget
    if (guideTop instanceof HTMLElement) resetGuideScroll(guideTop)
  }

  return (
    <Focusable
      ref={guidePageRef}
      className="earTunerPlugin deckyPanel deckyInfoPage"
      flow-children="vertical"
      navEntryPreferPosition={0}
      onCancel={returnToControls}
      onCancelActionDescription="Back to Controls"
      onCancelButton={returnToControls}
    >
      <Focusable
        aria-label="Beginning of Ear Tuner guide"
        className="deckyGuideTop"
        noFocusRing
        preferredFocus
        onActivate={scrollGuideToTop}
        onGamepadFocus={scrollGuideToTop}
        tabIndex={0}
      >
        <h2>How to Use Ear Tuner</h2>
        <p>
          Tune both ears together, or adjust each ear independently when their
          needs differ.
        </p>
      </Focusable>

      <h3>Quick Start</h3>
      <ol>
        <li>
          Start at low volume. Turn on <strong>Enable Ear Tuner</strong>.
        </li>
        <li>
          Play audio from a game, or start the <strong>Listening Sample</strong>
          .
        </li>
        <li>
          Turn on <strong>{SEPARATE_EARS_LABEL}</strong> only when each ear
          needs different settings.
        </li>
        <li>
          Select <strong>Change</strong>, choose a focus mode, then set its
          strength from Weak to Strong.
        </li>
      </ol>

      <h3>Focus Modes</h3>
      <ul>
        <li>
          <strong>Low Frequencies</strong> emphasizes bass and lower-pitched
          sounds.
        </li>
        <li>
          <strong>Voices</strong> boosts quieter sounds in the speech range,
          including music and effects. It does not separate dialogue.
        </li>
        <li>
          <strong>High Frequencies</strong> emphasizes higher-pitched sounds.
        </li>
        <li>
          <strong>Quiet Sounds</strong> raises softer sounds while controlling
          louder peaks.
        </li>
        <li>
          <strong>None</strong> leaves the selected ear unprocessed.
        </li>
      </ul>

      <h3>Listening Sample</h3>
      <p>
        <strong>{PLAY_SAMPLE_LABEL}</strong> starts a stereo sample that repeats
        while you adjust settings. Choose <strong>None</strong> to compare
        without restarting the sample. Select{' '}
        <strong>{STOP_SAMPLE_LABEL}</strong> to stop playback.
      </p>

      <h3>Help & Feedback</h3>
      <DeckyGitHubLink
        deckyUi={deckyUi}
        label="Report an Issue"
        url={
          desktop
            ? 'https://github.com/collinschupman/ear-tuner/issues/new?template=bug_report.yml'
            : BUG_REPORT_URL
        }
      />
      <DeckyGitHubLink
        deckyUi={deckyUi}
        label="Suggest an Idea"
        url={
          desktop
            ? 'https://github.com/collinschupman/ear-tuner/issues/new?template=feature_request.yml'
            : FEATURE_REQUEST_URL
        }
      />
      <ButtonItem
        tooltip="Return to the Ear Tuner controls."
        layout="below"
        onClick={onBack}
      >
        Back to Controls
      </ButtonItem>
      <div className="versionLabel">Version {__APP_VERSION__}</div>
    </Focusable>
  )
}

export function DeckyPluginContent({
  deckyUi,
  quickAccessVisible = true,
}: {
  deckyUi: DeckyUiComponents
  quickAccessVisible?: boolean
}) {
  const [showGuide, setShowGuide] = React.useState(false)

  return showGuide ? (
    <DeckyInfoPage deckyUi={deckyUi} onBack={() => setShowGuide(false)} />
  ) : (
    <App
      deckyUi={deckyUi}
      onOpenInfo={() => setShowGuide(true)}
      quickAccessVisible={quickAccessVisible}
    />
  )
}

function DeckyChannelControls({
  deckyUi,
  channel,
  name,
  enabled,
  mode,
  level,
  onModeChange,
  onLevelChange,
}: {
  deckyUi: DeckyUiComponents
  channel: Channel
  name: string
  enabled: boolean
  mode: FocusMode
  level: FocusLevel
  onModeChange: (value: FocusMode) => void
  onLevelChange: (value: FocusLevel) => void
}) {
  const { PanelSection, PanelSectionRow, SliderField } = deckyUi

  return (
    <PanelSection title={name}>
      <PanelSectionRow>
        <DeckyMenuSelector
          deckyUi={deckyUi}
          channel={channel}
          label="Current Focus Mode:"
          value={mode}
          disabled={!enabled}
          onChange={onModeChange}
        />
      </PanelSectionRow>
      {mode !== 0 && (
        <PanelSectionRow>
          <SliderField
            label="Adjustment level"
            tooltip="Set how strongly the selected focus mode is applied."
            value={level}
            min={1}
            max={3}
            step={1}
            notchCount={3}
            notchLabels={[
              { notchIndex: 0, value: 1, label: 'Weak' },
              { notchIndex: 1, value: 2, label: 'Medium' },
              { notchIndex: 2, value: 3, label: 'Strong' },
            ]}
            showValue={false}
            disabled={!enabled}
            onChange={(value) => onLevelChange(value as FocusLevel)}
          />
        </PanelSectionRow>
      )}
    </PanelSection>
  )
}

function DeckyMenuSelector({
  deckyUi,
  channel,
  label,
  value,
  disabled,
  onChange,
}: {
  deckyUi: DeckyUiComponents
  channel: Channel
  label: string
  value: FocusMode
  disabled: boolean
  onChange: (value: FocusMode) => void
}) {
  const { DialogButton, Menu, MenuItem, showContextMenu } = deckyUi
  const selectorRef = React.useRef<HTMLDivElement>(null)

  React.useEffect(() => {
    if (pendingModeMenuRestore?.channel !== channel) return
    const focusTarget =
      selectorRef.current?.querySelector<HTMLElement>('button') ?? null
    if (!focusTarget) return
    const scrollContainer = findScrollableAncestor(focusTarget)
    focusTarget.focus({ preventScroll: true })
    if (scrollContainer && pendingModeMenuRestore.scrollTop !== undefined) {
      scrollContainer.scrollTop = pendingModeMenuRestore.scrollTop
    }
    pendingModeMenuRestore = undefined
  }, [channel])

  const showMenu = () => {
    const focusTarget =
      selectorRef.current?.querySelector<HTMLElement>('button') ?? null
    const scrollContainer = focusTarget
      ? findScrollableAncestor(focusTarget)
      : null
    const scrollTop = scrollContainer?.scrollTop
    let contextMenu: DeckyContextMenu | undefined
    const closeMenu = () => {
      modeMenuOpen = false
      pendingModeMenuRestore = { channel, scrollTop }
      contextMenu?.Hide()
      window.setTimeout(() => {
        if (!focusTarget?.isConnected) return
        focusTarget.focus({ preventScroll: true })
        if (scrollContainer && scrollTop !== undefined) {
          scrollContainer.scrollTop = scrollTop
        }
        pendingModeMenuRestore = undefined
      }, 0)
    }
    modeMenuOpen = true
    contextMenu = showContextMenu(
      <Menu
        label="Select Ear Tuner Area You'd Like To Boost"
        cancelText="Return"
        onCancel={closeMenu}
      >
        {FOCUS_MODE_MENU_OPTIONS.map((option) => (
          <MenuItem
            key={option.value}
            selected={option.value === value}
            onClick={() => {
              onChange(option.value)
              closeMenu()
            }}
          >
            {option.label}
          </MenuItem>
        ))}
      </Menu>,
      focusTarget ?? undefined,
    )
  }

  return (
    <div ref={selectorRef} className="earTunerModeSelector">
      <div className="earTunerSelectedMode" aria-live="polite">
        <span>{label}</span>
        <strong>
          {
            FOCUS_MODE_MENU_OPTIONS.find((option) => option.value === value)
              ?.label
          }
        </strong>
      </div>
      <DialogButton
        className="earTunerChangeModeButton"
        disabled={disabled}
        onClick={showMenu}
      >
        Change
      </DialogButton>
    </div>
  )
}

function SamplePlayer({
  deckyUi,
  enabled,
}: {
  deckyUi: DeckyUiComponents
  enabled: boolean
}) {
  const { DialogButton, PanelSectionRow } = deckyUi
  const [playing, setPlaying] = React.useState(false)
  const [playbackError, setPlaybackError] = React.useState(false)

  React.useEffect(() => {
    const audio = getAuditionAudio()
    const updatePlaying = () => setPlaying(!audio.paused)
    const reportError = () => setPlaybackError(true)
    audio.addEventListener('play', updatePlaying)
    audio.addEventListener('pause', updatePlaying)
    audio.addEventListener('ended', updatePlaying)
    audio.addEventListener('error', reportError)
    updatePlaying()

    return () => {
      audio.removeEventListener('play', updatePlaying)
      audio.removeEventListener('pause', updatePlaying)
      audio.removeEventListener('ended', updatePlaying)
      audio.removeEventListener('error', reportError)
    }
  }, [])

  const togglePlayback = async () => {
    const audio = getAuditionAudio()
    if (!audio.paused) {
      stopAuditionSample()
      return
    }
    setPlaybackError(false)
    try {
      await audio.play()
    } catch (error) {
      setPlaybackError(true)
      console.error('Could not play the audition sample:', error)
    }
  }

  const playbackActionLabel = playing ? STOP_SAMPLE_LABEL : PLAY_SAMPLE_LABEL

  return (
    <div className="earTunerSamplePreview">
      <PanelSectionRow>
        <div className="earTunerSampleControl">
          <DialogButton
            className="earTunerSampleButton"
            disabled={!enabled && !playing}
            onClick={() => void togglePlayback()}
          >
            {playbackActionLabel}
          </DialogButton>
        </div>
      </PanelSectionRow>
      {playbackError && (
        <div className="sampleError" role="alert">
          Sample unavailable. Try again.
        </div>
      )}
    </div>
  )
}

export type OnDemandPower = {
  description: (enabled: boolean, bypassed?: boolean) => string
  busy: boolean
  paused?: boolean
  error?: string
}

export default App
export function App({
  deckyUi,
  onOpenInfo,
  quickAccessVisible = true,
  onDemandPower,
}: {
  deckyUi: DeckyUiComponents
  onOpenInfo?: () => void
  quickAccessVisible?: boolean
  onDemandPower?: OnDemandPower
}) {
  const settings = useEarTunerSettings(quickAccessVisible)
  const hydrated = settings !== null
  const guideButtonRef = React.useRef<HTMLDivElement>(null)
  const captureOff = !!onDemandPower && settings?.value.enabled === false

  React.useEffect(() => {
    if (captureOff) stopAuditionSample()
  }, [captureOff])

  React.useEffect(() => {
    if (!quickAccessVisible || !hydrated || !pendingGuideRestore) return
    const focusTarget =
      guideButtonRef.current?.querySelector<HTMLElement>('button') ?? null
    if (!focusTarget) return
    const scrollContainer = findScrollableAncestor(focusTarget)
    focusTarget.focus({ preventScroll: true })
    if (scrollContainer && pendingGuideRestore.scrollTop !== undefined) {
      scrollContainer.scrollTop = pendingGuideRestore.scrollTop
    }
    pendingGuideRestore = undefined
  }, [hydrated, quickAccessVisible])

  const openInfo = () => {
    if (!onOpenInfo) return
    const focusTarget =
      guideButtonRef.current?.querySelector<HTMLElement>('button') ?? null
    const scrollContainer = focusTarget
      ? findScrollableAncestor(focusTarget)
      : null
    pendingGuideRestore = { scrollTop: scrollContainer?.scrollTop }
    onOpenInfo()
  }

  React.useEffect(() => {
    if (!quickAccessVisible && !modeMenuOpen) stopAuditionSample()
  }, [quickAccessVisible])

  React.useEffect(
    () => () => {
      if (!modeMenuOpen) stopAuditionSample()
    },
    [],
  )

  const {
    ButtonItem,
    Focusable,
    GamepadButton,
    PanelSection,
    PanelSectionRow,
    ToggleField,
  } = deckyUi
  if (!hydrated) {
    return (
      <div className="earTunerPlugin deckyPanel">
        <PanelSection title="Ear Tuner">
          <div className="headphoneNotice" role="status" aria-live="polite">
            Loading Ear Tuner settings...
          </div>
        </PanelSection>
      </div>
    )
  }
  const { enabled, separate_channels: separateChannels } = settings.value
  const bypassed =
    settings.value.left_mode === 0 &&
    (!separateChannels || settings.value.right_mode === 0)
  const canTune = enabled || !!onDemandPower
  const powerBusy =
    !!onDemandPower && (settings.powerPending || onDemandPower.busy)
  const error = onDemandPower?.error ?? settings.error
  return (
    <Focusable
      actionDescriptionMap={{
        [GamepadButton.BUMPER_RIGHT]: 'Next page',
      }}
      onButtonDown={(event) => {
        if (event.detail.button === GamepadButton.BUMPER_RIGHT) {
          event.stopPropagation()
          openInfo()
        }
      }}
    >
      <div className="earTunerPlugin deckyPanel">
        <PanelSection>
          <div className="headphoneNotice" role="note">
            {HEADPHONE_ADVISORY}
          </div>
          <p className="earTunerIntroduction">{PRODUCT_SUMMARY}</p>
          <ToggleField
            label="Enable Ear Tuner"
            description={
              onDemandPower && settings.powerPending && !onDemandPower.busy
                ? enabled
                  ? 'Starting...'
                  : 'Stopping...'
                : (onDemandPower?.description(enabled, bypassed) ??
                  (enabled ? 'Enabled' : 'Disabled'))
            }
            tooltip="Enable Ear Tuner for the current audio output."
            checked={enabled}
            disabled={powerBusy}
            onChange={(value) => editSettings({ enabled: value })}
          />
          {error && (
            <div className="sampleError" role="alert">
              {error}
            </div>
          )}
        </PanelSection>
        <div className="earTunerUsageInstructions">
          <p>Play audio from a game, or use the sample below while tuning.</p>
        </div>
        <PanelSection title="Listening Sample">
          <SamplePlayer
            deckyUi={deckyUi}
            enabled={enabled && !powerBusy && !onDemandPower?.paused}
          />
        </PanelSection>
        <div className="earTunerUsageInstructions">
          <p>
            Choose whether to adjust both ears together or each ear separately.
            Then select a focus mode and strength.
          </p>
        </div>
        <PanelSection>
          <ToggleField
            label={SEPARATE_EARS_LABEL}
            tooltip="Use different focus modes and strengths for the left and right ears."
            checked={separateChannels}
            disabled={!canTune}
            onChange={(value) => editSettings({ separate_channels: value })}
          />
        </PanelSection>
        <DeckyChannelControls
          deckyUi={deckyUi}
          channel="left"
          name={separateChannels ? 'Left ear' : 'Both ears'}
          enabled={canTune}
          mode={settings.value.left_mode}
          level={settings.value.left_level}
          onModeChange={(mode) => editSettings({ left_mode: mode })}
          onLevelChange={(value) => editSettings({ left_level: value })}
        />
        {separateChannels && (
          <DeckyChannelControls
            deckyUi={deckyUi}
            channel="right"
            name="Right ear"
            enabled={canTune}
            mode={settings.value.right_mode}
            level={settings.value.right_level}
            onModeChange={(mode) => editSettings({ right_mode: mode })}
            onLevelChange={(value) => editSettings({ right_level: value })}
          />
        )}
        <PanelSection title="Help & Project">
          <PanelSectionRow>
            <p className="helpActionDescription">
              Usage, help, and project links.
            </p>
          </PanelSectionRow>
          <div ref={guideButtonRef}>
            <ButtonItem
              tooltip="Open the Ear Tuner guide."
              layout="below"
              onClick={openInfo}
            >
              Ear Tuner Guide
            </ButtonItem>
          </div>
        </PanelSection>
      </div>
    </Focusable>
  )
}
export type { DeckyUiComponents }
