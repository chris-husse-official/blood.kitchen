// Data for the tests and stories. None of it is real.
import { message } from '../chat/made-up'
import type { ImportPage, ImportStep } from '../data'

const step = (what: string, state: ImportStep['state'], detail: string | null = null): ImportStep => ({ what, state, detail })
const added = step('It can be used', 'done', 'Reading and writing work')
const copied = step('Copied', 'done')
const finds = "Finding out how it's checked"
const runs = 'Running everything once'

export const importing: ImportPage = {
  page: 'import', project: 'bakery', question: null, failed: null, run: '/p/bakery/runs/import-1', since: '2026-01-05T09:58:00Z',
  steps: [added, copied, step(finds, 'now', 'Trying npm test'), step(runs, 'later')],
}
export const waits: ImportPage = { ...importing, run: null, since: null, steps: [step('Asking for it', 'now'), step('Copying it', 'later'), step(finds, 'later'), step(runs, 'later')] }
export const asks: ImportPage = {
  ...importing, since: null, steps: [added, copied, step(finds, 'failed'), step(runs, 'later')],
  question: message(31, 'assistant', '05T09:59', "The project bakery couldn't be imported. Its whole suite needs something that only you can give it:\n\nThe device /dev/kvm, for the Android emulator\n\nYou can change what it can use on the website, under Settings, General of the project. \"Devices\" are those of this machine that the suite can use. When \"Whole suite in a container\" is off, it runs directly on the machine, and can open all your files. In /home/me/.swarmcafe/default/settings/bakery/project.yaml, they are `devices` and `suite_in_container`.\n\nAnswer here, in this thread, and the import begins again with your answer."),
}
export const ready: ImportPage = { ...importing, since: null, steps: [added, copied, step(finds, 'done'), step(runs, 'done')] }
export const failed: ImportPage = {
  ...importing, run: null, since: null, steps: [added, step("It couldn't be copied", 'failed'), step(finds, 'later'), step(runs, 'later')],
  failed: "The project bakery isn't added, and nothing of it is left here. example.com can't be reached: Connection refused",
}
