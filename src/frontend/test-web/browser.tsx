import React from 'react'
import { createRoot } from 'react-dom/client'

import { App, DeckyInfoPage, stopAuditionSample } from '../decky/app'
import { refreshEarTunerSettings } from '../decky/settings'
import { AudioServiceControl } from './audio_service_control'
import { SpatialLimiterControl } from './spatial_limiter_control'
import './preview.css'
import { DeckyPreviewShell, previewDeckyUi } from './preview_ui'

function BrowserPreview() {
  const [showInfo, setShowInfo] = React.useState(false)
  const openMenu =
    'openEarTunerMenu' in window &&
    typeof window.openEarTunerMenu === 'function'
      ? window.openEarTunerMenu
      : undefined

  return (
    <DeckyPreviewShell
      title={showInfo ? 'Ear Tuner Guide' : 'Ear Tuner'}
      onBack={showInfo ? () => setShowInfo(false) : undefined}
    >
      {showInfo ? (
        <DeckyInfoPage
          deckyUi={previewDeckyUi}
          onBack={() => setShowInfo(false)}
        />
      ) : (
        <>
          {openMenu && (
            <button
              className="deckyPreviewButtonItem"
              onClick={() => openMenu()}
            >
              Desktop menu
            </button>
          )}
          <AudioServiceControl>
            {(power) => (
              <App
                deckyUi={previewDeckyUi}
                onDemandPower={power}
                spatialControl={
                  power && <SpatialLimiterControl disabled={power.busy} />
                }
                onOpenInfo={() => setShowInfo(true)}
              />
            )}
          </AudioServiceControl>
        </>
      )}
    </DeckyPreviewShell>
  )
}

document.body.classList.add('earTunerStandalone')
window.addEventListener('ear-tuner:hidden', stopAuditionSample)
window.addEventListener('ear-tuner:settings', refreshEarTunerSettings)
createRoot(document.getElementById('root')!).render(<BrowserPreview />)
