import React from 'react'
import {
  plan,
  record,
  settings,
  summarize,
  type Answer,
  type Bank,
  type Trial,
} from './study'
import './lab.css'

const questions = {
  words: [
    'Dialogue',
    'Which word did you hear?',
    'Listen for one of these words in the sentence. Ignore the music and effects.',
  ],
  steps: [
    'Direction',
    'Where was the footstep?',
    'Listen for the soft tap after the loud impact. Place the tap, not the impact.',
  ],
  comfort: [
    'Comfort',
    'Which impact felt more comfortable?',
    'Compare the same short hits. Listen for how clearly the quieter chime comes through afterward.',
  ],
  pumping: [
    'Comfort',
    'Which background sounded steadier?',
    'Listen for the music dipping and swelling around the bass. Pick the version with less of that effect.',
  ],
}

function Title({ children }: { children: React.ReactNode }) {
  const ref = React.useRef<HTMLHeadingElement>(null)
  React.useEffect(() => {
    ref.current?.focus()
  }, [])
  return (
    <h1 ref={ref} tabIndex={-1}>
      {children}
    </h1>
  )
}

function Playback({
  sources,
  labels,
  children,
}: {
  sources: string[]
  labels: string[]
  children: (ready: boolean, plays: number[]) => React.ReactNode
}) {
  const ref = React.useRef<HTMLAudioElement>(null)
  const attempt = React.useRef(0)
  const [plays, setPlays] = React.useState(() => sources.map(() => 0))
  const [active, setActive] = React.useState<number | null>(null)
  const [progress, setProgress] = React.useState(0)
  const [error, setError] = React.useState(false)
  React.useEffect(() => {
    const media = ref.current
    return () => {
      ++attempt.current
      media?.pause()
    }
  }, [])

  function failed() {
    setActive(null)
    setError(true)
  }

  function toggle(index: number) {
    const media = ref.current
    if (!media) return failed()
    const id = ++attempt.current
    setError(false)
    setProgress(0)
    if (active !== null) {
      media.pause()
      setActive(null)
      return
    }
    setActive(index)
    media.src = sources[index]
    void media.play().catch(() => {
      if (attempt.current === id) failed()
    })
  }

  return (
    <>
      <audio
        ref={ref}
        preload="none"
        onError={failed}
        onTimeUpdate={({ currentTarget: audio }) => {
          if (audio.duration > 0)
            setProgress(audio.currentTime / audio.duration)
        }}
        onEnded={() => {
          if (active === null) return
          setPlays((counts) => counts.map((n, i) => (i === active ? n + 1 : n)))
          setActive(null)
        }}
      />
      <div className="playback">
        {labels.map((label, i) => {
          const playing = active === i
          const action = playing ? 'Stop' : plays[i] ? 'Replay' : 'Play'
          return (
            <button
              type="button"
              key={label}
              className={`play ${playing ? 'playing' : ''}`}
              disabled={active !== null && !playing}
              onClick={() => toggle(i)}
            >
              <svg
                viewBox="0 0 20 20"
                width="18"
                height="18"
                aria-hidden="true"
              >
                <path
                  fill="currentColor"
                  d={playing ? 'M4 4h12v12H4z' : 'M4 2l14 8-14 8z'}
                />
              </svg>
              {action} {label}
              {playing && (
                <span
                  className="elapsed"
                  style={{ width: `${100 * progress}%` }}
                />
              )}
            </button>
          )
        })}
      </div>
      {error && (
        <p role="alert">
          The clip could not play. Try again, or open the file in a browser with
          FLAC support.
        </p>
      )}
      {children(!error && active === null && plays.every((n) => n > 0), plays)}
    </>
  )
}

function Intro({ bank, start }: { bank: Bank; start: () => void }) {
  return (
    <div className="intro">
      <section>
        <p className="eyebrow">22 rounds &nbsp; / &nbsp; About 5 minutes</p>
        <Title>
          What did you <em>hear?</em>
        </Title>
        <p className="lede">
          Find out how different settings sound to you. The clips are matched
          for loudness, and the settings stay hidden until the end.
        </p>
        <ol className="agenda">
          <li>
            <b>01</b>
            <div>
              <strong>Dialogue</strong>Pick a word out of a busy mix.
            </div>
          </li>
          <li>
            <b>02</b>
            <div>
              <strong>Direction</strong>Locate a footstep after a loud hit.
            </div>
          </li>
          <li>
            <b>03</b>
            <div>
              <strong>Comfort</strong>Compare two versions of the same scene.
            </div>
          </li>
        </ol>
      </section>
      <section className="panel setup">
        <svg
          className="headphones"
          viewBox="0 0 220 122"
          fill="none"
          stroke="currentColor"
          strokeWidth="5"
          aria-hidden="true"
        >
          <path d="M41 87V76a69 69 0 0 1 138 0v11" />
          <rect x="34" y="68" width="34" height="48" rx="12" />
          <rect x="152" y="68" width="34" height="48" rx="12" />
          <path
            className="signal"
            strokeLinecap="round"
            d="M86 85v8m12-20v32m12-46v60m12-42v24m12-18v12"
          />
        </svg>
        <h2>Check your headphones</h2>
        <p>
          Start at low volume. Use stereo headphones and turn off Ear Tuner,
          mono audio and other sound processing.
        </p>
        <Playback sources={bank.check} labels={['left', 'right']}>
          {(ready) => (
            <>
              <p className="hint" role="status">
                {ready
                  ? 'If the sides match, keep your volume steady.'
                  : 'Play both sides before you start.'}
              </p>
              <button className="primary" disabled={!ready} onClick={start}>
                Start listening <span aria-hidden="true">&rarr;</span>
              </button>
            </>
          )}
        </Playback>
      </section>
    </div>
  )
}

function Round({
  trial,
  number,
  total,
  submit,
}: {
  trial: Trial
  number: number
  total: number
  submit: (answer: Answer) => void
}) {
  const [choice, choose] = React.useState('')
  const [section, title, hint] = questions[trial.question]
  const pair = trial.answer === null
  return (
    <section className="round">
      <div className="row">
        <span className="eyebrow">{section}</span>
        <span>
          Round {number} of {total}
        </span>
      </div>
      <progress aria-label="Rounds completed" max={total} value={number - 1} />
      <div className="panel">
        <Title>{title}</Title>
        <p>{hint}</p>
        <Playback
          sources={trial.clips.map((c) => c.src)}
          labels={pair ? ['A', 'B'] : ['clip']}
        >
          {(ready, plays) => (
            <>
              <fieldset
                disabled={!ready}
                className={`choices ${trial.question}`}
              >
                <legend>Your answer</legend>
                {trial.choices.map((option) => (
                  <label
                    key={option}
                    className={choice === option ? 'selected' : ''}
                  >
                    <input
                      type="radio"
                      name="answer"
                      value={option}
                      checked={choice === option}
                      onChange={() => choose(option)}
                    />
                    {option}
                  </label>
                ))}
              </fieldset>
              <div className="row actions">
                <span className="hint" role="status">
                  {ready
                    ? 'Replay if you like. No time limit.'
                    : `Listen to ${pair ? 'both clips' : 'the full clip'} before choosing.`}
                </span>
                <button
                  className="primary"
                  disabled={!ready || !choice}
                  onClick={() => submit(record(trial, choice, plays))}
                >
                  {number === total ? 'See my results' : 'Next round'}{' '}
                  <span aria-hidden="true">&rarr;</span>
                </button>
              </div>
            </>
          )}
        </Playback>
      </div>
    </section>
  )
}

function Results({
  answers,
  restart,
}: {
  answers: Answer[]
  restart: () => void
}) {
  const report = summarize(answers)
  const json = JSON.stringify(report, null, 2)
  const { words, steps, pairs } = report
  return (
    <section className="results">
      <p className="eyebrow">All {answers.length} rounds complete</p>
      <Title>Your listening results</Title>
      <p className="lede">
        For dialogue and direction, you heard three different clips per setting.
        This is a small comparison, not a hearing test or proof that one setting
        is better. Some settings are experiments only.
      </p>
      <div className="scores">
        {[words, steps].map((score, i) => (
          <section className="panel" key={i}>
            <h2>{i === 0 ? 'Dialogue' : 'Direction'}</h2>
            <p className="score">
              <b>
                {score.correct} / {score.total}
              </b>{' '}
              correct
            </p>
            <p className="hint">
              Includes {score.unsure} unsure{' '}
              {score.unsure === 1 ? 'answer' : 'answers'} in the total.
            </p>
            {score.bySetting.map((row) => (
              <div className="row result" key={row.mode}>
                <span>{settings[row.mode]}</span>
                <b>
                  {row.correct} / {row.total}
                </b>
              </div>
            ))}
          </section>
        ))}
      </div>
      <section className="panel">
        <h2>Comfort and background stability</h2>
        <p>
          Times chosen out of pairs offered. No preference: {pairs.ties} of{' '}
          {pairs.total} pairs.
        </p>
        {pairs.bySetting.map((row) => (
          <div className="row result" key={row.mode}>
            <span>{settings[row.mode]}</span>
            <b>
              {row.picked} / {row.offered}
            </b>
          </div>
        ))}
      </section>
      <details className="panel">
        <summary>Review the settings and answers</summary>
        <ol>
          {answers.map((a) => (
            <li key={a.id}>
              {a.answer !== null ? (
                <>
                  <strong>{settings[a.modes[0]]}</strong> &mdash; you picked{' '}
                  {a.choice}. Answer: {a.answer}.
                </>
              ) : (
                <>
                  <strong>
                    {a.question === 'comfort'
                      ? 'Impact comfort'
                      : 'Steadier background'}
                  </strong>{' '}
                  &mdash; A: {settings[a.modes[0]]}, B: {settings[a.modes[1]]}.
                  Your choice: {a.choice}.
                </>
              )}
            </li>
          ))}
        </ol>
      </details>
      <div className="row actions">
        <a
          className="primary"
          download="ear-tuner-results.json"
          href={`data:application/json;charset=utf-8,${encodeURIComponent(json)}`}
        >
          Save results (JSON)
        </a>
        <button className="secondary" onClick={restart}>
          Start over
        </button>
      </div>
      <p className="hint">
        Save before leaving. A new run reshuffles the settings, but you may
        remember the clips.
      </p>
      <details className="manual">
        <summary>Downloads blocked? Copy the JSON here.</summary>
        <textarea
          aria-label="Results JSON"
          readOnly
          value={json}
          rows={7}
          onFocus={(event) => event.currentTarget.select()}
        />
      </details>
    </section>
  )
}

export function ListeningLab({ bank }: { bank: Bank }) {
  const [trials, setTrials] = React.useState<Trial[]>([])
  const [answers, setAnswers] = React.useState<Answer[]>([])
  const current = trials[answers.length]
  return (
    <>
      <header className="row">
        <div className="brand">
          <svg viewBox="0 0 36 36" width="32" height="32" aria-hidden="true">
            <path
              d="M4 14v8m7-15v22m7-26v30m7-22v14m7-10v6"
              fill="none"
              stroke="currentColor"
              strokeWidth="4"
              strokeLinecap="round"
            />
          </svg>
          Ear Tuner <span>Listening lab</span>
        </div>
        <small>Offline</small>
      </header>
      <main>
        {!trials.length ? (
          <Intro bank={bank} start={() => setTrials(plan(bank))} />
        ) : current ? (
          <Round
            key={current.id}
            trial={current}
            number={answers.length + 1}
            total={trials.length}
            submit={(answer) => setAnswers([...answers, answer])}
          />
        ) : (
          <Results
            answers={answers}
            restart={() => {
              setTrials([])
              setAnswers([])
            }}
          />
        )}
      </main>
      <footer>
        <span>
          No microphone. No uploads. Results stay on this page unless you save
          them.
        </span>
        <details>
          <summary>About the audio</summary>
          <p>
            Speech excerpts from{' '}
            <a
              href="https://www.openslr.org/12/"
              target="_blank"
              rel="noreferrer"
            >
              LibriSpeech dev-clean
            </a>{' '}
            by V. Panayotov, G. Chen, D. Povey and S. Khudanpur, based on
            LibriVox readings. Mixed with original game sounds, processed and
            level matched for this study. The experimental detector also trained
            on Pete Warden&apos;s{' '}
            <a
              href="https://www.tensorflow.org/tutorials/audio/simple_audio"
              target="_blank"
              rel="noreferrer"
            >
              mini Speech Commands
            </a>
            . Both datasets:{' '}
            <a
              href="https://creativecommons.org/licenses/by/4.0/"
              target="_blank"
              rel="noreferrer"
            >
              CC BY 4.0
            </a>
            .
          </p>
        </details>
      </footer>
    </>
  )
}
