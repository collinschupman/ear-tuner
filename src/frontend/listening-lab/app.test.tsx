import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, expect, it, vi } from 'vitest'
import { ListeningLab } from './app'
import { plan, settings, type Bank, type summarize } from './study'

function clip(mode: keyof typeof settings) {
  return { mode, src: `audio-fixture-${mode}` }
}

const bank: Bank = {
  version: 1,
  check: ['left', 'right'],
  words: Array.from({ length: 9 }, (_, i) => ({
    id: `word-${i}`,
    choices: ['Sun', 'Fun', 'Run', 'One'],
    answer: 'Sun',
    clips: [clip('dry'), clip('voices'), clip('guided')],
  })),
  steps: Array.from({ length: 9 }, (_, i) => ({
    id: `step-${i}`,
    choices: ['Left', 'Center', 'Right'],
    answer: ['Left', 'Center', 'Right'][Math.floor(i / 3)],
    clips: [clip('independent'), clip('linked'), clip('bounded')],
  })),
  pairs: Array.from({ length: 4 }, (_, i) => ({
    id: `pair-${i}`,
    question: i % 2 ? 'comfort' : 'pumping',
    clips: [clip(i < 2 ? 'sample' : 'lookahead'), clip('adaptive')],
  })),
}

afterEach(cleanup)

it('assigns each clip once, balancing conditions across material and difficulty', () => {
  for (let run = 0; run < 12; ++run) {
    const trials = plan(bank)
    expect(new Set(trials.map((t) => t.id)).size).toBe(22)
    for (const prompts of [bank.words, bank.steps]) {
      const modes = prompts.map((item) => {
        const match = trials.find((t) => t.id === item.id)
        expect(match?.clips).toHaveLength(1)
        return match?.clips[0].mode
      })
      for (let i = 0; i < 3; ++i) {
        expect(new Set(modes.slice(3 * i, 3 * i + 3)).size).toBe(3)
        expect(new Set([modes[i], modes[i + 3], modes[i + 6]]).size).toBe(3)
      }
    }
    expect(trials.filter((t) => t.clips[0].mode === 'adaptive')).toHaveLength(2)
  }
})

function mount() {
  const play = vi.spyOn(HTMLMediaElement.prototype, 'play').mockResolvedValue()
  vi.spyOn(HTMLMediaElement.prototype, 'pause').mockImplementation(() => {})
  render(<ListeningLab bank={bank} />)
  return play
}

const button = (name: string) => screen.getByRole('button', { name })

function complete(name: string) {
  fireEvent.click(button(name))
  fireEvent.ended(document.getElementsByTagName('audio')[0])
}

it('does not count rejected or interrupted playback as heard', async () => {
  const user = userEvent.setup()
  mount().mockRejectedValueOnce(new Error('decode failed'))
  await user.click(button('Play left'))
  expect((await screen.findByRole('alert')).textContent).toContain(
    'could not play',
  )
  complete('Play right')
  await user.click(button('Play left'))
  await user.click(button('Stop left'))
  expect(button('Start listening').hasAttribute('disabled')).toBe(true)
  complete('Play left')
  expect(button('Start listening').hasAttribute('disabled')).toBe(false)
})

it('keeps the settings blind, gates both sides and exports scored choices without audio', () => {
  mount()
  complete('Play left')
  complete('Play right')
  fireEvent.click(button('Start listening'))
  for (let i = 0; i < 22; ++i) {
    const pair = i >= 18
    expect(
      screen.queryByText(/Voices|stereo link|limiter|true peak/i),
    ).toBeNull()
    const options = screen.getByRole('group', { name: 'Your answer' })
    expect(options.matches(':disabled')).toBe(true)
    complete(pair ? 'Play A' : 'Play clip')
    if (i === 0) complete('Replay clip')
    if (pair) {
      expect(options.matches(':disabled')).toBe(true)
      complete('Play B')
    }
    const next = button(i === 21 ? 'See my results' : 'Next round')
    expect(next.hasAttribute('disabled')).toBe(true)
    const choice =
      i < 9 ? 'Sun' : i < 18 ? 'Not sure' : i === 18 ? 'No preference' : 'B'
    fireEvent.click(screen.getByRole('radio', { name: choice }))
    fireEvent.click(next)
  }
  const link = screen.getByRole('link', { name: 'Save results (JSON)' })
  const href = link.getAttribute('href')
  if (!href) throw new Error('Missing download')
  const json = decodeURIComponent(href.split(',')[1])
  expect(json).not.toContain('audio-fixture')
  fireEvent.click(screen.getByText(/Downloads blocked/))
  expect(screen.getByRole('textbox', { name: 'Results JSON' })).toHaveProperty(
    'value',
    json,
  )
  const report: ReturnType<typeof summarize> = JSON.parse(json)
  expect(report.trials[0].plays).toEqual([2])
  expect(report.words).toMatchObject({ correct: 9, total: 9 })
  expect(report.steps).toMatchObject({ correct: 0, unsure: 9, total: 9 })
  expect(report.pairs).toMatchObject({ total: 4, ties: 1 })
  expect(report.trials[18].preferred).toBeNull()
  for (const trial of report.trials.slice(19)) {
    expect(trial.preferred).toBe(trial.modes[1])
  }
  fireEvent.click(button('Start over'))
  expect(button('Start listening').hasAttribute('disabled')).toBe(true)
  expect(screen.queryByText('Your listening results')).toBeNull()
})
