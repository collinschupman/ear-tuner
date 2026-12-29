export const settings = {
  dry: 'Original mix',
  voices: 'Voices / Medium',
  guided: 'Speech-aware Voices',
  independent: 'Independent ears',
  linked: '80% stereo link',
  bounded: '0.5 dB gain bound',
  sample: 'Sample limiter',
  lookahead: 'True peak / fixed release',
  adaptive: 'True peak / adaptive release',
}

type Mode = keyof typeof settings
type Clip = { mode: Mode; src: string }
type Prompt = { id: string; answer: string; choices: string[]; clips: Clip[] }
type Pair = { id: string; question: 'comfort' | 'pumping'; clips: Clip[] }

export type Bank = {
  version: 1
  check: string[]
  words: Prompt[]
  steps: Prompt[]
  pairs: Pair[]
}

export type Trial = {
  id: string
  question: 'words' | 'steps' | Pair['question']
  clips: Clip[]
  choices: string[]
  answer: string | null
}

function shuffle<T>(values: T[]) {
  const copy = [...values]
  for (let i = copy.length - 1; i > 0; --i) {
    const j = Math.floor(Math.random() * (i + 1))
    ;[copy[i], copy[j]] = [copy[j], copy[i]]
  }
  return copy
}

function identification(
  question: 'words' | 'steps',
  prompts: Prompt[],
): Trial[] {
  // Randomized Latin square: each setting occurs once per bed and SNR
  // (words), or once per direction and post-impact gap (footsteps).
  const rows = shuffle([0, 1, 2])
  const columns = shuffle([0, 1, 2])
  return shuffle(
    prompts.map((item, i) => {
      const index = (rows[Math.floor(i / 3)] + columns[i % 3]) % 3
      const choices =
        question === 'words' ? shuffle(item.choices) : item.choices
      return {
        id: item.id,
        question,
        clips: [item.clips[index]],
        choices: [...choices, 'Not sure'],
        answer: item.answer,
      }
    }),
  )
}

export function plan(bank: Bank): Trial[] {
  const flips = shuffle([true, true, false, false])
  const pairs = bank.pairs.map((pair, i) => ({
    ...pair,
    clips: flips[i] ? [...pair.clips].reverse() : pair.clips,
    answer: null,
    choices: ['A', 'B', 'No preference'],
  }))
  return [
    ...identification('words', bank.words),
    ...identification('steps', bank.steps),
    ...shuffle(pairs),
  ]
}

export function record(trial: Trial, choice: string, plays: number[]) {
  if (
    !trial.choices.includes(choice) ||
    plays.length !== trial.clips.length ||
    plays.some((n) => n < 1)
  ) {
    throw new Error('Listen to every clip and choose one response.')
  }
  const modes = trial.clips.map((clip) => clip.mode)
  const pair = trial.answer === null
  return {
    id: trial.id,
    question: trial.question,
    modes,
    plays,
    choice,
    answer: trial.answer,
    correct: pair ? null : choice === trial.answer,
    preferred:
      pair && choice !== 'No preference' ? modes[choice === 'A' ? 0 : 1] : null,
  }
}

export type Answer = ReturnType<typeof record>

export function summarize(trials: Answer[]) {
  function accuracy(question: 'words' | 'steps', modes: Mode[]) {
    const items = trials.filter((t) => t.question === question)
    const count = (responses: Answer[]) => ({
      correct: responses.filter((t) => t.correct).length,
      unsure: responses.filter((t) => t.choice === 'Not sure').length,
      total: responses.length,
    })
    return {
      ...count(items),
      bySetting: modes.map((mode) => ({
        mode,
        ...count(items.filter((t) => t.modes[0] === mode)),
      })),
    }
  }
  const pairs = trials.filter((t) => t.answer === null)
  const limiters: Mode[] = ['sample', 'lookahead', 'adaptive']
  return {
    study: 'ear-tuner-listening-v1',
    settings,
    words: accuracy('words', ['dry', 'voices', 'guided']),
    steps: accuracy('steps', ['independent', 'linked', 'bounded']),
    pairs: {
      total: pairs.length,
      ties: pairs.filter((t) => !t.preferred).length,
      bySetting: limiters.map((mode) => ({
        mode,
        picked: pairs.filter((t) => t.preferred === mode).length,
        offered: pairs.filter((t) => t.modes.includes(mode)).length,
      })),
    },
    trials,
  }
}
