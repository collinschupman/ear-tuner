import type {
  ButtonItemProps,
  DialogButtonProps,
  FocusableProps,
  PanelSectionProps,
  PanelSectionRowProps,
  SliderFieldProps,
  ToggleFieldProps,
} from '@decky/ui'
import React from 'react'

import type { DeckyUiComponents } from '../decky/app'

let updateContextMenu: ((menu: React.ReactNode | null) => void) | undefined
const EarLabel = React.createContext<string | null>(null)

function PanelSection({ title, children }: PanelSectionProps) {
  return (
    <section
      className="deckyPreviewSection"
      aria-label={typeof title === 'string' ? title : undefined}
    >
      {title && <h2>{title}</h2>}
      <EarLabel.Provider
        value={title === 'Left ear' || title === 'Right ear' ? title : null}
      >
        <div className="deckyPreviewSectionContent">{children}</div>
      </EarLabel.Provider>
    </section>
  )
}

function PanelSectionRow({ children }: PanelSectionRowProps) {
  return <div className="deckyPreviewRow">{children}</div>
}

function Focusable({
  children,
  className,
  ref,
}: FocusableProps & React.RefAttributes<HTMLDivElement>) {
  return (
    <div ref={ref} className={className}>
      {children}
    </div>
  )
}

function DialogButton({
  children,
  className,
  disabled,
  onClick,
}: DialogButtonProps) {
  const title = React.useContext(EarLabel)
  return (
    <button
      aria-label={
        typeof title === 'string' && typeof children === 'string'
          ? `${children} · ${title}`
          : undefined
      }
      className={`deckyPreviewDialogButton ${className ?? ''}`}
      disabled={disabled}
      onClick={(event) => onClick?.(event.nativeEvent)}
    >
      {children}
    </button>
  )
}

function ToggleField({
  label,
  description,
  checked,
  disabled,
  onChange,
}: ToggleFieldProps) {
  const descriptionId = React.useId()
  return (
    <label className={`deckyPreviewToggle ${disabled ? 'disabled' : ''}`}>
      <span className="deckyPreviewItemText">
        <strong>{label}</strong>
        {description && (
          <small id={descriptionId} aria-live="polite">
            {description}
          </small>
        )}
      </span>
      <input
        type="checkbox"
        aria-label={typeof label === 'string' ? label : undefined}
        aria-describedby={description ? descriptionId : undefined}
        checked={checked}
        disabled={disabled}
        onChange={(event) => onChange?.(event.target.checked)}
      />
      <span className="deckyPreviewToggleTrack" aria-hidden="true" />
    </label>
  )
}

function SliderField({
  label,
  value,
  min = 0,
  max = 100,
  step = 1,
  notchLabels,
  disabled,
  onChange,
}: SliderFieldProps) {
  const title = React.useContext(EarLabel)
  const labelId = React.useId()
  const progress = ((value - min) / (max - min)) * 100
  const levels = notchLabels?.map((notch) => ({
    label: notch.label,
    value: notch.value ?? min + notch.notchIndex * step,
  }))
  return (
    <div className={`deckyPreviewSlider ${disabled ? 'disabled' : ''}`}>
      <strong id={labelId}>
        {title && <span className="deckyPreviewHidden">{title}: </span>}
        {label}
      </strong>
      <input
        type="range"
        aria-labelledby={labelId}
        aria-valuetext={levels?.find((level) => level.value === value)?.label}
        min={min}
        max={max}
        step={step}
        value={value}
        disabled={disabled}
        style={{ '--slider-progress': `${progress}%` } as React.CSSProperties}
        onChange={(event) => onChange?.(Number(event.target.value))}
      />
      {levels && (
        <div className="deckyPreviewNotches">
          {levels.map((level) => (
            <button
              key={level.value}
              type="button"
              disabled={disabled}
              aria-pressed={level.value === value}
              aria-label={
                typeof title === 'string'
                  ? `${level.label} · ${title}`
                  : undefined
              }
              onClick={() => onChange?.(level.value)}
            >
              {level.label}
            </button>
          ))}
        </div>
      )}
    </div>
  )
}

function ButtonItem({ label, children, disabled, onClick }: ButtonItemProps) {
  return (
    <button
      className="deckyPreviewButtonItem"
      disabled={disabled}
      onClick={(event) => onClick?.(event.nativeEvent)}
    >
      <span className="deckyPreviewItemText">
        <strong>{children}</strong>
        {label && <small>{label}</small>}
      </span>
      <span aria-hidden="true">›</span>
    </button>
  )
}

function Menu({
  label,
  cancelText,
  onCancel,
  children,
}: {
  label: string
  cancelText?: string
  onCancel?: () => void
  children?: React.ReactNode
}) {
  const dialog = React.useRef<HTMLDialogElement>(null)
  React.useLayoutEffect(() => {
    const element = dialog.current
    if (!element) return
    element.showModal()
    element.querySelector<HTMLButtonElement>('button.selected')?.focus()
    return () => element.close()
  }, [])
  return (
    <dialog
      ref={dialog}
      className="deckyPreviewMenu"
      aria-label={label}
      onCancel={onCancel}
    >
      <h2>{label}</h2>
      <div>{children}</div>
      <button onClick={onCancel}>{cancelText ?? 'Cancel'}</button>
    </dialog>
  )
}

function MenuItem({
  children,
  selected,
  onClick,
}: {
  children?: React.ReactNode
  selected?: boolean
  onClick?: (event: Event) => void
}) {
  return (
    <button
      className={selected ? 'selected' : ''}
      aria-pressed={selected}
      onClick={(event) => onClick?.(event.nativeEvent)}
    >
      <span>{children}</span>
      {selected && <span aria-hidden="true">✓</span>}
    </button>
  )
}

export const previewDeckyUi: DeckyUiComponents = {
  Navigation: {
    NavigateToExternalWeb(url) {
      const link = document.createElement('a')
      link.href = url
      link.target = '_blank'
      link.rel = 'noopener noreferrer'
      link.click()
    },
  },
  ButtonItem,
  DialogButton,
  Focusable,
  GamepadButton: {
    BUMPER_LEFT: 4,
    BUMPER_RIGHT: 5,
  },
  Menu,
  MenuItem,
  PanelSection,
  PanelSectionRow,
  SliderField,
  ToggleField,
  showContextMenu(children) {
    updateContextMenu?.(children)
    return { Hide: () => updateContextMenu?.(null) }
  },
}

export function DeckyPreviewShell({
  title,
  onBack,
  children,
}: {
  title: string
  onBack?: () => void
  children: React.ReactNode
}) {
  const [contextMenu, setContextMenu] = React.useState<React.ReactNode | null>(
    null,
  )

  React.useEffect(() => {
    updateContextMenu = setContextMenu
    return () => {
      updateContextMenu = undefined
    }
  }, [])

  return (
    <main className="deckyPreviewViewport">
      <header>
        {onBack && (
          <button type="button" onClick={onBack}>
            Back
          </button>
        )}
        <h1>{title}</h1>
      </header>
      <div className="deckyPreviewContent">{children}</div>
      {contextMenu}
    </main>
  )
}
