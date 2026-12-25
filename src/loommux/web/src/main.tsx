import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './app.css'
import App from './App'
import { OPEN_DIALOG } from './shell/open-dialog'
import { renewWhenReplaced } from './shell/renew'

// 对话框开着，或者正往一栏里打字：重新载入会打断。写一格的草稿本来就留着，断的是正打着的那几个字。
renewWhenReplaced(
  () =>
    document.querySelector(OPEN_DIALOG) !== null ||
    document.activeElement?.closest('input, textarea, [contenteditable="true"]') != null,
)

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
  </StrictMode>,
)
