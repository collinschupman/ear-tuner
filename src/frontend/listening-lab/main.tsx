import { createRoot } from 'react-dom/client'
import { ListeningLab } from './app'
import type { Bank } from './study'

declare const listeningBank: Bank

const root = document.getElementById('lab')
if (!root) throw new Error('Missing listening lab container.')
createRoot(root).render(<ListeningLab bank={listeningBank} />)
